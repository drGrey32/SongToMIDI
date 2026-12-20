@echo off
rem Double-click to start SongToMIDI. The first time, it installs SongToMIDI first.
rem To use the text version: SongToMIDI.bat --terminal
title SongToMIDI
cd /d "%~dp0"
if not exist "%~dp0pyproject.toml" (
  echo.
  echo  SongToMIDI cannot start from inside the ZIP file.
  echo  Right-click the ZIP file, click "Extract All...", then open the new folder
  echo  and double-click SongToMIDI.bat there.
  echo.
  pause
  exit /b 1
)
if not exist ".venv\installed.ok" (
  echo SongToMIDI is not installed yet. The installer starts now.
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -FromLauncher
  if errorlevel 1 (
    pause
    exit /b 1
  )
)
if "%~1"=="" (
  start "" ".venv\Scripts\pythonw.exe" "%~dp0start.pyw"
  exit /b 0
)
chcp 65001 >nul
".venv\Scripts\python.exe" "%~dp0start.pyw" %*
echo.
pause
