#!/usr/bin/env bash
# Pull the latest code and restart. Run from anywhere: bash deploy/update.sh
# Your data (data/: recordings, settings, token) and .env are never touched.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -d .git ] && [ "${1:-}" != "--no-restart" ]; then git pull --ff-only; fi
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r backend/requirements-server.txt
(cd frontend && npm ci --no-audit --no-fund && npx vite build)
if [ "${1:-}" != "--no-restart" ]; then sudo systemctl restart gex && echo "Restarted. journalctl -u gex -f"; fi
