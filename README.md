# RCA Agent — designer-server logs

An interactive root-cause-analysis agent over the exported Rancher pod logs of the
Sapiens `designer-runtime-server`. Built on the **Claude Agent SDK** (Python).

The agent reads the logs (read-only), reconstructs request traces, aggregates
errors and latency, and explains likely root causes with evidence.

## Layout
| File | Purpose |
|------|---------|
| `config.py` | Log directory, model. Override via env (`RCA_LOG_DIR`, `RCA_MODEL`). |
| `log_tools/` | Custom in-process MCP tools package — one module per tool + `_common.py` helpers; `__init__.py` wires them into the `logs` MCP server and exports `log_server` / `TOOL_NAMES`. |
| `agent.py` | Interactive CLI (`ClaudeSDKClient`) with the SRE system prompt. |
| `ask.py` | One-shot / scriptable query. |
| `verify.py` | Offline smoke test (no LLM/auth) with oracle assertions. |

### Tools
| Tool | What it computes |
|------|------------------|
| `list_logs` | Files, event counts, per-file time range. |
| `error_summary` | error/warn events ranked by message \| module \| flow \| status. |
| `get_trace` | Full timeline for one `transactionId`/`requestId`, stitched across replicas. |
| `parse_logs` | Filtered event slices (file/level/module/time/substring). |
| `slow_flows` | Slowest step/flow executions (parses `… execution time N(ms)`), with backend attribution via step `type`. |
| `status_breakdown` | HTTP method × response-status matrix + non-2xx examples. |

## Setup (Windows)
A virtualenv lives in `.venv` (Python 3.12).

```powershell
# install deps (already done during scaffold)
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Auth
On this machine the agent runs with **no API key** — the bundled CLI inherits the
existing Claude Code subscription login (verified end-to-end). This contradicts the
SDK docs (which describe `ANTHROPIC_API_KEY` as the only supported method) and is
unsupported, so keep an API key as a reliable fallback if it ever stops working:

```powershell
$env:ANTHROPIC_API_KEY = "sk-ant-..."
```

## Run
```powershell
.venv\Scripts\python.exe agent.py
```
Then ask, e.g.:
- `list the log files and their time ranges`
- `summarize the errors grouped by message`
- `why did transaction a8c8feff-14a2-4569-8780-747a20839aea fail?`

Type `exit` to quit.

## Roadmap
- **P1 (done):** scaffold, `list_logs` + `error_summary`, interactive loop.
- **P2 (done):** `parse_logs`, `get_trace` (cross-replica trace stitching).
- **P3 (done):** `slow_flows`, `status_breakdown` aggregations.
- **P4:** prompt tuning, golden Q&A evals, optional Markdown RCA report.
