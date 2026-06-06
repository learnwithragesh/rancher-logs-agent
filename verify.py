"""Offline smoke test: imports, file discovery, and custom-tool handlers.
No LLM/auth needed. Run: .venv\\Scripts\\python.exe verify.py
"""
import asyncio
import os

import config
import log_tools
from claude_agent_sdk import (  # noqa: F401  (import = API presence check)
    ClaudeSDKClient,
    ClaudeAgentOptions,
    tool,
    create_sdk_mcp_server,
)


def invoke(tool_obj, args):
    """Call a decorated SdkMcpTool's handler regardless of attribute name."""
    handler = getattr(tool_obj, "handler", None)
    if handler is None:
        # Fall back: some versions store the callable under a private attr.
        for attr in ("_handler", "func", "callback"):
            handler = getattr(tool_obj, attr, None)
            if handler:
                break
    if handler is None and callable(tool_obj):
        handler = tool_obj
    if handler is None:
        raise RuntimeError(f"Cannot locate handler on {tool_obj!r} ({dir(tool_obj)})")
    return asyncio.run(handler(args))


def main():
    print("== imports OK ==")
    print("log dir:", config.LOG_DIR)

    files = log_tools._log_files()
    print("files found:", [os.path.basename(f) for f in files])
    assert files, "No log files discovered — check config.LOG_DIR"

    # Independent error/warn count (oracle: ~108 = 105 error + 3 warn earlier)
    n = sum(
        1
        for f in files
        for _, ev in log_tools._iter_events(f)
        if ev.get("level") in ("error", "warn")
    )
    print("error+warn events:", n)

    print("\n== list_logs ==")
    print(invoke(log_tools.list_logs, {})["content"][0]["text"])

    print("\n== error_summary (by message) ==")
    print(invoke(log_tools.error_summary, {"group_by": "message"})["content"][0]["text"])

    txid = "a8c8feff-14a2-4569-8780-747a20839aea"  # known "Too many records" 400
    print(f"\n== get_trace (transaction_id={txid}) ==")
    trace = invoke(log_tools.get_trace, {"transaction_id": txid})["content"][0]["text"]
    print(trace)
    assert "No events found" not in trace, "get_trace returned nothing for known txn"

    print("\n== parse_logs (level=error, limit=5) ==")
    print(invoke(log_tools.parse_logs, {"level": "error", "limit": 5})["content"][0]["text"])

    print("\n== parse_logs (contains='Too many records') ==")
    print(invoke(log_tools.parse_logs, {"contains": "Too many records", "limit": 10})["content"][0]["text"])

    print("\n== slow_flows (min_ms=1000) ==")
    slow = invoke(log_tools.slow_flows, {"min_ms": 1000, "top": 10})["content"][0]["text"]
    print(slow)
    # Oracle: the known 32270ms getClientPolicies REST HTTP step must top the list.
    assert "32270" in slow and "getClientPolicies" in slow, "slow_flows missed the known slow step"

    print("\n== slow_flows (flow='getClientPolicies', kind=step) ==")
    print(invoke(log_tools.slow_flows,
                 {"flow": "getClientPolicies", "kind": "step", "min_ms": 1})["content"][0]["text"])

    print("\n== status_breakdown ==")
    sb = invoke(log_tools.status_breakdown, {})["content"][0]["text"]
    print(sb)
    # Oracle: we saw 404 'Dynamic Api could not find a match' responses.
    assert "404" in sb, "status_breakdown missing expected 404 responses"

    print("\nALL CHECKS PASSED")


if __name__ == "__main__":
    main()
