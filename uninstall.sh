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
read -r -p "  Also remove the downloaded models and your settings (about 1 to 2 GB)? Type y or n: " ALL

pkill -f "$APP_HOME/start.pyw" 2>/dev/null || true
if [ "$(uname -s)" = "Darwin" ]; then
  rm -rf "$HOME/Applications/SongToMIDI.app"
  DATA=("$HOME/Library/Caches/SongToMIDI" "$HOME/Library/Application Support/SongToMIDI")
else
  rm -f "${XDG_DATA_HOME:-$HOME/.local/share}/applications/songtomidi.desktop"
  DATA=("${XDG_CACHE_HOME:-$HOME/.cache}/SongToMIDI" "${XDG_CONFIG_HOME:-$HOME/.config}/SongToMIDI")
fi
cd / && rm -rf "$APP_HOME" && rmdir "$(dirname "$APP_HOME")" 2>/dev/null
case "$ALL" in
  [Yy]*) rm -rf "${DATA[@]}" "$HOME"/.cache/huggingface/hub/models--kobimusic--dettato* ;;
esac
echo
echo "  SongToMIDI is removed."
