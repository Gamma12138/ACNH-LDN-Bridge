@echo off
setlocal

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
set "SetupExitCode=%errorlevel%"

echo.
if not "%SetupExitCode%"=="0" echo Setup exited with code %SetupExitCode%.
pause
exit /b %SetupExitCode%
