@echo off
rem Double-click to start SongToMIDI. It opens in its own window.
rem To use the old text interface, run: .venv\Scripts\python.exe -m songtomidi --terminal
title SongToMIDI
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo SongToMIDI isn't installed yet. Running the installer first...
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
  if errorlevel 1 ( pause & exit /b 1 )
)
if "%~1"=="" (
  start "" ".venv\Scripts\pythonw.exe" -m songtomidi
  exit /b 0
)
chcp 65001 >nul
".venv\Scripts\python.exe" -m songtomidi %*
echo.
pause
