#!/usr/bin/env bash
# YText launcher for macOS/Linux:  ./run.sh
set -e
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Python 3 is not installed. Get it from https://www.python.org/downloads/"; exit 1; }

# AI key: remembered in .ytext-key (only on this computer, never committed).
# A free Gemini key (AIza...) or a paid Claude key (sk-ant-...).
if [ -f .ytext-key ] && [ -z "$GEMINI_API_KEY$ANTHROPIC_API_KEY" ]; then
  k="$(cat .ytext-key)"; case "$k" in sk-ant-*) export ANTHROPIC_API_KEY="$k";; *) export GEMINI_API_KEY="$k";; esac
fi
if [ -z "$GEMINI_API_KEY$ANTHROPIC_API_KEY" ]; then
  echo "AI mode needs a key. Get a free one at https://aistudio.google.com/apikey (Create API key)."
  echo "Press Enter without a key to skip: taking, reading and translating transcripts still work."
  read -r -s -p "Paste your key: " k; echo
  if [ -n "$k" ]; then
    (umask 077; printf '%s' "$k" > .ytext-key)
    case "$k" in sk-ant-*) export ANTHROPIC_API_KEY="$k";; *) export GEMINI_API_KEY="$k";; esac
    echo "Key saved for next time."
  fi
fi

[ -d .venv ] || { echo "Setting up YText for the first time, this takes a minute..."; python3 -m venv .venv; }
. .venv/bin/activate
pip install -q --disable-pip-version-check -r ytext/requirements.txt
echo "YText is opening in your browser. Keep this window open while you use it (Ctrl+C to stop)."
python -m ytext "$@"
