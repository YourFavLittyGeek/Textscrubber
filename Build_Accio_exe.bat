@echo off
REM Builds a standalone Accio.exe (no Python needed on the target PC) into dist\Accio\
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe call Accio_Setup.bat
call .venv\Scripts\activate.bat
python -m pip install --timeout 60 --retries 10 pyinstaller
pyinstaller --noconfirm --windowed --name Accio --add-data "profiles;profiles" --collect-submodules accio run_accio.py
echo.
echo Done: dist\Accio\Accio.exe  (copy the whole dist\Accio folder to share it)
pause
