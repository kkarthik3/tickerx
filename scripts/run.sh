#!/usr/bin/env bash
# Build the UI (if needed) and start the platform on http://127.0.0.1:8800
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
if [[ "${1:-}" == "--rebuild" || ! -f "$root/frontend/dist/index.html" ]]; then
  (cd "$root/frontend" && npm ci && npm run build)
fi
cd "$root/backend" && uv sync && exec uv run python -m app "${@:2}"
