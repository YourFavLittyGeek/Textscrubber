@echo off
REM Builds the standalone "Accio Web.exe" (local browser interface; no Python or Node needed on the target PC)
REM into "dist\Accio Web\". The prebuilt frontend (accio\web\static) is bundled; Node is only needed to rebuild it
REM (cd web && npm ci && npm run build).
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe call Accio_Setup.bat
call .venv\Scripts\activate.bat
python -m pip install --timeout 60 --retries 10 -r requirements-web.txt pyinstaller==6.22.3
if not exist accio\web\static\index.html (echo The frontend is not built: accio\web\static\index.html missing & pause & exit /b 1)
pyinstaller --noconfirm --windowed --name "Accio Web" --icon assets\accio.ico --add-data "profiles;profiles" --add-data "assets;assets" --add-data "accio/web/static;accio/web/static" --collect-submodules accio --collect-submodules uvicorn --hidden-import multipart run_accio_web.py
echo.
echo Done: "dist\Accio Web\Accio Web.exe"  (copy the whole "dist\Accio Web" folder to share it)
pause
