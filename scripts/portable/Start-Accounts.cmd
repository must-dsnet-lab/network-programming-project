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
echo Rover 0.4.2 - account service
echo For a tablet, choose the IPv4 address of the PC on the shared private Wi-Fi.
echo To test on this computer only, enter 127.0.0.1.
echo When the service starts, copy ONLY this file to the tablet:
echo "%ROVER_DATA%\tianmen-accounts.json"
echo Leave this window open. Press Ctrl+C after the trip to stop the service.
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; [Net.Dns]::GetHostAddresses([Net.Dns]::GetHostName()) | Where-Object { $_.AddressFamily -eq 'InterNetwork' } | ForEach-Object { Write-Host $_.IPAddressToString }; $ip=(Read-Host 'PC IPv4').Trim(); if ($ip -notmatch '^\d{1,3}(\.\d{1,3}){3}$') { throw 'Enter an IPv4 address' }; & $env:EXE --accounts --bind $ip --data-dir $env:ROVER_DATA; exit $LASTEXITCODE"
if errorlevel 1 (
  echo Rover could not complete this step. See START-HERE.txt for troubleshooting.
  pause
  exit /b 1
)
exit /b 0
