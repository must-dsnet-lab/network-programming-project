@echo off
setlocal
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0open_tianmen_accounts_db.ps1" %*
set "rover_status=%ERRORLEVEL%"
if "%rover_status%"=="0" exit /b 0
echo.
echo DB Browser launcher exited with code %rover_status%.
pause
exit /b %rover_status%
