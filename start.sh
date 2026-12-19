#!/bin/bash
# EIDOL launcher for macOS and Linux. (Windows: double-click start.bat)
# First run downloads EIDOL's brain (a few GB). Needs internet once.
cd "$(dirname "$0")"
OS=$(uname -s)
echo ""
echo "   E I D O L      a presence"
echo "   ---------------------------"
pause() { read -n 1 -s -r -p "Press any key to close"; echo; }
[ -f .env ] || cp .env.example .env
# Upgrading: add any new settings from .env.example that your .env doesn't have yet (your values are kept).
NEWKEYS=$(grep -E '^[A-Z_]+=' .env.example | while IFS= read -r l; do k=${l%%=*}; grep -q "^$k=" .env || echo "$l"; done)
[ -n "$NEWKEYS" ] && printf '\n# added by the v16.1 update\n%s\n' "$NEWKEYS" >> .env
sedi() { if [ "$OS" = "Darwin" ]; then sed -i '' "$@"; else sed -i "$@"; fi; }
setenv() { if grep -q "^$1=" .env; then sedi "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi; }
getenv() { grep "^$1=" .env | head -1 | cut -d= -f2- | sed 's/^ *//;s/ *$//'; }

# ---------- 1. Python 3.10+ ----------
PY=""
for c in python3.12 python3.13 python3.11 python3.10 python3; do
  if command -v $c >/dev/null && $c -c 'import sys; exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then PY=$c; break; fi
done
if [ -z "$PY" ]; then
  echo "x EIDOL needs Python 3.10 or newer."
  if [ "$OS" = "Darwin" ]; then open "https://www.python.org/downloads/"; else echo "  Install it: sudo apt install python3 python3-venv   (or your distro's equivalent)"; fi
  pause; exit 1
fi
if [ "$OS" = "Linux" ] && ! $PY -c 'import venv, ensurepip' 2>/dev/null; then
  echo "x Python's venv module is missing. Run: sudo apt install python3-venv"; pause; exit 1
fi
echo "ok Python $($PY --version | cut -d' ' -f2)"

# ---------- 2. Ollama (runs the brain) ----------
OLLAMA=$(command -v ollama || true)
[ -z "$OLLAMA" ] && [ -x /Applications/Ollama.app/Contents/Resources/ollama ] && OLLAMA=/Applications/Ollama.app/Contents/Resources/ollama
if [ -z "$OLLAMA" ]; then
  if [ "$OS" = "Darwin" ]; then
    if command -v brew >/dev/null; then brew install --cask ollama || brew install ollama
    else echo "x Install Ollama from the page that opened, open it once, then run me again."; open "https://ollama.com/download/mac"; pause; exit 1; fi
  else
    read -r -p "Ollama (the engine for EIDOL's brain) isn't installed. Install it now? (needs your password) [Y/n] " A
    [[ "$A" =~ ^[Nn] ]] && exit 1
    curl -fsSL https://ollama.com/install.sh | sh || { echo "x Ollama install failed"; pause; exit 1; }
  fi
  OLLAMA=$(command -v ollama || echo /Applications/Ollama.app/Contents/Resources/ollama)
fi
if ! curl -s -m 2 http://localhost:11434/api/tags >/dev/null; then
  echo "Starting Ollama..."
  export OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0   # v16.1 speed: smaller memory cache, fits small GPUs
  if [ "$OS" = "Darwin" ]; then open -ga Ollama 2>/dev/null || ("$OLLAMA" serve >/dev/null 2>&1 &); else ("$OLLAMA" serve >/dev/null 2>&1 &); fi
  for i in $(seq 1 30); do curl -s -m 1 http://localhost:11434/api/tags >/dev/null && break; sleep 1; done
fi
curl -s -m 2 http://localhost:11434/api/tags >/dev/null || { echo "x Ollama didn't start. Start it manually and retry."; pause; exit 1; }
echo "ok Ollama"
have() { "$OLLAMA" list | awk '{print $1}' | grep -qx "$1"; }

# ---------- 3. Brain sized to this machine ----------
MODEL=$(getenv EIDOL_MODEL)
if [ -z "$MODEL" ]; then
  if [ "$OS" = "Darwin" ]; then RAM=$(( $(sysctl -n hw.memsize) / 1073741824 )); else RAM=$(( $(grep MemTotal /proc/meminfo | awk '{print $2}') / 1048576 )); fi
  VRAM=0
  command -v nvidia-smi >/dev/null && VRAM=$(( $(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -1) / 1024 ))
  # A 3-7 GB NVIDIA GPU decides first: a model that fits on the GPU is far faster than a bigger one on the CPU.
  if   [ "$VRAM" -ge 3 ] && [ "$VRAM" -le 7 ]; then MODEL=qwen3:4b-instruct
  elif [ "$RAM" -ge 16 ]; then MODEL=qwen3:8b
  else MODEL=qwen3:4b-instruct; fi
  echo "   ${RAM} GB RAM$([ "$VRAM" -gt 0 ] && echo ", ${VRAM} GB NVIDIA GPU") -> brain: $MODEL"
  setenv EIDOL_MODEL "$MODEL"
fi
have "$MODEL" || { echo "Downloading EIDOL's brain ($MODEL), one time..."; "$OLLAMA" pull "$MODEL" || { echo "x Download failed"; pause; exit 1; }; }
echo "ok Brain $MODEL"
EMB=$(getenv EMBED_MODEL); EMB=${EMB:-nomic-embed-text}
have "$EMB" || have "$EMB:latest" || "$OLLAMA" pull "$EMB"
mkdir -p data
VMODEL=$(getenv VISION_MODEL)
if [ -n "$VMODEL" ] && ! have "$VMODEL" && [ ! -f data/.no_eyes ]; then
  read -r -p "Give EIDOL eyes ($VMODEL, ~3 GB) so it can see your screen? [y/N] " A
  if [[ "$A" =~ ^[Yy] ]]; then "$OLLAMA" pull "$VMODEL"; else touch data/.no_eyes; fi
fi

# ---------- 4. Python parts ----------
HASH=$(cat requirements.txt requirements-voice.txt | (shasum 2>/dev/null || sha1sum) | cut -d' ' -f1)
if [ ! -x .venv/bin/python ] || [ "$(cat .venv/.req_hash 2>/dev/null)" != "$HASH" ]; then
  echo "Installing components..."
  [ -x .venv/bin/python ] || $PY -m venv .venv || { echo "x venv failed"; pause; exit 1; }
  ./.venv/bin/pip install -q --upgrade pip
  ./.venv/bin/pip install -q -r requirements.txt || { echo "x Install failed. Check internet."; pause; exit 1; }
  ./.venv/bin/pip install -q -r requirements-voice.txt || echo "! Voice input (Whisper) didn't install. Typing still works."
  echo "$HASH" > .venv/.req_hash
fi
echo "ok Components"
if [ "$OS" = "Linux" ]; then
  for t in xdotool xprintidle espeak-ng; do command -v $t >/dev/null || MISSING="$MISSING $t"; done
  [ -n "$MISSING" ] && echo "   tip: for app tracking and voice on Linux:  sudo apt install$MISSING"
fi

# ---------- 5. Who are you? ----------
if [ -z "$(getenv USER_NAME)" ]; then
  read -r -p "What's your name? " UNAME
  [ -n "$UNAME" ] && setenv USER_NAME "$UNAME" && [ -z "$(getenv TWIN_NAMES)" ] && setenv TWIN_NAMES "$UNAME"
fi
[ "$OS" = "Darwin" ] && echo "   macOS will ask for a few permissions the first time. Allow them, that's how EIDOL sees your day."
PYTHONUTF8=1 ./.venv/bin/python server.py
