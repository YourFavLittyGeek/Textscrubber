@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  echo Accio is not set up yet. Running setup first...
  call Accio_Setup.bat
)
start "" .venv\Scripts\pythonw.exe -m accio
