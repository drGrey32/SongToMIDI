@echo off
rem Double-click to start SongToMIDI.
title SongToMIDI
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo SongToMIDI isn't installed yet. Running the installer first...
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
  if errorlevel 1 ( pause & exit /b 1 )
)
chcp 65001 >nul
".venv\Scripts\python.exe" -m songtomidi %*
echo.
pause
