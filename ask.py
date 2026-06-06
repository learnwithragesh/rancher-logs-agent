"""One-shot, non-interactive RCA query.

Usage:
  .venv\\Scripts\\python.exe ask.py "why did transaction <id> fail?"

Runs a single agent turn via query() and prints the answer. Useful for scripted
/ batch use and for smoke-testing auth without the interactive REPL.
"""
import asyncio
import sys

# Windows consoles default to cp1252; agent answers contain Unicode (≈, →, …).
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from claude_agent_sdk import query, ClaudeAgentOptions

import config
from log_tools import log_server, TOOL_NAMES
from agent import SYSTEM_PROMPT


async def run(question: str):
    options = ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT,
        cwd=config.LOG_DIR,
        mcp_servers={"logs": log_server},
        allowed_tools=["Read", "Grep", "Glob", *TOOL_NAMES],
        disallowed_tools=["Write", "Edit", "Bash", "NotebookEdit"],
        permission_mode="acceptEdits",
        **({"model": config.MODEL} if config.MODEL else {}),
    )

    async for msg in query(prompt=question, options=options):
        content = getattr(msg, "content", None)
        if content:
            for block in content:
                if hasattr(block, "text"):
                    print(block.text, end="", flush=True)
                elif hasattr(block, "name"):
                    print(f"\n  [tool: {block.name}]", flush=True)
        if type(msg).__name__ == "ResultMessage":
            print()


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]).strip() or "List the log files and their time ranges using the list_logs tool."
    asyncio.run(run(q))
