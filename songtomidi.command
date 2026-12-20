#!/usr/bin/env bash
# Double-click (macOS) or run ./songtomidi.command to start SongToMIDI.
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || bash install.sh
exec .venv/bin/python -m songtomidi "$@"
