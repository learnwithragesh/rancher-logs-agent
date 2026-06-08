"""parse_logs — filtered structured event slicing."""
import json
import os

from claude_agent_sdk import tool

from ._common import _log_files, _iter_events, _text, _fmt_event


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
