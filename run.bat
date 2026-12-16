@echo off
REM One-step launcher (Windows): creates a virtualenv, installs deps, starts the web UI.
cd /d "%~dp0"
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
streamlit run app.py
