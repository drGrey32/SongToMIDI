@echo off
rem Double-click to start SongToMIDI.
rem In a downloaded folder it installs SongToMIDI, or updates the installed copy, then starts it.
rem In the program folder it starts SongToMIDI. The text version: SongToMIDI.bat --terminal
setlocal
title SongToMIDI
cd /d "%~dp0"
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=powershell"
if not exist "%~dp0pyproject.toml" goto inzip
if exist "%~dp0install.json" if exist "%~dp0.venv\Scripts\pythonw.exe" goto installed

echo.
echo  SongToMIDI is starting the installer. Please wait...
echo.
rem install.ps1 makes this file as its first step: when it is not there, Windows did not let the script run.
set "SONGTOMIDI_MARK=%TEMP%\SongToMIDI-installer-%RANDOM%%RANDOM%.txt"
if exist "%SONGTOMIDI_MARK%" del /q "%SONGTOMIDI_MARK%" >nul 2>&1
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -FromLauncher
set "CODE=%ERRORLEVEL%"
if "%CODE%"=="0" (
  if exist "%SONGTOMIDI_MARK%" del /q "%SONGTOMIDI_MARK%" >nul 2>&1
  exit /b 0
)
if not exist "%SONGTOMIDI_MARK%" (
  echo.
  echo  Windows did not let the SongToMIDI installer start.
  echo  This computer blocks programs of this type ^(PowerShell scripts^).
  echo  Ask the person who manages this computer to allow SongToMIDI, then start SongToMIDI.bat again.
)
if exist "%SONGTOMIDI_MARK%" del /q "%SONGTOMIDI_MARK%" >nul 2>&1
echo.
pause
exit /b 1

:installed
rem The program's own Python must work. If it does not (for example, a part of it was removed), repair it first.
"%~dp0.venv\Scripts\python.exe" -c "import sys" >nul 2>&1
if errorlevel 1 goto repair
if "%~1"=="" (
  start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0start.pyw"
  exit /b 0
)
chcp 65001 >nul
"%~dp0.venv\Scripts\python.exe" "%~dp0start.pyw" %*
echo.
pause
exit /b

:repair
echo.
echo  A part of SongToMIDI does not work. SongToMIDI repairs it now. Please wait...
echo.
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -FromLauncher -Repair
if errorlevel 1 (
  echo.
  pause
  exit /b 1
)
exit /b 0

:inzip
echo.
echo  SongToMIDI cannot start from inside the ZIP file.
echo  Right-click the ZIP file, click "Extract All...", then open the new folder
echo  and double-click SongToMIDI.bat there.
echo.
pause
exit /b 1
