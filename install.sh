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

say "Getting ready. This takes a few seconds..."
ok_python() {   # prints the path of a Python 3.11-3.13 that can make a .venv
  "$1" -c 'import sys, venv, ensurepip; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)' >/dev/null 2>&1 \
    && command -v "$1"
}
private_python() {
  local uv
  uv="$(find "$TOOLS" -maxdepth 3 -name uv -type f 2>/dev/null | head -n 1)"
  [ -n "$uv" ] || return 1
  UV_PYTHON_PREFERENCE=only-managed "$uv" python find 3.12 2>/dev/null
}
get_private_python() {
  local uvt url uv
  case "$OS-$ARCH" in
    Darwin-arm64) uvt="aarch64-apple-darwin" ;;
    Linux-x86_64) uvt="x86_64-unknown-linux-gnu" ;;
    Linux-aarch64|Linux-arm64) uvt="aarch64-unknown-linux-gnu" ;;
    *) return 1 ;;
  esac
  mkdir -p "$TOOLS" || return 1
  url="https://github.com/astral-sh/uv/releases/latest/download/uv-$uvt.tar.gz"
  if command -v curl >/dev/null 2>&1; then curl -fsSL --retry 3 "$url" -o "$TOOLS/uv.tar.gz"
  else wget -q "$url" -O "$TOOLS/uv.tar.gz"; fi || { rm -f "$TOOLS/uv.tar.gz"; return 1; }
  tar -xzf "$TOOLS/uv.tar.gz" -C "$TOOLS"; local ok=$?
  rm -f "$TOOLS/uv.tar.gz"
  [ $ok -eq 0 ] || return 1
  uv="$(find "$TOOLS" -maxdepth 3 -name uv -type f | head -n 1)"
  [ -n "$uv" ] || return 1
  UV_PYTHON_PREFERENCE=only-managed "$uv" python install 3.12 || return 1
  private_python
}
system_python() {
  local c p
  for c in python3.12 python3.11 python3.13 python3; do
    command -v "$c" >/dev/null 2>&1 || continue
    # On a Mac without the Command Line Tools, /usr/bin/python3 only opens a window that offers to install them
    if [ "$OS" = "Darwin" ] && [ "$(command -v "$c")" = "/usr/bin/python3" ] && ! xcode-select -p >/dev/null 2>&1; then
      continue
    fi
    if p="$(ok_python "$c")"; then echo "$p"; return 0; fi
  done
  return 1
}

# Which Python runs the installer, in this order:
#   1. the Python of an installed SongToMIDI (no download, and an update keeps what works);
#   2. the private Python of SongToMIDI in the program folder;
#   3. a new private Python (about 40 MB): it does not change when other programs install or remove Python;
#   4. a Python that is on this computer already, when the download is not possible.
PY=""
[ -x "$APP_HOME/.venv/bin/python" ] && PY="$(ok_python "$APP_HOME/.venv/bin/python" || true)"
[ -n "$PY" ] || PY="$(private_python || true)"
if [ -z "$PY" ]; then
  say "Downloading a private copy of Python for SongToMIDI (about 40 MB)..."
  PY="$(get_private_python || true)"
  [ -n "$PY" ] || say "The private Python could not be downloaded. Looking for Python on this computer..."
fi
[ -n "$PY" ] || PY="$(system_python || true)"
[ -n "$PY" ] || fail "SongToMIDI could not get Python." "Check the internet connection, then start the installer again."

# The rest: installer.py (it prints every step and every problem in plain words)
"$PY" -X utf8 "$HERE/installer.py" install "$@"
CODE=$?
if [ $CODE -ne 0 ] && [ -t 0 ]; then echo; read -r -p "  Press Enter to close this window. " _; fi
[ $CODE -eq 0 ] && [ "$OS" = "Darwin" ] && printf '\n  You can close this window.\n'
exit $CODE
