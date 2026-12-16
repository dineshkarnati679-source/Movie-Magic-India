@echo off
setlocal
cd /d "%~dp0"
set PY_CMD=python
where py >nul 2>nul && set PY_CMD=py
if not exist .venv\Scripts\python.exe %PY_CMD% -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
if not exist .env copy .env.example .env
echo.
echo Starting Movie Magic India at http://127.0.0.1:5000
echo Keep this window open. Press Ctrl+C to stop.
.venv\Scripts\python.exe app.py
