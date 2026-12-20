#!/usr/bin/env bash
# SongToMIDI installer for macOS and Linux:  bash install.sh
# Creates .venv next to this file, installs the right PyTorch for this computer, then SongToMIDI.
set -euo pipefail
cd "$(dirname "$0")"

say() { printf '\033[1;36m%s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }

say "SongToMIDI installer"

PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  warn "Python 3.10 to 3.13 is needed. Install it (macOS: 'brew install python@3.12' or python.org; Linux: your package manager), then run this again."
  exit 1
fi
say "Python: $(command -v "$PY")"

[ -x .venv/bin/python ] || "$PY" -m venv .venv
VPY=.venv/bin/python
"$VPY" -m pip install --upgrade pip --quiet

if [ "$(uname)" = "Darwin" ]; then
  say "Installing PyTorch (uses the Apple chip's graphics when there is one)..."
  "$VPY" -m pip install torch
elif command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
  say "NVIDIA graphics card found: installing PyTorch with graphics-card support (large download)..."
  "$VPY" -m pip install torch
else
  warn "No NVIDIA graphics card found: installing the processor-only PyTorch (slower, but works)."
  "$VPY" -m pip install torch --index-url https://download.pytorch.org/whl/cpu
fi

say "Installing SongToMIDI and its parts..."
"$VPY" -m pip install -e .
"$VPY" -m pip install --quiet "pywebview>=5" || warn "The native window part did not install; SongToMIDI opens in Chrome or your browser instead."
"$VPY" -c "import torch; print('Graphics in use: ' + ('NVIDIA ' + torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'Apple chip' if torch.backends.mps.is_available() else 'none (processor only)'))"
chmod +x songtomidi.command 2>/dev/null || true
say "Done! Start it with:  ./songtomidi.command   (on a Mac you can double-click it in Finder)"
