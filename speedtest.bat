@echo off
rem Windows: double-click to measure how fast EIDOL replies (local brain + free cloud brains)
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" (
  echo Run start.bat once first, so EIDOL's parts are installed.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" scripts\speedtest.py %*
echo.
pause
