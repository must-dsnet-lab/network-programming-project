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
if not exist "%ROVER_TIANMEN_UE_GAME%" (
  echo Game files are missing. Extract the entire ZIP or choose Play-PySide6.cmd.
  pause
  exit /b 2
)
"%EXE%" --edition ue5 --check-menu
if errorlevel 1 goto failure
"%EXE%" --edition pyside6 --check-menu
if errorlevel 1 goto failure
"%~dp0RoverMountainDelivery\_internal\rover-openssl\openssl.exe" version
if errorlevel 1 goto failure
echo Both launcher menus and OpenSSL loaded. Start Play-Windows.cmd to drive.
if /i not "%~1"=="--quiet" pause
exit /b 0
:failure
echo The launcher check failed. See START-HERE.txt.
if /i not "%~1"=="--quiet" pause
exit /b 1
