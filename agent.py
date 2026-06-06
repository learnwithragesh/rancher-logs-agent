"""Interactive RCA agent over the designer-server logs.

Run:  .venv\\Scripts\\python.exe agent.py
Ask questions like:
  - how many errors are in the logs, grouped by message?
  - why did transaction a8c8feff-14a2-4569-8780-747a20839aea fail?
  - which flows are the slowest and what is the upstream cause?
Type 'exit' or 'quit' to leave.
"""
import asyncio
import sys

# Windows consoles default to cp1252; agent answers contain Unicode (≈, →, …).
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from claude_agent_sdk import ClaudeSDKClient, ClaudeAgentOptions

import config
from log_tools import log_server, TOOL_NAMES


SYSTEM_PROMPT = """\
You are an SRE assistant performing root-cause analysis on logs from the Sapiens
"designer-runtime-server" (a low-code flow-execution engine) running as three
Kubernetes pod replicas behind Rancher. The logs are line-delimited JSON.

Key facts about the data:
- Every event has: application, level (debug|info|warn|error), message, module,
  timestamp (ISO-8601), and a metadata object.
- metadata usually carries requestId AND transactionId. A single inbound request
  spawns sub-requests, each with its OWN transactionId, so a logical user action
  spans MULTIPLE transactionIds linked by requestId / call order. Reconstruct
  traces accordingly.
- Lifecycle of a request: "Request" -> "Start API handling" -> "Start flow" /
  "Start step" -> "Step execution time" -> "End flow" -> "End API handling" ->
  "Response". The final HTTP status is on the "Response" event (metadata.
  statusCode); method/path are on the "Request"/"API handling" events.
- "Flow execution time" / "Step execution time" values are in milliseconds and
  are logged as text, e.g. "Step execution time 32270(ms)". Steps of type
  'rest-new'/'mixedflow' are outbound backend calls, so a slow step of that type
  attributes the latency to an upstream backend, not designer-server.
- A backend response header "measurement-alis-sl ... elapsed time: <ms>" is the
  BACKEND SL layer's self-reported time — use it to attribute slowness upstream,
  not to the designer-server itself.
- 404 "Dynamic Api - Could not find a match for path '/' and method 'GET'" is
  almost always Kubernetes health-probe / liveness noise, not a real failure.
  Call that out rather than treating it as an incident.
- coreSuiteFlowPrologue / coreSuiteFlowEpilog (and the SL variants) are wrapper
  flows around real business flows — focus RCA on the business flow in between.

How to work:
- Prefer the custom 'logs' tools for computed answers: list_logs (orient),
  error_summary (ranked errors), get_trace (single request timeline across
  replicas), parse_logs (filtered slicing), slow_flows (latency ranking +
  backend attribution), status_breakdown (method x status matrix, non-2xx list).
- Use Grep / Glob / Read for exact lines and stack traces.
- Always cite evidence: transactionId, flow name, timing, status code, log line.
- Be precise about whether a fault is in designer-server or an upstream backend.
"""


async def main():
    options = ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT,
        cwd=config.LOG_DIR,                       # built-in tools operate on the logs
        mcp_servers={"logs": log_server},
        allowed_tools=["Read", "Grep", "Glob", *TOOL_NAMES],
        disallowed_tools=["Write", "Edit", "Bash", "NotebookEdit"],
        permission_mode="acceptEdits",            # no prompts for the read-only set above
        **({"model": config.MODEL} if config.MODEL else {}),
    )

    print("RCA agent ready. Ask a question, or type 'exit'.\n"
          f"(logs: {config.LOG_DIR})\n")

    async with ClaudeSDKClient(options=options) as client:
        loop = asyncio.get_event_loop()
        while True:
            try:
                question = await loop.run_in_executor(None, input, "rca> ")
            except (EOFError, KeyboardInterrupt):
                print()
                break
            question = question.strip()
            if not question:
                continue
            if question.lower() in ("exit", "quit"):
                break

            await client.query(question)
            async for msg in client.receive_response():
                # Assistant text + tool-call visibility
                content = getattr(msg, "content", None)
                if content:
                    for block in content:
                        if hasattr(block, "text"):
                            print(block.text, end="", flush=True)
                        elif hasattr(block, "name"):
                            print(f"\n  [tool: {block.name}]", flush=True)
                # Final result line
                if type(msg).__name__ == "ResultMessage":
                    print()  # newline after the turn
    print("Bye.")


if __name__ == "__main__":
    asyncio.run(main())
