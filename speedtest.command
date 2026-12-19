#!/usr/bin/env bash
# Mac: double-click to measure how fast EIDOL replies
cd "$(dirname "$0")" && bash speedtest.sh "$@"
echo; read -r -p "Press Enter to close"
