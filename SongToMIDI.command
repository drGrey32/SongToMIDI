#!/usr/bin/env bash
# Double-click this file (macOS) or run ./SongToMIDI.command (Linux) to start SongToMIDI.
# The first time, it installs SongToMIDI. To use the text version: ./SongToMIDI.command --terminal
cd "$(dirname "$0")" || exit 1
if [ ! -f .venv/installed.ok ]; then
  bash install.sh || { echo; read -r -p "Press Enter to close this window. " _; exit 1; }
fi
if [ $# -eq 0 ]; then
  if [ "$(uname -s)" = "Darwin" ] && [ -d SongToMIDI.app ]; then
    open SongToMIDI.app            # runs with no Terminal window; you can close this one
  else
    nohup .venv/bin/python start.pyw >/dev/null 2>&1 &
    disown
  fi
  exit 0
fi
exec .venv/bin/python start.pyw "$@"
