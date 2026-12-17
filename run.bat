@echo off
REM One-step launcher (Windows): creates a virtualenv, installs YText and opens it in your browser.
cd /d "%~dp0"
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
pip install -q -r ytext\requirements.txt
python -m ytext %*
pause
