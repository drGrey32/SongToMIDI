#!/usr/bin/env bash
# Double-click this file (macOS) or run ./SongToMIDI.command (Linux) to start SongToMIDI.
# In a downloaded folder it installs SongToMIDI, or updates the installed copy, then starts it.
# The text version: ./SongToMIDI.command --terminal
cd "$(dirname "$0")" || exit 1
if [ -f install.json ] && [ -x .venv/bin/python ]; then      # the program folder: start it
  if [ $# -eq 0 ]; then
    nohup .venv/bin/python start.pyw >/dev/null 2>&1 &
    disown
    exit 0
  fi
  exec .venv/bin/python start.pyw "$@"
fi
exec bash install.sh          # "--terminal" is for SongToMIDI, not for the installer
