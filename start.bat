@echo off
cd /d "%~dp0"
if not exist .venv (
  echo First-time setup...
  python -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
  .venv\Scripts\python -m playwright install chromium
)
.venv\Scripts\python run.py %*
