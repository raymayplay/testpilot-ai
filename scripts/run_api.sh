#!/usr/bin/env bash
# Start the TestPilot API with auto-reload for local development.
# Binds to localhost only; override with HOST=0.0.0.0 if you know you need it.
set -euo pipefail
cd "$(dirname "$0")/.."

exec uvicorn app.main:app --app-dir backend --reload \
  --host "${HOST:-127.0.0.1}" --port "${PORT:-8000}"
