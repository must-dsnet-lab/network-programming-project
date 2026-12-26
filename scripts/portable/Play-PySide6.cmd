@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
set "ROVER_HOME=%~dp0"
set "EXE=%~dp0RoverMountainDelivery\RoverMountainDelivery.exe"
set "ROVER_TIANMEN_UE_GAME=%~dp0Game\TianmenGraybox\Binaries\Win64\TianmenGraybox.exe"
set "ROVER_DATA=%LOCALAPPDATA%\Rover\Tianmen\Accounts"
set "ROVER_TIANMEN_ACCOUNTS="
if exist "%ROVER_DATA%\tianmen-accounts.json" set "ROVER_TIANMEN_ACCOUNTS=%ROVER_DATA%\tianmen-accounts.json"
if not exist "%EXE%" (
  echo Extract the entire Windows ZIP first. Keep all the folders together.
  pause
  exit /b 2
)
echo Rover 0.4.2 - lightweight desktop. For LAN play, run Start-Accounts.cmd first.
"%EXE%" --edition pyside6
if errorlevel 1 (
  echo Rover could not complete this step. See START-HERE.txt for troubleshooting.
  pause
  exit /b 1
)
exit /b 0
