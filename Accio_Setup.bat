@echo off
title Accio - setup
cd /d "%~dp0"
echo.
echo  ==== Accio setup ====
echo.
where py >nul 2>nul
if %errorlevel%==0 (set PY=py -3) else (set PY=python)
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo  Python is not installed.
  echo  Install Python 3.10+ from https://www.python.org/downloads/
  echo  and tick "Add python.exe to PATH" during install, then run this file again.
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe (
  echo  Creating private Python environment...
  %PY% -m venv .venv
)
echo  Installing components from the local "wheels" folder (no internet needed)...
.venv\Scripts\python.exe -m pip install --no-index --find-links wheels -r requirements.txt --disable-pip-version-check
if errorlevel 1 (
  echo.
  echo  Offline install failed - trying the internet instead...
  .venv\Scripts\python.exe -m pip install --timeout 60 --retries 10 -r requirements.txt --disable-pip-version-check
  if errorlevel 1 (
    echo.
    echo  Setup could not finish. Please send a screenshot of this window.
    pause
    exit /b 1
  )
)
echo.
echo  Setup complete. Starting Accio...
