#!/usr/bin/env bash
# One-time setup: Python venv + backend deps, frontend deps, production UI build.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-python3}"
"$PY" -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ required"'
cd "$ROOT/backend"
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install --upgrade pip >/dev/null
.venv/bin/pip install -r requirements.txt
cd "$ROOT/frontend"
npm install
npm run build
echo "Setup complete. Run ./scripts/start.sh and open http://127.0.0.1:8000"
