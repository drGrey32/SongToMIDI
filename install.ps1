# SongToMIDI installer for Windows: install, update or repair.
# Double-click SongToMIDI.bat: it runs this file. Or right-click this file, "Run with PowerShell".
# This file only finds Python 3.11-3.13 (or gets a private copy); installer.py does the rest.
# The program goes to %LOCALAPPDATA%\Programs\SongToMIDI. Remove it in Settings, Apps, Installed apps.
param([switch]$FromLauncher, [switch]$Update, [int]$WaitPid = 0, [switch]$Repair, [switch]$NoLaunch)

# "Continue": in Windows PowerShell 5.1, "Stop" turns any text that a program writes to stderr into a fatal error.
# Each step below checks $LASTEXITCODE, and each download uses -ErrorAction Stop inside try.
$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"          # downloads are much faster without the progress bar
Set-Location -Path $PSScriptRoot
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}
try { $Host.UI.RawUI.WindowTitle = "SongToMIDI installer" } catch {}

function Say($text, $color = "Cyan") { Write-Host "  $text" -ForegroundColor $color }
function Finish($code) {
    # The launcher pauses by itself after a problem. An update closes its window by itself when all is well.
    if (-not $FromLauncher -and ($code -ne 0 -or -not $Update)) { Write-Host ""; Read-Host "Press Enter to close this window" | Out-Null }
    exit $code
}
function Fail($text, $hint = "") {
    Write-Host ""
    Say $text "Red"
    if ($hint) { Say $hint "Yellow" }
    Write-Host ""
    Say "Nothing is broken. Fix the problem above, then start SongToMIDI.bat again." "White"
    Finish 1
}

Write-Host ""
if (-not [Environment]::Is64BitOperatingSystem) { Fail "SongToMIDI needs 64-bit Windows 10 or 11." }
if (-not (Test-Path (Join-Path $PSScriptRoot "installer.py")) -or -not (Test-Path (Join-Path $PSScriptRoot "pyproject.toml"))) {
    Fail "Some files of SongToMIDI are missing." "Right-click the ZIP file, click 'Extract All...', and use the extracted folder."
}
# Files from a downloaded ZIP carry a "from the internet" mark that can block them.
try { Get-ChildItem -Path $PSScriptRoot -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue } catch {}

$appHome = if ($env:SONGTOMIDI_HOME) { $env:SONGTOMIDI_HOME } else { Join-Path $env:LOCALAPPDATA "Programs\SongToMIDI" }
$tools = Join-Path $appHome ".tools"

# Python 3.11 to 3.13 (64-bit): the private copy in the program folder, or the one on this computer
$okVersion = "import sys, struct, venv; print(sys.executable if (3,11) <= sys.version_info[:2] <= (3,13) and struct.calcsize('P') == 8 else '')"
function Test-Python($exe, [string[]]$pre) {
    try {
        $out = & $exe @pre -c $okVersion 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { $line = ("$($out | Select-Object -Last 1)").Trim(); if ($line) { return $line } }
    } catch {}
    return $null
}
function Find-PrivatePython {
    $uv = Get-ChildItem -Path $tools -Recurse -Filter "uv.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $uv) { return $null }
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $tools "python"
    $env:UV_PYTHON_PREFERENCE = "only-managed"
    $found = & $uv.FullName python find "cpython-3.12-windows-x86_64-none" 2>$null
    if ($LASTEXITCODE -eq 0 -and $found) { return Test-Python ("$($found | Select-Object -Last 1)").Trim() @() }
    return $null
}

$python = Find-PrivatePython
if (-not $python -and (Get-Command py -ErrorAction SilentlyContinue)) {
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
    Say "Python 3.11 to 3.13 was not found. Downloading a private copy of Python for SongToMIDI (about 40 MB)..."
    New-Item -ItemType Directory -Force -Path $tools | Out-Null
    $uv = Get-ChildItem -Path $tools -Recurse -Filter "uv.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $uv) {
        $zip = Join-Path $tools "uv.zip"
        try {
            Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" -OutFile $zip -ErrorAction Stop
            Expand-Archive -Path $zip -DestinationPath (Join-Path $tools "uv") -Force -ErrorAction Stop
        } catch { Fail "The download of Python failed." "Check the internet connection. ($($_.Exception.Message))" }
        finally { Remove-Item $zip -Force -ErrorAction SilentlyContinue }
        $uv = Get-ChildItem -Path $tools -Recurse -Filter "uv.exe" | Select-Object -First 1
        if (-not $uv) { Fail "The download of Python was not complete." "Check the internet connection." }
    }
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $tools "python"
    $env:UV_PYTHON_PREFERENCE = "only-managed"
    & $uv.FullName python install "cpython-3.12-windows-x86_64-none"
    if ($LASTEXITCODE -ne 0) { Fail "Python could not be installed." "Check the internet connection." }
    $python = Find-PrivatePython
    if (-not $python) { Fail "Python could not be found after it was installed." }
}

# The rest: installer.py (it prints every step and every problem in plain words)
$installerArgs = @("-X", "utf8", (Join-Path $PSScriptRoot "installer.py"), "install")
if ($Update) { $installerArgs += "--update" }
if ($WaitPid -gt 0) { $installerArgs += @("--wait-pid", "$WaitPid") }
if ($Repair) { $installerArgs += "--repair" }
if ($NoLaunch) { $installerArgs += "--no-launch" }
& $python @installerArgs
Finish $LASTEXITCODE
