# Dev launcher: starts the API backend (port 8000) and the Vite dev server
# (port 5173, proxies /api -> 8000) in separate windows.
# Run from the project root:  .\web\run-dev.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent

Write-Host "Starting RCA web backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
# Use the launcher (forces the Windows Proactor loop). Do NOT add uvicorn
# --reload here: on Windows it switches to the Selector loop, which can't spawn
# the Claude CLI subprocess the Agent SDK needs.
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "Set-Location '$root'; .\.venv\Scripts\python.exe web\run_server.py"
)

Write-Host "Starting Vite dev server on http://localhost:5173 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "Set-Location '$root\web\frontend'; npm run dev"
)

Write-Host "`nOpen http://localhost:5173 in your browser." -ForegroundColor Green
