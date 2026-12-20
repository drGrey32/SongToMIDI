#!/usr/bin/env bash
# SongToMIDI installer for macOS and Linux: install, update or repair.
# On a Mac: double-click "SongToMIDI.command" (it runs this file). In a terminal: bash install.sh
# This file only finds Python 3.11-3.13 (or gets a private copy); installer.py does the rest.
# The program goes to ~/Library/Application Support/SongToMIDI/App (Mac) or ~/.local/share/SongToMIDI/app (Linux).
set -uo pipefail
cd "$(dirname "$0")" || exit 1
HERE="$(pwd)"

say()  { printf '\033[1;36m  %s\033[0m\n' "$*"; }
fail() {
  printf '\n\033[1;31m  %s\033[0m\n' "$1"
  [ -n "${2:-}" ] && printf '\033[1;33m  %s\033[0m\n' "$2"
  printf '\n  Nothing is broken. Fix the problem above, then start the installer again.\n'
  exit 1
}

OS="$(uname -s)"; ARCH="$(uname -m)"
if [ "$OS" = "Darwin" ]; then
  [ "$ARCH" = "arm64" ] || fail "This Mac has an Intel processor. SongToMIDI needs a Mac with Apple silicon (M1 or newer)." \
                                "The program that separates the instruments (PyTorch) is no longer made for Intel Macs."
  MAJOR="$(sw_vers -productVersion | cut -d. -f1)"
  [ "${MAJOR:-0}" -ge 14 ] || fail "SongToMIDI needs macOS 14 (Sonoma) or newer. This Mac has macOS $(sw_vers -productVersion)." \
                                   "Update macOS in System Settings, General, Software Update."
  APP_HOME="${SONGTOMIDI_HOME:-$HOME/Library/Application Support/SongToMIDI/App}"
  xattr -dr com.apple.quarantine "$HERE" 2>/dev/null || true     # downloaded files: let them open with a double-click
elif [ "$OS" = "Linux" ]; then
  APP_HOME="${SONGTOMIDI_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/SongToMIDI/app}"
else
  fail "This installer is for macOS and Linux. On Windows, double-click SongToMIDI.bat."
fi
[ -f "$HERE/installer.py" ] && [ -f "$HERE/pyproject.toml" ] || fail "Some files of SongToMIDI are missing." \
  "Extract the whole ZIP file, then start the installer there."
TOOLS="$APP_HOME/.tools"
export UV_PYTHON_INSTALL_DIR="$TOOLS/python"

ok_python() {   # prints the path of a Python 3.11-3.13 that can make a .venv
  "$1" -c 'import sys, venv, ensurepip; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)' >/dev/null 2>&1 \
    && command -v "$1"
}
private_python() {
  local uv
  uv="$(find "$TOOLS" -name uv -type f 2>/dev/null | head -n 1)"
  [ -n "$uv" ] || return 1
  UV_PYTHON_PREFERENCE=only-managed "$uv" python find 3.12 2>/dev/null
}

# Python 3.11 to 3.13: the private copy in the program folder, or the one on this computer
PY="$(private_python || true)"
if [ -z "$PY" ]; then
  for c in python3.12 python3.11 python3.13 python3; do
    if command -v "$c" >/dev/null 2>&1 && PY="$(ok_python "$c")"; then break; fi
    PY=""
  done
fi
if [ -z "$PY" ]; then
  say "Python 3.11 to 3.13 was not found. Downloading a private copy of Python for SongToMIDI (about 40 MB)..."
  case "$OS-$ARCH" in
    Darwin-arm64) UVT="aarch64-apple-darwin" ;;
    Linux-x86_64) UVT="x86_64-unknown-linux-gnu" ;;
    Linux-aarch64|Linux-arm64) UVT="aarch64-unknown-linux-gnu" ;;
    *) fail "This kind of computer ($OS $ARCH) is not supported." ;;
  esac
  mkdir -p "$TOOLS"
  URL="https://github.com/astral-sh/uv/releases/latest/download/uv-$UVT.tar.gz"
  if command -v curl >/dev/null 2>&1; then curl -fsSL "$URL" -o "$TOOLS/uv.tar.gz"
  else wget -q "$URL" -O "$TOOLS/uv.tar.gz"; fi || fail "The download failed." "Check the internet connection."
  tar -xzf "$TOOLS/uv.tar.gz" -C "$TOOLS" && rm -f "$TOOLS/uv.tar.gz" || fail "The Python download could not be unpacked."
  UV="$(find "$TOOLS" -name uv -type f | head -n 1)"
  [ -n "$UV" ] || fail "The Python download could not be unpacked."
  UV_PYTHON_PREFERENCE=only-managed "$UV" python install 3.12 || fail "Python could not be installed." "Check the internet connection."
  PY="$(private_python)" || fail "Python could not be found after it was installed."
fi

# The rest: installer.py (it prints every step and every problem in plain words)
"$PY" -X utf8 "$HERE/installer.py" install "$@"
CODE=$?
if [ $CODE -ne 0 ] && [ -t 0 ]; then echo; read -r -p "  Press Enter to close this window. " _; fi
exit $CODE
