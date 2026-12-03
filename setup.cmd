@echo off
setlocal

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
set "SetupExitCode=%errorlevel%"

echo.
pause
exit /b %SetupExitCode%
