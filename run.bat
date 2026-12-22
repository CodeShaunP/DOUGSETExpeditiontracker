@echo off
cd /d "%~dp0"
if not exist .venv\ready (
  py -3 -m venv .venv || goto :fail
  .venv\Scripts\python -m pip install -r requirements.txt || goto :fail
  echo ok> .venv\ready
)
.venv\Scripts\python overlay.py %*
if errorlevel 1 goto :fail
exit /b
:fail
echo.
echo Something went wrong. Python 3.10 or newer from python.org is needed.
pause
