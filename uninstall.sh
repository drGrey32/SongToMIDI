#!/usr/bin/env bash
# Removes SongToMIDI from this computer (macOS and Linux). Your MIDI files stay where they are.
#   macOS: bash ~/Library/Application\ Support/SongToMIDI/App/uninstall.sh
#   Linux: bash ~/.local/share/SongToMIDI/app/uninstall.sh
cd "$(dirname "$0")" || exit 1
APP_HOME="$(pwd)"
[ -f "$APP_HOME/install.json" ] || { echo "  This is not the SongToMIDI program folder. Nothing was removed."; exit 1; }
echo
echo "  Remove SongToMIDI"
echo "  Program folder: $APP_HOME"
echo
read -r -p "  Remove SongToMIDI from this computer? Your MIDI files stay. Type y, then press Enter: " ANSWER
case "$ANSWER" in [Yy]*) ;; *) echo "  Nothing was removed."; exit 0 ;; esac
read -r -p "  The program and its parts (about 3 to 5 GB) are always removed. Also remove the downloaded models (about 1 GB), the history of your last songs and your settings? Type y or n: " ALL

if [ "$(uname -s)" = "Darwin" ]; then
  CACHE="$HOME/Library/Caches/SongToMIDI"
  rm -rf "$HOME/Applications/SongToMIDI.app"
  DATA=("$CACHE" "$HOME/Library/Application Support/SongToMIDI")
else
  CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/SongToMIDI"
  rm -f "${XDG_DATA_HOME:-$HOME/.local/share}/applications/songtomidi.desktop"
  DATA=("$CACHE" "${XDG_CONFIG_HOME:-$HOME/.config}/SongToMIDI")
fi

# Close SongToMIDI when it is open: the window writes its process number in window.json. The icons start it as
# ".venv/bin/python start.pyw" in the program folder, the installer with the full path.
PID="$(grep -o '"pid": *[0-9]*' "$CACHE/window.json" 2>/dev/null | grep -o '[0-9]*$')"
[ -n "$PID" ] && ps -p "$PID" -o command= 2>/dev/null | grep -q "start\.pyw" && kill "$PID" 2>/dev/null
pkill -f "$APP_HOME/start.pyw" 2>/dev/null
pkill -f "^\.venv/bin/python start\.pyw" 2>/dev/null
sleep 1
cd / && rm -rf "$APP_HOME" && rmdir "$(dirname "$APP_HOME")" 2>/dev/null
case "$ALL" in
  [Yy]*)
    rm -rf "${DATA[@]}"
    # The Hugging Face folder can be moved with HF_HUB_CACHE or HF_HOME. Remove only the SongToMIDI note model there.
    for HUB in "${HF_HUB_CACHE:-}" "${HF_HOME:+$HF_HOME/hub}" "${XDG_CACHE_HOME:-$HOME/.cache}/huggingface/hub" "$HOME/.cache/huggingface/hub"; do
      [ -n "$HUB" ] && [ -d "$HUB" ] && rm -rf "$HUB"/models--kobimusic--dettato*
    done
    ;;
esac
echo
echo "  SongToMIDI is removed."
