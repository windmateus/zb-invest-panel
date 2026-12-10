#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "Iniciando ZB Invest Panel em http://127.0.0.1:8000 ..."
cd "$ROOT_DIR/backend"
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
