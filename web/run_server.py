"""Backend launcher that forces the Windows Proactor event loop.

Why this exists: the Claude Agent SDK starts the `claude` CLI as a subprocess.
On Windows, asyncio can only spawn subprocesses on the *Proactor* event loop —
the *Selector* loop raises NotImplementedError. uvicorn's `--reload` flag forces
the Selector loop (see uvicorn/loops/asyncio.py), which breaks the SDK. Running
without reload uses Proactor; this launcher pins it explicitly so it works no
matter how it's invoked.

Run from the project root (D:\\JMeter-LV\\Rancher-Log-Analyser):
    .venv\\Scripts\\python.exe web\\run_server.py
Optional env: RCA_HOST, RCA_PORT.
"""
import asyncio
import os
import sys

# Running `python web/run_server.py` puts web/ on sys.path, not the project root.
# Add the root so `web.server` and its siblings (config, agent, log_tools) import.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "web.server:app",
        host=os.environ.get("RCA_HOST", "127.0.0.1"),
        port=int(os.environ.get("RCA_PORT", "8000")),
        reload=False,  # reload forces the Selector loop on Windows — keep it off
    )
