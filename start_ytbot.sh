#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
if [ ! -x ".venv/Scripts/python.exe" ] && [ ! -x ".venv/bin/python" ]; then
  python3 -m venv .venv
  if [ -x ".venv/Scripts/python.exe" ]; then
    ".venv/Scripts/python.exe" -m pip install -r requirements.txt
  else
    ".venv/bin/python" -m pip install -r requirements.txt
  fi
fi
if [ -x ".venv/Scripts/python.exe" ]; then
  exec ".venv/Scripts/python.exe" ytbot.py "$@"
else
  exec ".venv/bin/python" ytbot.py "$@"
fi