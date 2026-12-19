@echo off
REM Run this on the computer that draws pictures (the one with the NVIDIA GPU). One time setup, then it just runs.
cd /d "%~dp0"
if not exist .venv (
  python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cu121
  .venv\Scripts\python -m pip install -r requirements.txt
)
.venv\Scripts\python image_server.py
pause
