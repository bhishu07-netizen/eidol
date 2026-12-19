@echo off
rem Windows: double-click to train EIDOL on you
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\windows\train.ps1"
