@echo off
setlocal
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0start_tianmen_accounts.ps1" %*
set "rover_status=%ERRORLEVEL%"
if "%rover_status%"=="0" exit /b 0
echo.
echo Tianmen account service exited with code %rover_status%.
pause
exit /b %rover_status%
