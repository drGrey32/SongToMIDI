# SongToMIDI installer for Windows.
# Double-click SongToMIDI.bat: the first time, it runs this file. Or right-click this file, "Run with PowerShell".
# Everything goes into this folder (.venv and .tools), plus a SongToMIDI icon on the desktop and in the Start menu.
# To remove SongToMIDI, delete the two icons and this folder.
param([switch]$FromLauncher)

# "Continue": in Windows PowerShell 5.1, "Stop" turns any text that a program writes to stderr into a fatal error.
# Each step below checks $LASTEXITCODE, and each download uses -ErrorAction Stop inside try.
$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"          # downloads are much faster without the progress bar
Set-Location -Path $PSScriptRoot
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}

function Say($text, $color = "Cyan") { Write-Host $text -ForegroundColor $color }
function Finish($code) {
    if (-not $FromLauncher) { Write-Host ""; Read-Host "Press Enter to close this window" | Out-Null }
    exit $code
}
function Fail($text, $hint = "") {
    Say "`n  $text" "Red"
    if ($hint) { Say "  $hint" "Yellow" }
    Say "`n  Nothing is broken. Fix the problem above, then start SongToMIDI.bat again." "White"
    Finish 1
}

Say "`n  SongToMIDI installer`n" "White"
Say "  This takes 10 to 30 minutes and downloads up to 3 GB. You can use the computer in the meantime.`n" "White"

# 1. Can this computer run it?
if (-not [Environment]::Is64BitOperatingSystem) { Fail "SongToMIDI needs 64-bit Windows 10 or 11." }
if (-not (Test-Path (Join-Path $PSScriptRoot "pyproject.toml"))) {
    Fail "Some files of SongToMIDI are missing." "Right-click the ZIP file, click 'Extract All...', and use the extracted folder."
}
$drive = (Get-Item $PSScriptRoot).PSDrive
if ($drive -and $drive.Free -and $drive.Free -lt 8GB) {
    Fail ("SongToMIDI needs about 8 GB of free disk space. Drive " + $drive.Name + ": has " + [math]::Floor($drive.Free / 1GB) + " GB free.") `
         "Delete files that you do not need, or move this folder to a drive with more space."
}
# Files from a downloaded ZIP carry a "from the internet" mark that can block them.
try { Get-ChildItem -Path $PSScriptRoot -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue } catch {}

# 2. Python 3.11 to 3.13 (64-bit): the one on this computer, or a private copy in .tools
$okVersion = "import sys, struct, venv; print(sys.executable if (3,11) <= sys.version_info[:2] <= (3,13) and struct.calcsize('P') == 8 else '')"
function Test-Python($exe, [string[]]$pre) {
    try {
        $out = & $exe @pre -c $okVersion 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { $line = ($out | Select-Object -Last 1).Trim(); if ($line) { return $line } }
    } catch {}
    return $null
}
$python = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    foreach ($v in "3.12", "3.11", "3.13") { if (-not $python) { $python = Test-Python "py" @("-$v") } }
}
if (-not $python) {
    foreach ($cmd in "python", "python3") {
        $found = Get-Command $cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        # "python" can be the Microsoft Store placeholder, which opens the Store: skip it
        if (-not $python -and $found -and $found.Source -notlike "*WindowsApps*") { $python = Test-Python $found.Source @() }
    }
}
if (-not $python) {
    Say "  Python 3.11 to 3.13 was not found. Downloading a private copy of Python for SongToMIDI (about 40 MB)..."
    $tools = Join-Path $PSScriptRoot ".tools"
    New-Item -ItemType Directory -Force -Path $tools | Out-Null
    $uv = Get-ChildItem -Path $tools -Recurse -Filter "uv.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $uv) {
        $zip = Join-Path $tools "uv.zip"
        try {
            Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" -OutFile $zip -ErrorAction Stop
            Expand-Archive -Path $zip -DestinationPath (Join-Path $tools "uv") -Force -ErrorAction Stop
            Remove-Item $zip -Force -ErrorAction SilentlyContinue
        } catch { Fail "The download of Python failed." "Check the internet connection. ($($_.Exception.Message))" }
        $uv = Get-ChildItem -Path $tools -Recurse -Filter "uv.exe" | Select-Object -First 1
        if (-not $uv) { Fail "The download of Python was not complete." "Check the internet connection." }
    }
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $tools "python"
    $env:UV_PYTHON_PREFERENCE = "only-managed"
    $spec = "cpython-3.12-windows-x86_64-none"
    & $uv.FullName python install $spec
    if ($LASTEXITCODE -ne 0) { Fail "Python could not be installed." "Check the internet connection." }
    $found = & $uv.FullName python find $spec 2>$null
    if ($LASTEXITCODE -eq 0 -and $found) { $python = Test-Python ($found | Select-Object -Last 1).Trim() @() }
    if (-not $python) { Fail "Python could not be found after it was installed." }
}
Say "  Python: $python"

# 3. The program folder (.venv). A folder from an older installer can have the wrong Python: make it again.
$marker = Join-Path $PSScriptRoot ".venv\installed.ok"
Remove-Item $marker -ErrorAction SilentlyContinue
$venvPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if ((Test-Path $venvPy) -and -not (Test-Python $venvPy @())) {
    Say "  Removing the old program folder (.venv)..."
    Remove-Item -Recurse -Force (Join-Path $PSScriptRoot ".venv") -ErrorAction SilentlyContinue
}
if (-not (Test-Path $venvPy)) {
    Say "  Making the program folder (.venv)..."
    & $python -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPy)) { Fail "The program folder (.venv) could not be made." }
}
& $venvPy -m pip install --upgrade pip --quiet --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { Fail "pip could not be updated." "Check the internet connection." }

# 4. PyTorch: the graphics-card version when there is an NVIDIA card that it supports
$tags = @()
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $header = (& nvidia-smi 2>$null) -join "`n"
    $m = [regex]::Match($header, "CUDA Version:\s*([0-9]+)\.([0-9]+)")
    $gpu = ((& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null) | Select-Object -First 1)
    $capText = ((& nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>$null) | Select-Object -First 1)
    $cap = 0.0
    if ($capText) { [void][double]::TryParse("$capText".Trim(), [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$cap) }
    if ($m.Success) {
        $cuda = [int]$m.Groups[1].Value * 10 + [int]$m.Groups[2].Value
        Say "  Graphics card: $gpu (driver for CUDA $($m.Groups[1].Value).$($m.Groups[2].Value))"
        if ($cap -gt 0 -and $cap -lt 7.5) {
            # GTX 900 and 1000 series: the newest PyTorch builds no longer have code for these cards
            if ($cuda -ge 126) { $tags += "cu126" }
        } else {
            if ($cuda -ge 130) { $tags += "cu130" }
            if ($cuda -ge 128) { $tags += "cu128" }
            if ($cuda -ge 126) { $tags += "cu126" }
        }
        if ($tags.Count -eq 0) { Say "  The graphics driver is too old for PyTorch. Update it from nvidia.com for a large speed-up." "Yellow" }
    }
} else {
    Say "  No NVIDIA graphics card found. SongToMIDI uses the processor: slower, but it works." "Yellow"
}
$tags += "cpu"
$installed = $false
foreach ($tag in $tags) {
    Say "  Installing PyTorch ($tag). This is a large download (up to 3 GB)..."
    & $venvPy -m pip install torch --disable-pip-version-check --index-url "https://download.pytorch.org/whl/$tag"
    if ($LASTEXITCODE -eq 0) { $installed = $true; break }
    Say "  That did not work. Trying the next choice." "Yellow"
}
if (-not $installed) { Fail "PyTorch could not be installed." "Check the internet connection, then start the installer again." }

# 5. SongToMIDI itself
Say "  Installing SongToMIDI and its parts..."
& $venvPy -m pip install . --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { Fail "SongToMIDI could not be installed (see the messages above)." "Check the internet connection, then start the installer again." }
& $venvPy -m pip install --quiet --disable-pip-version-check "pywebview>=5"
if ($LASTEXITCODE -ne 0) { Say "  The window part did not install. SongToMIDI opens in Microsoft Edge instead." "Yellow" }

# 6. Check that it starts
$check = "import torch, songtomidi; print('Graphics card in use: ' + (torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'none (processor only)'))"
$out = (& $venvPy -c $check 2>&1 | ForEach-Object { "$_" }) -join "`n"
if ($LASTEXITCODE -ne 0 -and $out -match "DLL|vcruntime|msvcp") {
    Say "  PyTorch needs the Microsoft Visual C++ runtime. Installing it (Windows asks for permission)..." "Yellow"
    $vc = Join-Path $env:TEMP "vc_redist.x64.exe"
    try {
        Invoke-WebRequest -UseBasicParsing -Uri "https://aka.ms/vs/17/release/vc_redist.x64.exe" -OutFile $vc -ErrorAction Stop
        Start-Process -FilePath $vc -ArgumentList "/install", "/passive", "/norestart" -Wait -ErrorAction Stop
    } catch { Say "  The Visual C++ runtime could not be installed: $($_.Exception.Message)" "Yellow" }
    $out = (& $venvPy -c $check 2>&1 | ForEach-Object { "$_" }) -join "`n"
}
if ($LASTEXITCODE -ne 0) {
    $last = ($out -split "`n" | Select-Object -Last 3) -join " "
    Fail "SongToMIDI is installed, but it does not start." "Start the installer again. If that does not help, ask for help and give this message: $last"
}
Say "  $out"

# 7. Icons on the desktop and in the Start menu
$pythonw = Join-Path $PSScriptRoot ".venv\Scripts\pythonw.exe"
$icon = Join-Path $PSScriptRoot "src\songtomidi\gui\static\icon.ico"
try {
    $shell = New-Object -ComObject WScript.Shell
    foreach ($dir in @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs"))) {
        if (-not $dir -or -not (Test-Path $dir)) { continue }
        $link = $shell.CreateShortcut((Join-Path $dir "SongToMIDI.lnk"))
        $link.TargetPath = $pythonw
        $link.Arguments = '"' + (Join-Path $PSScriptRoot "start.pyw") + '"'
        $link.WorkingDirectory = $PSScriptRoot
        if (Test-Path $icon) { $link.IconLocation = "$icon,0" }
        $link.Description = "Make a MIDI file from a song"
        $link.Save()
    }
} catch { Say "  The desktop icon could not be made. Start SongToMIDI with SongToMIDI.bat in this folder." "Yellow" }

New-Item -ItemType File -Force -Path $marker | Out-Null
Say "`n  SongToMIDI is installed. Start it with the SongToMIDI icon on your desktop.`n" "Green"
Finish 0
