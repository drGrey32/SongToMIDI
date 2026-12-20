#!/usr/bin/env bash
# SongToMIDI installer for macOS and Linux.
# On a Mac: double-click "SongToMIDI.command" (it runs this file the first time).
# In a terminal:  bash install.sh
# Everything goes into this folder (.venv and .tools). To remove SongToMIDI, delete the folder.
set -uo pipefail
cd "$(dirname "$0")" || exit 1
HERE="$(pwd)"

say()  { printf '\033[1;36m%s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }
fail() {
  printf '\n\033[1;31m%s\033[0m\n' "$1"
  [ -n "${2:-}" ] && printf '\033[1;33m%s\033[0m\n' "$2"
  printf '\nNothing is broken: fix the problem above, then start the installer again.\n'
  exit 1
}

say "SongToMIDI installer"
OS="$(uname -s)"; ARCH="$(uname -m)"

# 1. Can this computer run it?
if [ "$OS" = "Darwin" ]; then
  [ "$ARCH" = "arm64" ] || fail "This Mac has an Intel processor. SongToMIDI needs a Mac with Apple silicon (M1 or newer)." \
                                "The program that separates the instruments (PyTorch) is no longer made for Intel Macs."
  MAJOR="$(sw_vers -productVersion | cut -d. -f1)"
  [ "${MAJOR:-0}" -ge 14 ] || fail "SongToMIDI needs macOS 14 (Sonoma) or newer. This Mac has macOS $(sw_vers -productVersion)." \
                                   "Update macOS in System Settings, General, Software Update."
elif [ "$OS" != "Linux" ]; then
  fail "This installer is for macOS and Linux. On Windows, double-click SongToMIDI.bat."
fi
FREE_GB=$(df -Pk "$HERE" | awk 'NR==2 {print int($4/1024/1024)}')
[ "${FREE_GB:-99}" -ge 8 ] || fail "SongToMIDI needs about 8 GB of free disk space. This disk has ${FREE_GB} GB free." \
                                   "Delete files you do not need, or move this folder to a disk with more space."

# 2. A C compiler: one part (diffq) is built on this computer
if [ "$OS" = "Darwin" ]; then
  if ! xcode-select -p >/dev/null 2>&1; then
    say "SongToMIDI needs Apple's Command Line Tools. A window opens now: click Install, then Agree."
    xcode-select --install >/dev/null 2>&1 || true
    say "Waiting for the Command Line Tools (this can take 10 minutes or more)..."
    until xcode-select -p >/dev/null 2>&1; do sleep 15; done
    say "The Command Line Tools are installed."
  fi
elif ! command -v cc >/dev/null 2>&1 && ! command -v gcc >/dev/null 2>&1; then
  if command -v apt-get >/dev/null 2>&1; then HINT="sudo apt-get install build-essential"
  elif command -v dnf >/dev/null 2>&1; then HINT="sudo dnf install gcc gcc-c++"
  elif command -v pacman >/dev/null 2>&1; then HINT="sudo pacman -S base-devel"
  else HINT="Install gcc with the package manager of your Linux."; fi
  fail "SongToMIDI needs a C compiler to build one of its parts. Install it with:" "  $HINT"
fi

# 3. Python 3.11 to 3.13: the one on this computer, or a private copy in .tools
PY=""
for c in python3.12 python3.11 python3.13 python3; do
  if command -v "$c" >/dev/null 2>&1 &&
     "$c" -c 'import sys, venv, ensurepip; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)' >/dev/null 2>&1; then
    PY="$(command -v "$c")"; break
  fi
done
if [ -z "$PY" ]; then
  say "Python 3.11 to 3.13 was not found. Downloading a private copy of Python for SongToMIDI (about 40 MB)..."
  case "$OS-$ARCH" in
    Darwin-arm64) UVT="aarch64-apple-darwin" ;;
    Linux-x86_64) UVT="x86_64-unknown-linux-gnu" ;;
    Linux-aarch64|Linux-arm64) UVT="aarch64-unknown-linux-gnu" ;;
    *) fail "This kind of computer ($OS $ARCH) is not supported." ;;
  esac
  mkdir -p .tools
  URL="https://github.com/astral-sh/uv/releases/latest/download/uv-$UVT.tar.gz"
  if command -v curl >/dev/null 2>&1; then curl -fsSL "$URL" -o .tools/uv.tar.gz
  else wget -q "$URL" -O .tools/uv.tar.gz; fi || fail "The download failed." "Check the internet connection."
  tar -xzf .tools/uv.tar.gz -C .tools && rm -f .tools/uv.tar.gz
  UV="$(find .tools -name uv -type f | head -n 1)"
  [ -n "$UV" ] || fail "The Python download could not be unpacked."
  export UV_PYTHON_INSTALL_DIR="$HERE/.tools/python"
  "$UV" python install 3.12 || fail "Python could not be installed." "Check the internet connection."
  PY="$("$UV" python find 3.12)" || fail "Python could not be found after it was installed."
fi
say "Python: $PY"

# 4. The program folder (.venv) and its parts
rm -f .venv/installed.ok
# A folder from an older installer can have the wrong Python: make it again.
if [ -x .venv/bin/python ] && ! .venv/bin/python -c 'import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)' >/dev/null 2>&1; then
  say "Removing the old program folder (.venv)..."
  rm -rf .venv
fi
[ -x .venv/bin/python ] || "$PY" -m venv .venv || fail "The program folder (.venv) could not be made."
VPY=.venv/bin/python
"$VPY" -m pip install --upgrade pip --quiet || fail "pip could not be updated." "Check the internet connection."

if [ "$OS" = "Darwin" ]; then
  say "Installing PyTorch, which uses the Apple chip's graphics (large download)..."
  "$VPY" -m pip install torch || fail "PyTorch could not be installed." "Check the internet connection, then start the installer again."
elif command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
  say "NVIDIA graphics card found: installing PyTorch with graphics-card support (large download, 2–3 GB)..."
  "$VPY" -m pip install torch || fail "PyTorch could not be installed." "Check the internet connection, then start the installer again."
else
  warn "No NVIDIA graphics card found: installing the processor-only PyTorch (slower, but it works)."
  "$VPY" -m pip install torch --index-url https://download.pytorch.org/whl/cpu ||
    fail "PyTorch could not be installed." "Check the internet connection, then start the installer again."
fi

say "Installing SongToMIDI and its parts..."
"$VPY" -m pip install . || fail "SongToMIDI could not be installed (see the messages above)." \
                                "If the messages say 'diffq' or 'compiler', install the C compiler (step 2) and try again."
"$VPY" -m pip install --quiet "pywebview>=5" || warn "The window part did not install. SongToMIDI opens in your web browser instead."

# 5. Check, and finish
"$VPY" -c "import torch, songtomidi; print('Graphics in use: ' + ('NVIDIA ' + torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'Apple chip' if torch.backends.mps.is_available() else 'none (processor only)'))" ||
  fail "SongToMIDI is installed, but it does not start." "Start the installer again. If that does not help, ask for help with the messages above."
chmod +x SongToMIDI.command install.sh 2>/dev/null || true
if [ "$OS" = "Darwin" ]; then
  xattr -dr com.apple.quarantine "$HERE" 2>/dev/null || true      # downloaded files: let them open with a double-click
  # A small app that starts SongToMIDI with no Terminal window, here and in your Applications folder
  rm -rf SongToMIDI.app
  ESC_HERE="${HERE//\\/\\\\}"; ESC_HERE="${ESC_HERE//\"/\\\"}"
  if osacompile -o SongToMIDI.app -e "do shell script \"cd \" & quoted form of \"$ESC_HERE\" & \" && nohup .venv/bin/python start.pyw >/dev/null 2>&1 &\"" 2>/dev/null; then
    mkdir -p "$HOME/Applications" && rm -rf "$HOME/Applications/SongToMIDI.app" && cp -R SongToMIDI.app "$HOME/Applications/"
    START="Open SongToMIDI from the Applications folder in your home folder, or double-click SongToMIDI.app in this folder."
  else
    START="Double-click SongToMIDI.command in this folder."
  fi
else
  APPS="$HOME/.local/share/applications"
  mkdir -p "$APPS"
  cat > "$APPS/songtomidi.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=SongToMIDI
Comment=Turn a song into a MIDI file
Exec="$HERE/.venv/bin/python" "$HERE/start.pyw"
Icon=$HERE/src/songtomidi/gui/static/icon.svg
Terminal=false
Categories=AudioVideo;Audio;
DESKTOP
  START="Open SongToMIDI from your applications menu, or run ./SongToMIDI.command in this folder."
fi
touch .venv/installed.ok
say ""
say "SongToMIDI is installed. $START"
