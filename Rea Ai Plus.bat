@echo off
title Rea Ai Plus
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m rea_ai_plus.main
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m rea_ai_plus.main
) else (
    uv run python -m rea_ai_plus.main
)
