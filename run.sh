#!/usr/bin/env bash
# Starts the FastAPI backend and the Streamlit UI together. Ctrl+C stops both.
set -e
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'; then
  echo "This project needs a Python 3.12 virtual environment. Follow the Setup steps in README.md."
  exit 1
fi

source .venv/bin/activate
uvicorn app.main:app --port 8000 &
API_PID=$!
trap 'kill $API_PID 2>/dev/null' EXIT
streamlit run ui/streamlit_app.py
