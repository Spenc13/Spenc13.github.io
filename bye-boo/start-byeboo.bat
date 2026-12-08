@echo off
rem Double-click to start Bye Boo. First run sets everything up (a few minutes).
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Get it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^), then run this again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Setting up Bye Boo for the first time...
  py -m venv .venv || goto :fail
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail
  ".venv\Scripts\python.exe" -m playwright install chromium || goto :fail
)

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo.
  echo Created .env - fill in your keys and sheet ID, save it, then run this again.
  notepad ".env"
  pause
  exit /b 0
)

echo Starting Bye Boo at http://127.0.0.1:8765  ^(close this window to stop^)
".venv\Scripts\python.exe" -m byeboo ui
pause
exit /b 0

:fail
echo Setup failed - see the messages above.
pause
exit /b 1
