"""Custom in-process MCP tools for analysing the designer-server logs.

Tool surface:
  - list_logs:         orientation (files, line counts, time range)
  - error_summary:     ranked aggregation of error/warn events
  - get_trace:         cross-replica timeline for one transactionId/requestId
  - parse_logs:        filtered structured event slicing
  - slow_flows:        flows/steps over a latency threshold (backend attribution)
  - status_breakdown:  HTTP method x response-status matrix
"""
import glob
import json
import os
import re
from collections import Counter, defaultdict

from claude_agent_sdk import tool, create_sdk_mcp_server

import config


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _log_files():
    """Absolute paths of all .log files in the configured log directory."""
    return sorted(glob.glob(os.path.join(config.LOG_DIR, "*.log")))


def _iter_events(path):
    """Yield (line_number, parsed_dict) for each JSON line; skip bad lines."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                yield i, json.loads(line)
            except json.JSONDecodeError:
                continue


def _meta(event, key):
    """Read a key from the event's metadata sub-object (or top level)."""
    md = event.get("metadata")
    if isinstance(md, dict) and key in md:
        return md[key]
    return event.get(key)


def _text(payload):
    """Wrap a result in the content shape the SDK expects."""
    return {"content": [{"type": "text", "text": payload}]}


# ---------------------------------------------------------------------------
# Phase 1 tools
# ---------------------------------------------------------------------------
@tool(
    "list_logs",
    "List the available designer-server log files with line counts and the "
    "min/max timestamp in each. Use this first to orient before deeper analysis.",
    {},
)
async def list_logs(args):
    files = _log_files()
    if not files:
        return _text(f"No .log files found in {config.LOG_DIR}")

    lines_out = [f"Log directory: {config.LOG_DIR}", ""]
    for path in files:
        count = 0
        ts_min = ts_max = None
        for _, ev in _iter_events(path):
            count += 1
            ts = ev.get("timestamp")
            if ts:
                if ts_min is None or ts < ts_min:
                    ts_min = ts
                if ts_max is None or ts > ts_max:
                    ts_max = ts
        lines_out.append(
            f"- {os.path.basename(path)}: {count} events, "
            f"{ts_min or '?'} -> {ts_max or '?'}"
        )
    return _text("\n".join(lines_out))


@tool(
    "error_summary",
    "Aggregate all error and warn level events across every log file into "
    "ranked buckets. group_by is one of: message, module, flow, status "
    "(default: message). Returns counts plus example transactionIds per bucket.",
    {"group_by": str},
)
async def error_summary(args):
    group_by = (args.get("group_by") or "message").strip().lower()
    valid = {"message", "module", "flow", "status"}
    if group_by not in valid:
        return _text(f"Invalid group_by '{group_by}'. Choose one of: {sorted(valid)}")

    counts = Counter()
    examples = defaultdict(list)

    for path in _log_files():
        for _, ev in _iter_events(path):
            if ev.get("level") not in ("error", "warn"):
                continue
            if group_by == "module":
                key = ev.get("module", "?")
            elif group_by == "flow":
                key = _meta(ev, "flow") or "?"
            elif group_by == "status":
                err = _meta(ev, "error")
                key = (err.get("code") if isinstance(err, dict) else None) or "?"
            else:  # message
                msg = ev.get("message")
                key = msg if isinstance(msg, str) else json.dumps(msg)[:120]
            counts[key] += 1
            txid = _meta(ev, "transactionId")
            if txid and len(examples[key]) < 3 and txid not in examples[key]:
                examples[key].append(txid)

    if not counts:
        return _text("No error/warn events found.")

    out = [f"Error/warn events grouped by '{group_by}' ({sum(counts.values())} total):", ""]
    for key, n in counts.most_common():
        ex = ", ".join(examples[key]) if examples[key] else "-"
        out.append(f"{n:>5}  {key}")
        out.append(f"        e.g. txn: {ex}")
    return _text("\n".join(out))


# ---------------------------------------------------------------------------
# Phase 2 tools
# ---------------------------------------------------------------------------
def _fmt_event(line_no, file_base, ev):
    """One-line human-readable rendering of an event for traces/filters."""
    ts = ev.get("timestamp", "?")
    clock = ts[11:23] if len(ts) >= 23 else ts  # HH:MM:SS.mmm
    level = ev.get("level", "?")
    module = ev.get("module", "?")
    msg = ev.get("message")
    if not isinstance(msg, str):
        msg = json.dumps(msg)
    if len(msg) > 200:
        msg = msg[:200] + "..."

    extras = []
    for k in ("flow", "name", "type", "statusCode", "method", "path"):
        v = _meta(ev, k)
        if v not in (None, ""):
            extras.append(f"{k}={v}")
    err = _meta(ev, "error")
    if isinstance(err, dict):
        code = err.get("code") or err.get("status")
        emsg = err.get("message")
        if code is not None:
            extras.append(f"err.code={code}")
        if emsg:
            extras.append(f"err.msg={str(emsg)[:120]}")
    tail = ("  {" + " ".join(extras) + "}") if extras else ""
    return f"{clock} [{level:<5}] {module:<22} | {msg}{tail}  ({file_base}:{line_no})"


@tool(
    "get_trace",
    "Reconstruct the ordered timeline for a single transactionId or requestId by "
    "gathering every matching log line across ALL pod replicas and sorting by "
    "timestamp. This is the primary RCA tool. Note: one user action often spans "
    "several transactionIds (sub-requests) linked by requestId — trace each, and "
    "use requestId to widen the view. Pass exactly one of transaction_id / "
    "request_id.",
    {
        "type": "object",
        "properties": {
            "transaction_id": {"type": "string", "description": "metadata.transactionId to match"},
            "request_id": {"type": "string", "description": "metadata.requestId to match"},
            "max_lines": {"type": "integer", "description": "Cap on lines returned (default 400)"},
        },
    },
)
async def get_trace(args):
    txid = (args.get("transaction_id") or "").strip()
    rqid = (args.get("request_id") or "").strip()
    max_lines = int(args.get("max_lines") or 400)
    if not txid and not rqid:
        return _text("Provide transaction_id or request_id.")

    rows = []  # (timestamp, formatted)
    for path in _log_files():
        base = os.path.basename(path)
        for ln, ev in _iter_events(path):
            if txid and _meta(ev, "transactionId") != txid:
                continue
            if rqid and _meta(ev, "requestId") != rqid:
                continue
            rows.append((ev.get("timestamp", ""), _fmt_event(ln, base, ev)))

    if not rows:
        ident = f"transaction_id={txid}" if txid else f"request_id={rqid}"
        return _text(f"No events found for {ident}.")

    rows.sort(key=lambda r: r[0])
    header = (f"Trace for {'transaction_id=' + txid if txid else 'request_id=' + rqid} "
              f"- {len(rows)} events across replicas:")
    body = [r[1] for r in rows[:max_lines]]
    if len(rows) > max_lines:
        body.append(f"... ({len(rows) - max_lines} more events truncated; raise max_lines)")
    return _text(header + "\n" + "\n".join(body))


@tool(
    "parse_logs",
    "Return filtered structured log events. All filters optional and combined with "
    "AND: file (basename or 'all'), level (debug|info|warn|error), module, since/until "
    "(ISO-8601 timestamp bounds), contains (case-insensitive substring in the message), "
    "limit (default 50, max 500). Use for targeted slicing; use get_trace for a single "
    "request's full timeline.",
    {
        "type": "object",
        "properties": {
            "file": {"type": "string", "description": "Log file basename, or 'all' (default)"},
            "level": {"type": "string", "description": "debug | info | warn | error"},
            "module": {"type": "string", "description": "Exact module name, e.g. FlowExecutor"},
            "since": {"type": "string", "description": "ISO-8601 lower bound on timestamp"},
            "until": {"type": "string", "description": "ISO-8601 upper bound on timestamp"},
            "contains": {"type": "string", "description": "Case-insensitive substring in message"},
            "limit": {"type": "integer", "description": "Max events returned (default 50, max 500)"},
        },
    },
)
async def parse_logs(args):
    want_file = (args.get("file") or "all").strip().lower()
    level = (args.get("level") or "").strip().lower() or None
    module = (args.get("module") or "").strip() or None
    since = (args.get("since") or "").strip() or None
    until = (args.get("until") or "").strip() or None
    contains = (args.get("contains") or "").strip().lower() or None
    limit = max(1, min(int(args.get("limit") or 50), 500))

    matched, scanned, out = 0, 0, []
    for path in _log_files():
        base = os.path.basename(path)
        if want_file not in ("all", "") and want_file != base.lower():
            continue
        for ln, ev in _iter_events(path):
            scanned += 1
            if level and ev.get("level") != level:
                continue
            if module and ev.get("module") != module:
                continue
            ts = ev.get("timestamp", "")
            if since and ts < since:
                continue
            if until and ts > until:
                continue
            if contains:
                msg = ev.get("message")
                msg = msg if isinstance(msg, str) else json.dumps(msg)
                if contains not in msg.lower():
                    continue
            matched += 1
            if len(out) < limit:
                out.append(_fmt_event(ln, base, ev))

    head = f"parse_logs: {matched} matched (showing {len(out)}), {scanned} scanned."
    if not out:
        return _text(head + "\n(no matches)")
    return _text(head + "\n" + "\n".join(out))


# ---------------------------------------------------------------------------
# Phase 3 tools
# ---------------------------------------------------------------------------
# Latency is not a numeric field; the server logs it as text, e.g.
#   "Step execution time 32270(ms)"  /  "Flow execution time 32341(ms)"
# emitted by module=FlowExecutor with flow/name/type metadata. We parse the ms.
_EXEC_MS_RE = re.compile(r"^(Step|Flow) execution time (\d+)\(ms\)$")


@tool(
    "slow_flows",
    "Rank the slowest flow and step executions by parsing the 'Step/Flow "
    "execution time N(ms)' latency log lines (module FlowExecutor) across all "
    "replicas. Steps of type 'rest-new'/'mixedflow' represent outbound calls to "
    "backend services (CoreSuite SL etc.), so a slow step usually pins latency on "
    "an upstream backend rather than designer-server itself. Filters (all optional, "
    "AND-combined): min_ms (default 1000), kind (step|flow|all, default all), flow "
    "(substring match on the flow file), top (default 20).",
    {
        "type": "object",
        "properties": {
            "min_ms": {"type": "integer", "description": "Minimum duration in ms (default 1000)"},
            "kind": {"type": "string", "description": "step | flow | all (default all)"},
            "flow": {"type": "string", "description": "Case-insensitive substring of the flow name"},
            "top": {"type": "integer", "description": "Max rows returned (default 20, max 200)"},
        },
    },
)
async def slow_flows(args):
    min_ms = int(args.get("min_ms") or 1000)
    kind = (args.get("kind") or "all").strip().lower()
    if kind not in ("step", "flow", "all"):
        return _text("Invalid kind. Choose step | flow | all.")
    flow_filter = (args.get("flow") or "").strip().lower() or None
    top = max(1, min(int(args.get("top") or 20), 200))

    rows = []  # (ms, kind, flow, step_name, type, txid, ts, replica)
    total_seen = 0
    for path in _log_files():
        base = os.path.basename(path)
        for _, ev in _iter_events(path):
            msg = ev.get("message")
            if not isinstance(msg, str):
                continue
            m = _EXEC_MS_RE.match(msg)
            if not m:
                continue
            total_seen += 1
            row_kind = m.group(1).lower()  # "step" | "flow"
            ms = int(m.group(2))
            if kind != "all" and row_kind != kind:
                continue
            if ms < min_ms:
                continue
            flow = _meta(ev, "flow") or "?"
            if flow_filter and flow_filter not in str(flow).lower():
                continue
            rows.append((
                ms, row_kind, flow,
                _meta(ev, "name") or "-",
                _meta(ev, "type") or "-",
                _meta(ev, "transactionId") or "-",
                ev.get("timestamp", "?"),
                base,
            ))

    if not rows:
        return _text(
            f"No '{kind}' executions >= {min_ms}ms"
            + (f" matching flow~'{flow_filter}'" if flow_filter else "")
            + f". ({total_seen} timing lines scanned.)"
        )

    rows.sort(key=lambda r: r[0], reverse=True)
    shown = rows[:top]
    out = [
        f"Slowest {kind} executions >= {min_ms}ms "
        f"({len(rows)} matched of {total_seen} timing lines; showing {len(shown)}):",
        "",
        f"{'ms':>8}  {'kind':<5} {'type':<10} flow / step  (txn, replica)",
    ]
    for ms, row_kind, flow, name, typ, txid, ts, base in shown:
        label = flow if row_kind == "flow" else f"{flow} :: {name}"
        replica = base.split("_")[0].split("-")[-1]  # short replica id
        out.append(f"{ms:>8}  {row_kind:<5} {typ:<10} {label}")
        out.append(f"          txn={txid}  @{ts[11:23]}  [{replica}]")
    return _text("\n".join(out))


@tool(
    "status_breakdown",
    "Build a matrix of HTTP request method x final response status code across all "
    "replicas. Response status comes from the 'Response' log event (metadata."
    "statusCode); the method/path are stitched in from the matching Request / API-"
    "handling events by transactionId. Use this for a fast health overview and to "
    "surface every non-2xx endpoint. Optional: path_contains (substring filter on "
    "the request path), include_examples (default true), top_examples (default 15).",
    {
        "type": "object",
        "properties": {
            "path_contains": {"type": "string", "description": "Case-insensitive substring of the request path"},
            "include_examples": {"type": "boolean", "description": "List example non-2xx transactions (default true)"},
            "top_examples": {"type": "integer", "description": "Max example rows (default 15, max 100)"},
        },
    },
)
async def status_breakdown(args):
    path_contains = (args.get("path_contains") or "").strip().lower() or None
    include_examples = args.get("include_examples")
    include_examples = True if include_examples is None else bool(include_examples)
    top_examples = max(1, min(int(args.get("top_examples") or 15), 100))

    # Pass 1: map transactionId -> method/path from any event carrying them.
    txn_method, txn_path = {}, {}
    for path in _log_files():
        for _, ev in _iter_events(path):
            txid = _meta(ev, "transactionId")
            if not txid:
                continue
            method = _meta(ev, "method")
            if method and txid not in txn_method:
                txn_method[txid] = method
            p = _meta(ev, "path")
            if not p:
                url = _meta(ev, "url")
                p = url if isinstance(url, str) else None
            if p and txid not in txn_path:
                txn_path[txid] = p

    # Pass 2: count Response events by (method, status).
    matrix = Counter()
    method_totals = Counter()
    status_totals = Counter()
    examples = []  # (status, method, path, txid, replica)
    responses = 0
    for path in _log_files():
        base = os.path.basename(path)
        for _, ev in _iter_events(path):
            if ev.get("message") != "Response":
                continue
            status = _meta(ev, "statusCode")
            if status is None:
                continue
            txid = _meta(ev, "transactionId")
            req_path = txn_path.get(txid, "?")
            if path_contains and path_contains not in str(req_path).lower():
                continue
            try:
                status = int(status)
            except (TypeError, ValueError):
                pass
            method = txn_method.get(txid, "?")
            responses += 1
            matrix[(method, status)] += 1
            method_totals[method] += 1
            status_totals[status] += 1
            if not (isinstance(status, int) and 200 <= status < 300):
                replica = base.split("_")[0].split("-")[-1]
                examples.append((status, method, req_path, txid, replica))

    if responses == 0:
        return _text(
            "No Response events found"
            + (f" with path~'{path_contains}'" if path_contains else "")
            + "."
        )

    methods = sorted(method_totals, key=lambda m: (-method_totals[m], str(m)))
    statuses = sorted(status_totals, key=lambda s: (str(s)))

    out = [f"Response status breakdown ({responses} responses"
           + (f", path~'{path_contains}'" if path_contains else "") + "):", ""]
    # Header row
    header = f"{'method':<8}" + "".join(f"{str(s):>8}" for s in statuses) + f"{'total':>8}"
    out.append(header)
    out.append("-" * len(header))
    for m in methods:
        row = f"{str(m):<8}" + "".join(f"{matrix.get((m, s), 0):>8}" for s in statuses)
        row += f"{method_totals[m]:>8}"
        out.append(row)
    # Totals row
    total_row = f"{'TOTAL':<8}" + "".join(f"{status_totals[s]:>8}" for s in statuses)
    total_row += f"{responses:>8}"
    out.append("-" * len(header))
    out.append(total_row)

    non_2xx = sum(n for (m, s), n in matrix.items()
                  if not (isinstance(s, int) and 200 <= s < 300))
    out.append("")
    out.append(f"Non-2xx responses: {non_2xx} of {responses}")

    if include_examples and examples:
        examples.sort(key=lambda e: (-(e[0] if isinstance(e[0], int) else 0), e[1]))
        out.append("")
        out.append(f"Example non-2xx transactions (showing {min(top_examples, len(examples))}):")
        for status, method, req_path, txid, replica in examples[:top_examples]:
            out.append(f"  {str(status):>4} {method:<6} {req_path}")
            out.append(f"       txn={txid}  [{replica}]")
    return _text("\n".join(out))


# ---------------------------------------------------------------------------
# Server registration
# ---------------------------------------------------------------------------
log_server = create_sdk_mcp_server(
    name="logs",
    version="0.3.0",
    tools=[list_logs, error_summary, get_trace, parse_logs, slow_flows, status_breakdown],
)

# Tool names as referenced in allowed_tools.
TOOL_NAMES = [
    "mcp__logs__list_logs",
    "mcp__logs__error_summary",
    "mcp__logs__get_trace",
    "mcp__logs__parse_logs",
    "mcp__logs__slow_flows",
    "mcp__logs__status_breakdown",
]
