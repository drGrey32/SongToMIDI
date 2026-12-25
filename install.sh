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

# SONGTOMIDI_HOME (another program folder): a full path to a new or empty folder, or to a SongToMIDI program folder.
# The installer replaces and removes files in the program folder, so it must not be a folder with other files.
if [ -n "${SONGTOMIDI_HOME:-}" ]; then
  # shellcheck disable=SC2088   # the character "~", which the shell did not change
  case "$SONGTOMIDI_HOME" in "~"|"~/"*) SONGTOMIDI_HOME="$HOME${SONGTOMIDI_HOME#\~}" ;; esac
  export SONGTOMIDI_HOME
  HOME_HINT="Set SONGTOMIDI_HOME to a new, empty folder, or remove SONGTOMIDI_HOME to use the usual program folder."
  case "$SONGTOMIDI_HOME" in /*) ;; *) fail "SONGTOMIDI_HOME must be a full path. It is: $SONGTOMIDI_HOME" "$HOME_HINT" ;; esac
  REAL="$(cd "$SONGTOMIDI_HOME" 2>/dev/null && pwd -P || printf '%s' "$SONGTOMIDI_HOME")"
  if [ "$REAL" = "/" ] || [ "$REAL" = "$(cd "$HOME" 2>/dev/null && pwd -P)" ]; then
    fail "SONGTOMIDI_HOME cannot be $REAL. Use a folder for SongToMIDI only." "$HOME_HINT"
  fi
  if [ -e "$SONGTOMIDI_HOME" ] && [ ! -d "$SONGTOMIDI_HOME" ]; then
    fail "SONGTOMIDI_HOME is a file, not a folder: $SONGTOMIDI_HOME" "$HOME_HINT"
  fi
  if [ -d "$SONGTOMIDI_HOME" ] && [ ! -e "$SONGTOMIDI_HOME/install.json" ] && [ ! -e "$SONGTOMIDI_HOME/.songtomidi-home" ] \
     && [ -n "$(find "$SONGTOMIDI_HOME" -mindepth 1 -maxdepth 1 ! -name .tools 2>/dev/null | head -n 1)" ]; then
    fail "The folder $SONGTOMIDI_HOME is not empty, and it is not a SongToMIDI program folder." "$HOME_HINT"
  fi
fi

OS="$(uname -s)"; ARCH="$(uname -m)"
if [ "$OS" = "Darwin" ]; then
  # A Terminal that runs in Rosetta says that an Apple chip is an Intel processor
  [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ] && ARCH="arm64"
  MAJOR="$(sw_vers -productVersion | cut -d. -f1)"
  [ "${MAJOR:-0}" -ge 12 ] || fail "SongToMIDI needs macOS 12 (Monterey) or newer. This Mac has macOS $(sw_vers -productVersion)." \
                                   "Update macOS in System Settings (or System Preferences), Software Update."
  { [ "$ARCH" = "arm64" ] && [ "$MAJOR" -ge 14 ]; } || NEWEST=12      # the older parts for such a Mac have no files for Python 3.13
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
ok_python() {   # prints the path of a Python 3.11-3.13 (3.12 on an old Mac) that can make a .venv
  "$1" -c "import sys, venv, ensurepip; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,${NEWEST:-13}) else 1)" >/dev/null 2>&1 \
    && command -v "$1"
}
private_python() {
  local uv
  uv="$(find "$TOOLS" -maxdepth 3 -name uv -type f 2>/dev/null | head -n 1)"
  [ -n "$uv" ] || return 1
  UV_PYTHON_PREFERENCE=only-managed "$uv" python find 3.12 2>/dev/null
}
# uv gets the private Python. One exact uv version: the SHA-256 values are from the .sha256 files of this release
# (https://github.com/astral-sh/uv/releases/download/<version>/<file>.sha256). uv itself checks the SHA-256 of the
# Python that it downloads.
UV_VERSION="0.14.0"
file_sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1
  else return 1; fi
}
get_private_python() {   # runs in $( ): messages go to stderr, the path of the Python to stdout
  local uvt sum url uv tmp got
  umask 077              # the private Python: only this user can change it
  case "$OS-$ARCH" in
    Darwin-arm64) uvt="aarch64-apple-darwin"; sum="9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1" ;;
    Darwin-x86_64) uvt="x86_64-apple-darwin"; sum="07fdb9ee2c47f75a690aa112499a47795d16f4d4c6003e1fb039d129a7f75f45" ;;
    Linux-x86_64) uvt="x86_64-unknown-linux-gnu"; sum="5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9" ;;
    Linux-aarch64|Linux-arm64)
      uvt="aarch64-unknown-linux-gnu"; sum="8c02faed8eca1fba99194a9ee56c4795ff78d894bb28559cc2898257d7a88fef" ;;
    *) return 1 ;;
  esac
  mkdir -p "$TOOLS" || return 1
  tmp="$(mktemp -d 2>/dev/null || mktemp -d -t songtomidi)" || return 1
  url="https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$uvt.tar.gz"
  if command -v curl >/dev/null 2>&1; then curl -fsSL --proto '=https' --tlsv1.2 --retry 3 "$url" -o "$tmp/uv.tar.gz"
  else wget -q --https-only "$url" -O "$tmp/uv.tar.gz"; fi || { rm -rf "$tmp"; return 1; }
  got="$(file_sha256 "$tmp/uv.tar.gz")"
  if [ "$got" != "$sum" ]; then
    rm -rf "$tmp"
    printf '\033[1;31m  %s\033[0m\n' "The downloaded uv does not have the correct SHA-256. The installer does not use it." >&2
    return 1
  fi
  tar -xzf "$tmp/uv.tar.gz" -C "$TOOLS"; local ok=$?
  rm -rf "$tmp"
  [ $ok -eq 0 ] || return 1
  uv="$(find "$TOOLS" -maxdepth 3 -name uv -type f | head -n 1)"
  [ -n "$uv" ] || return 1
  UV_PYTHON_PREFERENCE=only-managed "$uv" python install 3.12 >&2 || return 1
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
