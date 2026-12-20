# SongToMIDI installer for Windows.
# Right-click > "Run with PowerShell", or in a terminal:  powershell -ExecutionPolicy Bypass -File install.ps1
# Creates .venv next to this file, installs the PyTorch build that matches this computer's graphics card, then SongToMIDI.

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Say($text, $color = "Cyan") { Write-Host $text -ForegroundColor $color }

Say "`n  SongToMIDI installer`n" "White"

# 1. Python 3.10 - 3.13
$python = $null
foreach ($v in "3.13", "3.12", "3.11", "3.10") {
    try { $out = & py "-$v" -c "import sys; print(sys.executable)" 2>$null; if ($LASTEXITCODE -eq 0 -and $out) { $python = $out.Trim(); break } } catch {}
}
if (-not $python) {
    foreach ($cmd in "python", "python3") {
        try {
            $ok = & $cmd -c "import sys; print(sys.executable if (3,10) <= sys.version_info[:2] <= (3,13) else '')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $ok) { $python = $ok.Trim(); break }
        } catch {}
    }
}
if (-not $python) {
    Say "Python 3.10 to 3.13 is needed and wasn't found." "Yellow"
    Say "Install it with:   winget install Python.Python.3.12" "Yellow"
    Say "or from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this installer again." "Yellow"
    exit 1
}
Say "  Python: $python"

# 2. virtual environment
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Say "  Creating the program folder (.venv)..."
    & $python -m venv .venv
}
$venvPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
& $venvPy -m pip install --upgrade pip --quiet

# 3. PyTorch: the graphics-card build when there is an NVIDIA card whose driver supports it
$tags = @()
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smi) {
    $header = (& nvidia-smi 2>$null) -join "`n"
    $m = [regex]::Match($header, "CUDA Version:\s*([0-9]+)\.([0-9]+)")
    if ($m.Success) {
        $cuda = [int]$m.Groups[1].Value * 10 + [int]$m.Groups[2].Value
        $gpu = ((& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null) | Select-Object -First 1)
        Say "  Graphics card: $gpu (driver supports CUDA $($m.Groups[1].Value).$($m.Groups[2].Value))"
        if ($cuda -ge 130) { $tags += "cu130" }
        if ($cuda -ge 128) { $tags += "cu128" }
        if ($cuda -ge 126) { $tags += "cu126" }
        if ($tags.Count -eq 0) { Say "  The graphics driver is too old for PyTorch; update it from nvidia.com for a big speed-up." "Yellow" }
    }
} else {
    Say "  No NVIDIA graphics card found: installing the processor-only version (slower, but works)." "Yellow"
}
$tags += "cpu"

$installed = $false
foreach ($tag in $tags) {
    Say "  Installing PyTorch ($tag). This is a large download (up to 2-3 GB) and can take a while..."
    & $venvPy -m pip install torch --index-url "https://download.pytorch.org/whl/$tag"
    if ($LASTEXITCODE -eq 0) { $installed = $true; break }
    Say "  That didn't work; trying the next option." "Yellow"
}
if (-not $installed) { Say "Couldn't install PyTorch. Check the internet connection and run the installer again." "Red"; exit 1 }

# 4. SongToMIDI itself
Say "  Installing SongToMIDI and its parts..."
& $venvPy -m pip install -e .
if ($LASTEXITCODE -ne 0) { Say "Installing SongToMIDI failed (see the messages above)." "Red"; exit 1 }
& $venvPy -m pip install --quiet "pywebview>=5"
if ($LASTEXITCODE -ne 0) { Say "  The native window part did not install; SongToMIDI opens in Edge instead." "Yellow" }

# 5. check
& $venvPy -c "import torch; print('  Graphics card in use: ' + (torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'none (processor only)'))"
Say "`n  Done! Start SongToMIDI by double-clicking SongToMIDI.bat in this folder.`n" "Green"
