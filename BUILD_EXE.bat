@echo off
REM Double-click to build dist\BacktestLab.exe (Windows 10/11 x64).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0packaging\build_windows.ps1"
echo.
pause
