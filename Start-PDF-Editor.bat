@echo off
title PDF Editor
cd /d "%~dp0"
echo Starting PDF Editor... browser will open in a few seconds.
start "" cmd /c "timeout /t 3 >nul & start http://127.0.0.1:8000"
".venv\Scripts\python.exe" -m uvicorn app:app --host 127.0.0.1 --port 8000
echo.
echo Server stopped. Press any key to close.
pause >nul
