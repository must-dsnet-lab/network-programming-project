@echo off
setlocal
if not exist "%~dp0RoverMountainDelivery.exe" (
    echo Extract the full Rover Windows ZIP and run this launcher beside RoverMountainDelivery.exe.
    pause
    exit /b 1
)
if not defined ROVER_TIANMEN_ACCOUNTS if exist "%~dp0tianmen-accounts.json" (
    set "ROVER_TIANMEN_ACCOUNTS=%~dp0tianmen-accounts.json"
)
start "" /D "%~dp0." "%~dp0RoverMountainDelivery.exe" %*
exit /b %ERRORLEVEL%
