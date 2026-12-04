@echo off
setlocal

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop.ps1"
set "StopExitCode=%errorlevel%"

echo.
if not "%StopExitCode%"=="0" echo Stop exited with code %StopExitCode%.
pause
exit /b %StopExitCode%
