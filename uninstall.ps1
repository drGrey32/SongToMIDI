# Removes SongToMIDI from this computer. Windows runs this file from Settings, Apps, Installed apps, SongToMIDI,
# Uninstall. Your MIDI files stay where they are.
$ErrorActionPreference = "Continue"
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
try { $Host.UI.RawUI.WindowTitle = "Remove SongToMIDI" } catch {}
function Say($text, $color = "Cyan") { Write-Host "  $text" -ForegroundColor $color }

$appHome = $PSScriptRoot
$data = Join-Path $env:LOCALAPPDATA "SongToMIDI"
Write-Host ""
Say "Remove SongToMIDI" "White"
Say "Program folder: $appHome" "Gray"
Write-Host ""
$answer = Read-Host "  Remove SongToMIDI from this computer? Your MIDI files stay. Type Y, then press Enter"
if ($answer -notmatch '^\s*[YyJj]') { Say "Nothing was removed."; Start-Sleep -Seconds 2; exit 0 }
$all = Read-Host "  The program and its parts (about 3 to 5 GB) are always removed. Also remove the downloaded models (about 1 GB), the history of your last songs and your settings? Type Y or N, then press Enter"

# Close SongToMIDI when it is open (every program that runs from the program folder)
try {
    Get-CimInstance Win32_Process -ErrorAction Stop |
        Where-Object { ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($appHome, [StringComparison]::OrdinalIgnoreCase)) -or
                       ($_.CommandLine -and $_.CommandLine.IndexOf($appHome, [StringComparison]::OrdinalIgnoreCase) -ge 0 -and
                        $_.ProcessId -ne $PID) } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 1
} catch {}

# The icons (only those that start this copy) and the entry in the list of installed apps
$shell = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs"))) {
    $lnk = Join-Path $dir "SongToMIDI.lnk"
    if (Test-Path -LiteralPath $lnk) {
        try { if ($shell.CreateShortcut($lnk).Arguments -like "*$appHome*") { Remove-Item $lnk -Force } } catch {}
    }
}

Set-Location -LiteralPath $env:TEMP
$left = $false
for ($i = 0; $i -lt 10 -and (Test-Path -LiteralPath $appHome); $i++) {
    Remove-Item -LiteralPath $appHome -Recurse -Force -ErrorAction SilentlyContinue
    # Remove-Item in Windows PowerShell 5.1 can fail on very long paths: "rd" can remove them
    if (Test-Path -LiteralPath $appHome) { cmd /c rd /s /q "`"$appHome`"" 2>$null | Out-Null }
    if (Test-Path -LiteralPath $appHome) { Start-Sleep -Seconds 1 }
}
$uninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SongToMIDI"
if (Test-Path -LiteralPath $appHome) {
    $left = $true
    # Remove the rest when Windows starts the next time (a file that another program held open)
    try {
        New-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce" -Name "SongToMIDI-remove" `
            -Value "cmd /c rd /s /q `"$appHome`"" -PropertyType String -Force | Out-Null
    } catch {}
}
# The entry in the list of installed apps (what is left is removed when Windows starts again)
Remove-Item -LiteralPath $uninstallKey -Recurse -Force -ErrorAction SilentlyContinue
if ($all -match '^\s*[YyJj]') {
    Remove-Item -LiteralPath $data -Recurse -Force -ErrorAction SilentlyContinue
    # The Hugging Face folder can be moved with HF_HUB_CACHE or HF_HOME. Remove only the SongToMIDI note model there.
    $hubs = @()
    if ($env:HF_HUB_CACHE) { $hubs += $env:HF_HUB_CACHE }
    if ($env:HF_HOME) { $hubs += (Join-Path $env:HF_HOME "hub") }
    $hubs += (Join-Path $env:USERPROFILE ".cache\huggingface\hub")
    foreach ($hub in ($hubs | Select-Object -Unique)) {
        Get-ChildItem -LiteralPath $hub -Directory -Filter "models--kobimusic--dettato*" -ErrorAction SilentlyContinue |
            Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    }
}
Write-Host ""
if ($left) {
    Say "Some files could not be removed now: $appHome" "Yellow"
    Say "Windows removes them when the computer starts again." "Yellow"
} else {
    Say "SongToMIDI is removed." "Green"
}
Write-Host ""
Read-Host "  Press Enter to close this window" | Out-Null
