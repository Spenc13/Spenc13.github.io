@echo off
rem Double-click to start Bye Boo. It updates itself from GitHub when a new version is out.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1"
if errorlevel 1 pause
