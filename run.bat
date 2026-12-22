@echo off
cd /d "%~dp0"
rem .venv\ready is a copy of the requirements that were installed. Install again when they change.
fc /b requirements.txt .venv\ready >nul 2>&1
if errorlevel 1 (
  py -3 -m venv .venv || goto :fail
  .venv\Scripts\python -m pip install -r requirements.txt || goto :fail
  copy /y requirements.txt .venv\ready >nul || goto :fail
)
.venv\Scripts\python overlay.py %*
if errorlevel 1 goto :fail
exit /b
:fail
echo.
echo Something went wrong. Python 3.10 or newer from python.org is needed.
pause
