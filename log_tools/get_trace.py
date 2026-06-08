"""get_trace — cross-replica timeline for one transactionId/requestId."""
import os

from claude_agent_sdk import tool

from ._common import _log_files, _iter_events, _meta, _text, _fmt_event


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
