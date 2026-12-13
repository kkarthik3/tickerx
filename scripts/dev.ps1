# Development: API with auto-reload on :8800 and Vite dev server on :5173 (proxies /api and /ws)
$root = Split-Path -Parent $PSScriptRoot
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\backend'; uv run python -m uvicorn app.asgi:app --reload --port 8800"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\frontend'; npm run dev"
