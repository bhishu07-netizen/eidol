#!/bin/bash
# Teach EIDOL's brain who you are (macOS / Linux). Runs fully on this computer.
cd "$(dirname "$0")"
echo ""
echo "   EIDOL . becoming you"
echo "   Fine-tuning a brain on your conversations, corrections and writing. Nothing leaves this computer."
echo ""
[ -x .venv/bin/python ] || { echo "x Run start first."; read -n 1 -s -r; exit 1; }
if [ "$(uname -s)" = "Darwin" ]; then PYTHONUTF8=1 caffeinate -i ./.venv/bin/python -m eidol.mirror.train
else PYTHONUTF8=1 ./.venv/bin/python -m eidol.mirror.train; fi
echo ""; read -n 1 -s -r -p "Press any key to close"
