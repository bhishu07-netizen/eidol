#!/usr/bin/env bash
# Mac / Linux: measure how fast EIDOL replies (local brain + free cloud brains)
cd "$(dirname "$0")" || exit 1
if [ ! -x ./.venv/bin/python ]; then echo "Run start.command (Mac) or start.sh (Linux) once first."; exit 1; fi
PYTHONUTF8=1 ./.venv/bin/python scripts/speedtest.py "$@"
