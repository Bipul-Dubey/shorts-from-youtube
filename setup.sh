#!/usr/bin/env bash
# One-time setup. Requires Python 3.12 exactly and ffmpeg.
set -e
cd "$(dirname "$0")"

if ! command -v python3.12 >/dev/null 2>&1; then
  echo "Python 3.12 not found. Install it with:  brew install python@3.12"
  exit 1
fi
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg not found. Install it with:  brew install ffmpeg"
  exit 1
fi

# Recreate the venv if it was built with any other Python version
if [ -x .venv/bin/python ] && ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'; then
  echo "Existing .venv is not Python 3.12, recreating it..."
  rm -rf .venv
fi
[ -d .venv ] || python3.12 -m venv .venv

source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
[ -f .env ] || cp .env.example .env

echo
echo "Setup done with $(python --version). Add your GROQ_API_KEY to .env, then run ./run.sh"
