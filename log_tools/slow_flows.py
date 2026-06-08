"""slow_flows — rank slowest step/flow executions with backend attribution.

Latency is not a numeric field; the server logs it as text, e.g.
  "Step execution time 32270(ms)"  /  "Flow execution time 32341(ms)"
emitted by module=FlowExecutor with flow/name/type metadata. We parse the ms.
"""
import os
import re

from claude_agent_sdk import tool

from ._common import _log_files, _iter_events, _meta, _text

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
