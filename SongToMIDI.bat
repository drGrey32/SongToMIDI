@echo off
rem Double-click to start SongToMIDI.
rem In a downloaded folder it installs SongToMIDI, or updates the installed copy, then starts it.
rem In the program folder it starts SongToMIDI. The text version: SongToMIDI.bat --terminal
setlocal
title SongToMIDI
cd /d "%~dp0"
if not exist "%~dp0pyproject.toml" goto inzip
if exist "%~dp0install.json" if exist "%~dp0.venv\Scripts\pythonw.exe" goto installed
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -FromLauncher
if errorlevel 1 (
  echo.
  pause
  exit /b 1
)
exit /b 0

:installed
if "%~1"=="" (
  start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0start.pyw"
  exit /b 0
)
chcp 65001 >nul
"%~dp0.venv\Scripts\python.exe" "%~dp0start.pyw" %*
echo.
pause
exit /b

:inzip
echo.
echo  SongToMIDI cannot start from inside the ZIP file.
echo  Right-click the ZIP file, click "Extract All...", then open the new folder
echo  and double-click SongToMIDI.bat there.
echo.
pause
exit /b 1
