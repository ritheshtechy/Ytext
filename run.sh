#!/usr/bin/env bash
# One-step launcher (macOS/Linux): creates a virtualenv, installs deps, starts the web UI.
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt
streamlit run app.py
