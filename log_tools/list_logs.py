"""list_logs — orientation: files, line counts, per-file time range."""
import os

from claude_agent_sdk import tool

import config
from ._common import _log_files, _iter_events, _text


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
