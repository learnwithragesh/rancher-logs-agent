# RCA Agent — Web Chat Bot

A browser chat UI over the same RCA agent the CLI (`agent.py`) uses. It reuses the
project's system prompt, the in-process `logs` MCP tools, and the read-only tool
policy — only the transport changes (HTTP + streaming Server-Sent Events).

```
web/
├── server.py            # Starlette + SSE backend (wraps ClaudeSDKClient per session)
├── requirements-web.txt # backend deps (already in the project .venv)
├── run-dev.ps1          # starts backend + Vite dev server
└── frontend/            # Vite + React chat UI
    ├── src/App.jsx      # chat component (streaming, tool chips, sessions)
    └── src/api.js       # SSE client (POST /api/chat, parses the event stream)
```

## How it works
- **Backend** (`server.py`): keeps one persistent `ClaudeSDKClient` per browser
  session (a `session_id` in `localStorage`), so follow-up questions retain context
  just like the CLI REPL. `POST /api/chat` streams the turn back as SSE events:
  `session`, `text` (token deltas), `tool` (each tool call), `done`, `error`.
- **Frontend**: React app that streams the response into the chat bubble live and
  shows which tools (e.g. `slow_flows`, `get_trace`) the agent invoked.

## API
| Method | Path | Body | Returns |
|--------|------|------|---------|
| GET  | `/api/health` | — | `{status, log_dir, model}` |
| POST | `/api/chat`   | `{session_id, message}` | `text/event-stream` |
| POST | `/api/reset`  | `{session_id}` | drops that session's history |

## Run — development (two servers, hot reload)
From the project root (`D:\JMeter-LV\Rancher-Log-Analyser`):

```powershell
# one-shot helper (opens two windows)
.\web\run-dev.ps1
```

…or manually in two terminals:

```powershell
# 1) backend (Proactor loop — see note below)
.venv\Scripts\python.exe web\run_server.py

# 2) frontend (proxies /api -> :8000)
cd web\frontend
npm install      # first time only
npm run dev
```

Open <http://localhost:5173>.

> **Windows note — do NOT run the backend with uvicorn `--reload`.**
> The Agent SDK launches the `claude` CLI as a subprocess, which on Windows only
> works on the *Proactor* event loop. uvicorn's `--reload` switches to the
> *Selector* loop and you get `NotImplementedError` /
> `CLIConnectionError: Failed to start Claude Code`. `web\run_server.py` pins the
> Proactor loop (and has `reload=False`). Restart it manually to pick up backend
> code changes; the React front-end still hot-reloads on its own.

## Run — production (single server)
Build the front-end once; `server.py` then serves it at `/` (no CORS, no Vite):

```powershell
cd web\frontend
npm run build
cd ..\..
.venv\Scripts\python.exe web\run_server.py
```

Open <http://127.0.0.1:8000>.

## Auth & logs
Same as the CLI: runs against the local Claude subscription login (no API key on
this machine), and reads logs from `RCA_LOG_DIR` (default `D:\Rancher-Logs\Logs`).
