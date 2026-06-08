"""status_breakdown — HTTP method x response-status matrix + non-2xx examples."""
import os
from collections import Counter

from claude_agent_sdk import tool

from ._common import _log_files, _iter_events, _meta, _text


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
