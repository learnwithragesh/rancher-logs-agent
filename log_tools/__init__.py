"""In-process MCP tools for analysing the designer-server logs.

Each tool lives in its own module; this package wires them into one MCP server
and re-exports the public surface used by the entry points and verify.py.

Tool surface:
  - list_logs:         orientation (files, line counts, time range)
  - error_summary:     ranked aggregation of error/warn events
  - get_trace:         cross-replica timeline for one transactionId/requestId
  - parse_logs:        filtered structured event slicing
  - slow_flows:        flows/steps over a latency threshold (backend attribution)
  - status_breakdown:  HTTP method x response-status matrix
"""
from claude_agent_sdk import create_sdk_mcp_server

# Helpers (re-exported for verify.py and ad-hoc callers).
from ._common import _log_files, _iter_events, _meta, _text, _fmt_event

# Tools (one per module).
from .list_logs import list_logs
from .error_summary import error_summary
from .get_trace import get_trace
from .parse_logs import parse_logs
from .slow_flows import slow_flows
from .status_breakdown import status_breakdown

ALL_TOOLS = [
    list_logs,
    error_summary,
    get_trace,
    parse_logs,
    slow_flows,
    status_breakdown,
]

log_server = create_sdk_mcp_server(name="logs", version="0.3.0", tools=ALL_TOOLS)

# Tool names as referenced in allowed_tools.
TOOL_NAMES = [f"mcp__logs__{t.name}" for t in ALL_TOOLS]

__all__ = [
    "log_server",
    "TOOL_NAMES",
    "ALL_TOOLS",
    "list_logs",
    "error_summary",
    "get_trace",
    "parse_logs",
    "slow_flows",
    "status_breakdown",
    "_log_files",
    "_iter_events",
    "_meta",
    "_text",
    "_fmt_event",
]
