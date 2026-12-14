@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -c "import openpyxl, customtkinter" >nul 2>nul
if errorlevel 1 call Accio_Setup.bat
if errorlevel 1 exit /b 1
start "" .venv\Scripts\pythonw.exe -m accio
