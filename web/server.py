"""Web backend for the RCA agent — a chat-bot API over the designer-server logs.

Wraps the same Claude Agent SDK setup used by agent.py (system prompt, in-process
`logs` MCP tools, read-only tool policy) and exposes it over HTTP with streaming
Server-Sent Events so a browser front-end can have a live conversation.

Run:
  .venv\\Scripts\\python.exe -m uvicorn web.server:app --reload --port 8000
(run from the project root: D:\\JMeter-LV\\Rancher-Log-Analyser)

Endpoints:
  GET  /api/health           -> liveness + log dir
  POST /api/chat   {session_id, message}  -> text/event-stream of the agent turn
  POST /api/reset  {session_id}            -> drop a session's conversation

Each browser session keeps its own persistent ClaudeSDKClient so multi-turn
context (follow-up questions) works just like the CLI REPL.
"""
import asyncio
import json
import sys
import uuid
from contextlib import suppress

# Match the CLI entrypoints: Windows consoles/loggers default to cp1252 and the
# agent emits Unicode (≈, →, …).
with suppress(Exception):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, FileResponse
from starlette.routing import Route, Mount
from starlette.staticfiles import StaticFiles
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from sse_starlette.sse import EventSourceResponse

from claude_agent_sdk import ClaudeSDKClient, ClaudeAgentOptions

import os

# Allow running as a module (`python -m uvicorn web.server:app`) from the project
# root, where `config`, `agent`, and `log_tools` are importable.
import config
from log_tools import log_server, TOOL_NAMES
from agent import SYSTEM_PROMPT


def _build_options() -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT,
        cwd=config.LOG_DIR,
        mcp_servers={"logs": log_server},
        allowed_tools=["Read", "Grep", "Glob", *TOOL_NAMES],
        disallowed_tools=["Write", "Edit", "Bash", "NotebookEdit"],
        permission_mode="acceptEdits",
        **({"model": config.MODEL} if config.MODEL else {}),
    )


def _check_subprocess_capable_loop() -> None:
    """Fail fast with a clear message if we're on a loop that can't spawn the CLI.

    On Windows, the Agent SDK launches the `claude` CLI as a subprocess, which
    only works on the Proactor event loop. uvicorn's --reload forces the Selector
    loop, where this raises a cryptic NotImplementedError deep in the SDK.
    """
    if sys.platform != "win32":
        return
    loop = asyncio.get_running_loop()
    if type(loop).__name__ == "SelectorEventLoop":
        raise RuntimeError(
            "Running on Windows SelectorEventLoop, which cannot spawn the Claude "
            "CLI subprocess. Start the backend via `python web\\run_server.py` "
            "(or uvicorn WITHOUT --reload) so it uses the Proactor loop."
        )


class Session:
    """One persistent agent connection + a lock to serialize its turns."""

    def __init__(self) -> None:
        self.client = ClaudeSDKClient(options=_build_options())
        self.lock = asyncio.Lock()
        self.connected = False

    async def ensure_connected(self) -> None:
        if not self.connected:
            _check_subprocess_capable_loop()
            await self.client.connect()
            self.connected = True

    async def close(self) -> None:
        if self.connected:
            with suppress(Exception):
                await self.client.disconnect()
            self.connected = False


class SessionManager:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def get(self, session_id: str) -> Session:
        sess = self._sessions.get(session_id)
        if sess is None:
            sess = Session()
            self._sessions[session_id] = sess
        return sess

    async def reset(self, session_id: str) -> None:
        sess = self._sessions.pop(session_id, None)
        if sess is not None:
            await sess.close()

    async def close_all(self) -> None:
        for sess in list(self._sessions.values()):
            await sess.close()
        self._sessions.clear()


SESSIONS = SessionManager()


def _sse(event_type: str, **fields) -> dict:
    """Shape an SSE event for EventSourceResponse (data is a JSON string)."""
    return {"data": json.dumps({"type": event_type, **fields})}


async def _stream_turn(session: Session, message: str):
    """Yield SSE events for a single agent turn: text deltas, tool calls, done."""
    await session.ensure_connected()
    await session.client.query(message)

    try:
        async for msg in session.client.receive_response():
            content = getattr(msg, "content", None)
            if content:
                for block in content:
                    if hasattr(block, "text") and block.text:
                        yield _sse("text", text=block.text)
                    elif hasattr(block, "name"):
                        yield _sse("tool", name=block.name)
            if type(msg).__name__ == "ResultMessage":
                break
    except Exception as exc:  # surface agent/transport errors to the client
        yield _sse("error", message=f"{type(exc).__name__}: {exc}")
        return

    yield _sse("done")


# ---- routes ---------------------------------------------------------------

async def health(_request: Request) -> JSONResponse:
    return JSONResponse(
        {"status": "ok", "log_dir": config.LOG_DIR, "model": config.MODEL or "default"}
    )


async def chat(request: Request):
    body = await request.json()
    message = (body.get("message") or "").strip()
    session_id = body.get("session_id") or str(uuid.uuid4())
    if not message:
        return JSONResponse({"error": "message is required"}, status_code=400)

    session = SESSIONS.get(session_id)

    async def event_generator():
        # Serialize turns per session — ClaudeSDKClient can't run concurrent queries.
        if session.lock.locked():
            yield _sse("error", message="A previous question is still being answered.")
            return
        async with session.lock:
            # Echo the resolved session id so the client can persist it.
            yield _sse("session", session_id=session_id)
            async for event in _stream_turn(session, message):
                yield event

    return EventSourceResponse(event_generator())


async def reset(request: Request) -> JSONResponse:
    body = await request.json()
    session_id = body.get("session_id")
    if session_id:
        await SESSIONS.reset(session_id)
    return JSONResponse({"status": "reset", "session_id": session_id})


from contextlib import asynccontextmanager


@asynccontextmanager
async def _lifespan(_app):
    yield
    await SESSIONS.close_all()


# ---- app ------------------------------------------------------------------

_FRONTEND_DIST = os.path.join(os.path.dirname(__file__), "frontend", "dist")

routes = [
    Route("/api/health", health, methods=["GET"]),
    Route("/api/chat", chat, methods=["POST"]),
    Route("/api/reset", reset, methods=["POST"]),
]

# Serve the built React app if it exists (production: single-origin, no CORS need).
if os.path.isdir(_FRONTEND_DIST):
    async def spa_index(_request: Request):
        return FileResponse(os.path.join(_FRONTEND_DIST, "index.html"))

    routes.append(Mount("/assets", app=StaticFiles(directory=os.path.join(_FRONTEND_DIST, "assets"))))
    routes.append(Route("/", spa_index, methods=["GET"]))

# CORS so the Vite dev server (http://localhost:5173) can call the API in dev.
middleware = [
    Middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
]

app = Starlette(
    debug=True,
    routes=routes,
    middleware=middleware,
    lifespan=_lifespan,
)
