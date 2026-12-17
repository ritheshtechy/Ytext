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

if not "%GEMINI_API_KEY%%ANTHROPIC_API_KEY%"=="" goto haskey
echo.
echo AI mode needs a key. Get a free one at https://aistudio.google.com/apikey  (Create API key).
echo Press Enter without a key to skip: taking, reading and translating transcripts still work.
set "k="
set /p k=Paste your key: 
if "%k%"=="" goto haskey
if /i "%k:~0,7%"=="sk-ant-" (set "KEYNAME=ANTHROPIC_API_KEY") else (set "KEYNAME=GEMINI_API_KEY")
set "%KEYNAME%=%k%"
setx %KEYNAME% "%k%" >nul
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
