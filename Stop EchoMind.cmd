@echo off
setlocal
title Stop EchoMind
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" launch.py --stop
) else (
    python launch.py --stop
)
if errorlevel 1 pause
