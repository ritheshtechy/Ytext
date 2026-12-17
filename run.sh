#!/usr/bin/env bash
# YText launcher for macOS/Linux:  ./run.sh
set -e
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Python 3 is not installed. Get it from https://www.python.org/downloads/"; exit 1; }

# Claude key: remembered in .ytext-key (only on this computer, never committed)
if [ -z "$ANTHROPIC_API_KEY" ] && [ -f .ytext-key ]; then export ANTHROPIC_API_KEY="$(cat .ytext-key)"; fi
if [ -z "$ANTHROPIC_API_KEY" ] && [ ! -d "$HOME/.config/anthropic" ]; then
  echo "YText needs a Claude API key for AI mode and translation."
  echo "Create one at https://console.anthropic.com (Settings > API keys)."
  echo "Press Enter without a key to skip: taking and reading transcripts still works."
  read -r -s -p "Paste your Claude API key: " k; echo
  if [ -n "$k" ]; then (umask 077; printf '%s' "$k" > .ytext-key); export ANTHROPIC_API_KEY="$k"; echo "Key saved for next time."; fi
fi

[ -d .venv ] || { echo "Setting up YText for the first time, this takes a minute..."; python3 -m venv .venv; }
. .venv/bin/activate
pip install -q --disable-pip-version-check -r ytext/requirements.txt
echo "YText is opening in your browser. Keep this window open while you use it (Ctrl+C to stop)."
python -m ytext "$@"
