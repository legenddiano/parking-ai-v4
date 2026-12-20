@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python launcher was not found. Install Python 3.11 and try again.
  pause
  exit /b 1
)
py -3.11 -m venv .venv
if errorlevel 1 goto failed
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
if errorlevel 1 goto failed
python -m pip install -r requirements_ai_parking.txt
if errorlevel 1 goto failed
python -m pip install -r requirements_voice.txt
if errorlevel 1 goto failed
echo Setup completed.
pause
exit /b 0
:failed
echo Setup failed. Check the message above and verify Python 3.11 is installed.
pause
exit /b 1