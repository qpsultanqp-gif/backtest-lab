#!/usr/bin/env bash
# Development: API with auto-reload on :8000, Vite dev server on :5173 (proxies /api).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ -f "$ROOT/.env" ] && set -a && . "$ROOT/.env" && set +a
cd "$ROOT/backend"
.venv/bin/python -m uvicorn backtester.api:app --host 127.0.0.1 --port 8000 --reload &
API_PID=$!
trap 'kill $API_PID 2>/dev/null' EXIT
cd "$ROOT/frontend"
npm run dev
