#!/usr/bin/env bash
# Serve the API and the built UI on http://127.0.0.1:8000 (localhost only).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ -f "$ROOT/.env" ] && set -a && . "$ROOT/.env" && set +a
cd "$ROOT/backend"
exec .venv/bin/python -m uvicorn backtester.api:app --host 127.0.0.1 --port "${PORT:-8000}"
