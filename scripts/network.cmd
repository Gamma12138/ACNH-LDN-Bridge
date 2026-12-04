@echo off
setlocal

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0network.ps1" %*
set "NetworkExitCode=%errorlevel%"

echo.
if not "%NetworkExitCode%"=="0" echo Network command exited with code %NetworkExitCode%.
pause
exit /b %NetworkExitCode%
