@echo off
REM YText launcher for Windows: double-click this file.
cd /d "%~dp0"
title YText

where python >nul 2>&1
if errorlevel 1 (
  echo Python is not installed. Install it from https://www.python.org/downloads/
  echo During setup, tick "Add python.exe to PATH". Then double-click run.bat again.
  pause
  exit /b 1
)

if not "%ANTHROPIC_API_KEY%"=="" goto haskey
echo.
echo YText needs a Claude API key for AI mode and translation.
echo Create one at https://console.anthropic.com  (Settings - API keys).
echo Press Enter without a key to skip: taking and reading transcripts still works.
set /p ANTHROPIC_API_KEY=Paste your Claude API key: 
if "%ANTHROPIC_API_KEY%"=="" goto haskey
setx ANTHROPIC_API_KEY "%ANTHROPIC_API_KEY%" >nul
echo Key saved for next time.
:haskey

if not exist .venv (
  echo Setting up YText for the first time, this takes a minute...
  python -m venv .venv
)
call .venv\Scripts\activate.bat
pip install -q --disable-pip-version-check -r ytext\requirements.txt
if errorlevel 1 (
  echo Installing failed. Check your internet connection and try again.
  pause
  exit /b 1
)
echo.
echo YText is opening in your browser. Keep this window open while you use it.
python -m ytext %*
pause
