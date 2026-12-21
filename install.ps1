# SongToMIDI installer for Windows: install, update or repair.
# Double-click SongToMIDI.bat: it runs this file.
# This file only finds a Python 3.11-3.13 (or gets a private copy); installer.py does the rest.
# The program goes to %LOCALAPPDATA%\Programs\SongToMIDI. Remove it in Settings, Apps, Installed apps.
param([switch]$FromLauncher, [switch]$Update, [int]$WaitPid = 0, [switch]$Repair, [switch]$NoLaunch)

# "Continue": in Windows PowerShell 5.1, "Stop" turns any text that a program writes to stderr into a fatal error.
# Each step below checks $LASTEXITCODE, and each download uses -ErrorAction Stop inside try.
$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"          # downloads are much faster without the progress bar
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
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

if ($env:SONGTOMIDI_MARK) { try { New-Item -ItemType File -Force -Path $env:SONGTOMIDI_MARK | Out-Null } catch {} }
Say "Getting ready. This takes a few seconds..."
Set-Location -LiteralPath $PSScriptRoot
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}
# A company proxy that asks for the Windows sign-in: use it for the downloads below.
try { [Net.WebRequest]::DefaultWebProxy.Credentials = [Net.CredentialCache]::DefaultNetworkCredentials } catch {}

if (-not [Environment]::Is64BitOperatingSystem) { Fail "SongToMIDI needs 64-bit Windows 10 or 11." }
$arm = ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") -or ($env:PROCESSOR_ARCHITEW6432 -eq "ARM64")
if ($arm -and [Environment]::OSVersion.Version.Build -lt 22000) {
    Fail "This computer has an ARM processor and Windows 10. SongToMIDI needs Windows 11 on this kind of computer." "Update to Windows 11 in Settings, Windows Update."
}
if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot "installer.py")) -or -not (Test-Path -LiteralPath (Join-Path $PSScriptRoot "pyproject.toml"))) {
    Fail "Some files of SongToMIDI are missing." "Right-click the ZIP file, click 'Extract All...', and use the extracted folder."
}
# Files from a downloaded ZIP carry a "from the internet" mark that can block them. The program files only: not a
# Python folder that an older installer made here.
try {
    Get-ChildItem -LiteralPath $PSScriptRoot -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue
    $srcDir = Join-Path $PSScriptRoot "src"
    if (Test-Path -LiteralPath $srcDir) { Get-ChildItem -LiteralPath $srcDir -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue }
} catch {}

# SONGTOMIDI_HOME (another program folder): a full path to a new or empty folder, or to a SongToMIDI program folder.
# The installer replaces and removes files in the program folder, so it must not be a folder with other files.
if ($env:SONGTOMIDI_HOME) {
    $homeHint = "Set SONGTOMIDI_HOME to a new, empty folder, or remove SONGTOMIDI_HOME to use the usual program folder."
    if ($env:SONGTOMIDI_HOME -notmatch '^([A-Za-z]:\\|\\\\[^\\]+\\[^\\]+)') {
        Fail "SONGTOMIDI_HOME must be a full path, for example C:\SongToMIDI. It is: $env:SONGTOMIDI_HOME" $homeHint
    }
    $full = [IO.Path]::GetFullPath($env:SONGTOMIDI_HOME).TrimEnd('\')
    if ($full -match '^[A-Za-z]:$' -or $full -ieq "$env:USERPROFILE".TrimEnd('\')) {
        Fail "SONGTOMIDI_HOME cannot be $full. Use a folder for SongToMIDI only." $homeHint
    }
    if (Test-Path -LiteralPath $full -PathType Leaf) { Fail "SONGTOMIDI_HOME is a file, not a folder: $full" $homeHint }
    if (Test-Path -LiteralPath $full -PathType Container) {
        $names = @(Get-ChildItem -LiteralPath $full -Force -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
        $other = @($names | Where-Object { $_ -ne ".tools" })
        if ($other.Count -gt 0 -and $names -notcontains "install.json" -and $names -notcontains ".songtomidi-home") {
            Fail "The folder $full is not empty, and it is not a SongToMIDI program folder." $homeHint
        }
    }
}
$appHome = if ($env:SONGTOMIDI_HOME) { $env:SONGTOMIDI_HOME } else { Join-Path $env:LOCALAPPDATA "Programs\SongToMIDI" }
$tools = Join-Path $appHome ".tools"
$uvExe = Join-Path $tools "uv\uv.exe"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $tools "python"
$env:UV_PYTHON_PREFERENCE = "only-managed"
$pyTarget = "cpython-3.12-windows-x86_64-none"

# A Python 3.11 to 3.13 for 64-bit Intel or AMD processors (Windows on ARM runs these too). A Microsoft Store
# Python is not used: Windows keeps the files that it writes to AppData in a hidden private folder.
$okVersion = "import sys, struct, sysconfig, venv; print(sys.executable if (3,11) <= sys.version_info[:2] <= (3,13) and struct.calcsize('P') == 8 and sysconfig.get_platform() == 'win-amd64' and 'WindowsApps' not in sys.executable else '')"
function Test-Python($exe, [string[]]$pre) {
    try {
        $out = & $exe @pre -c $okVersion 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { $line = ("$($out | Select-Object -Last 1)").Trim(); if ($line) { return $line } }
    } catch {}
    return $null
}
function Find-PrivatePython {
    if (-not (Test-Path -LiteralPath $uvExe)) { return $null }
    $found = & $uvExe python find $pyTarget 2>$null
    if ($LASTEXITCODE -eq 0 -and $found) { return Test-Python ("$($found | Select-Object -Last 1)").Trim() @() }
    return $null
}
# uv gets the private Python. One exact uv version: the SHA-256 value is from the .sha256 file of this release
# (https://github.com/astral-sh/uv/releases/download/<version>/<file>.sha256). uv itself checks the SHA-256 of the
# Python that it downloads.
$uvVersion = "0.14.0"
$uvSha256 = "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f"     # uv-x86_64-pc-windows-msvc.zip
function Get-PrivatePython {
    New-Item -ItemType Directory -Force -Path $tools | Out-Null
    if (-not (Test-Path -LiteralPath $uvExe)) {
        # A new folder in the user's own TEMP folder for the download
        $tmp = Join-Path ([IO.Path]::GetTempPath()) ("SongToMIDI-uv-" + [Guid]::NewGuid().ToString("N"))
        $zip = Join-Path $tmp "uv.zip"
        try {
            New-Item -ItemType Directory -Path $tmp -ErrorAction Stop | Out-Null
            Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/astral-sh/uv/releases/download/$uvVersion/uv-x86_64-pc-windows-msvc.zip" -OutFile $zip -ErrorAction Stop
            $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash
            if ($hash -ne $uvSha256) {
                Say "The downloaded uv does not have the correct SHA-256. The installer does not use it." "Red"
                return $null
            }
            Expand-Archive -LiteralPath $zip -DestinationPath (Join-Path $tools "uv") -Force -ErrorAction Stop
        } catch {
            Say "The private Python could not be downloaded ($($_.Exception.Message))." "Yellow"
            return $null
        } finally { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }
        if (-not (Test-Path -LiteralPath $uvExe)) { return $null }
    }
    & $uvExe python install $pyTarget
    if ($LASTEXITCODE -ne 0) { return $null }
    return Find-PrivatePython
}
function Find-SystemPython {
    $p = $null
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in "3.12", "3.11", "3.13") { if (-not $p) { $p = Test-Python "py" @("-$v") } }
    }
    foreach ($cmd in "python", "python3") {
        $found = Get-Command $cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        # "python" can be the Microsoft Store placeholder, which opens the Store: skip it
        if (-not $p -and $found -and $found.Source -notlike "*WindowsApps*") { $p = Test-Python $found.Source @() }
    }
    return $p
}

# Which Python runs the installer, in this order:
#   1. the Python of an installed SongToMIDI (no download, and an update keeps what works);
#   2. the private Python of SongToMIDI in the program folder;
#   3. a new private Python (about 40 MB): it does not change when other programs install or remove Python;
#   4. a Python that is on this computer already, when the download is not possible.
$python = Test-Python (Join-Path $appHome ".venv\Scripts\python.exe") @()
if (-not $python) { $python = Find-PrivatePython }
if (-not $python) {
    Say "Downloading a private copy of Python for SongToMIDI (about 40 MB)..."
    $python = Get-PrivatePython
}
if (-not $python) { $python = Find-SystemPython }
if (-not $python) {
    Fail "SongToMIDI could not get Python." "Check the internet connection, then start SongToMIDI.bat again."
}

# The rest: installer.py (it prints every step and every problem in plain words)
$installerArgs = @("-X", "utf8", (Join-Path $PSScriptRoot "installer.py"), "install")
if ($Update) { $installerArgs += "--update" }
if ($WaitPid -gt 0) { $installerArgs += @("--wait-pid", "$WaitPid") }
if ($Repair) { $installerArgs += "--repair" }
if ($NoLaunch) { $installerArgs += "--no-launch" }
& $python @installerArgs
Finish $LASTEXITCODE
