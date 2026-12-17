#!/usr/bin/env bash
# One-step launcher (macOS/Linux): creates a virtualenv, installs YText and opens it in your browser.
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q -r ytext/requirements.txt
python -m ytext "$@"
