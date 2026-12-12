#!/usr/bin/env bash
# One command: starts the API and serves the web app on http://127.0.0.1:8000
set -euo pipefail
cd "$(dirname "$0")/.."
exec uv run uvicorn storm_desk.api:app --host 127.0.0.1 --port "${PORT:-8000}" "$@"
