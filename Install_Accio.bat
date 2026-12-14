@echo off
setlocal
title Install Accio
cd /d "%~dp0"
set "DEST=%LOCALAPPDATA%\Programs\Accio"
echo.
echo   ==========================================
echo     Installing Accio
echo     Developed by Selim Tarabeah, MBBCh
echo   ==========================================
echo.
where py >nul 2>nul
if %errorlevel%==0 (set "PY=py -3") else (set "PY=python")
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo   Python is not installed.
  echo   Install Python 3.10+ from https://www.python.org/downloads/
  echo   and tick "Add python.exe to PATH", then run this installer again.
  pause
  exit /b 1
)

echo   [1/4] Copying program files to %DEST%
robocopy "%~dp0." "%DEST%" /E /NFL /NDL /NJH /NJS /NP /XD .git .venv build dist __pycache__ /XF *.pyc >nul
if errorlevel 8 (
  echo   Copy failed. If Accio is open, close it and run the installer again.
  pause
  exit /b 1
)
cd /d "%DEST%"

echo   [2/4] Preparing Python environment
if not exist ".venv\Scripts\pythonw.exe" %PY% -m venv .venv

echo   [3/4] Installing components (offline)
".venv\Scripts\python.exe" -m pip install -q --no-index --find-links wheels -r requirements.txt --disable-pip-version-check
if errorlevel 1 ".venv\Scripts\python.exe" -m pip install -q --timeout 60 --retries 10 -r requirements.txt --disable-pip-version-check
if errorlevel 1 (
  echo   Could not install components. Please send a screenshot of this window.
  pause
  exit /b 1
)

echo   [4/4] Creating Desktop and Start Menu shortcuts
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
 "$sh = New-Object -ComObject WScript.Shell;" ^
 "$dest = '%DEST%';" ^
 "$menu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs';" ^
 "foreach ($dir in @([Environment]::GetFolderPath('Desktop'), $menu)) {" ^
 "  $l = $sh.CreateShortcut((Join-Path $dir 'Accio.lnk'));" ^
 "  $l.TargetPath = Join-Path $dest '.venv\Scripts\pythonw.exe';" ^
 "  $l.Arguments = '-m accio';" ^
 "  $l.WorkingDirectory = $dest;" ^
 "  $l.IconLocation = (Join-Path $dest 'assets\accio.ico') + ',0';" ^
 "  $l.Description = 'Accio - find diagnoses in radiology reports';" ^
 "  $l.Save() };" ^
 "$u = $sh.CreateShortcut((Join-Path $menu 'Uninstall Accio.lnk'));" ^
 "$u.TargetPath = Join-Path $dest 'Uninstall_Accio.bat';" ^
 "$u.WorkingDirectory = $dest;" ^
 "$u.IconLocation = (Join-Path $dest 'assets\accio.ico') + ',0';" ^
 "$u.Save()"

echo.
echo   Done! Accio is installed.
echo   Open it any time from the Desktop icon or the Start Menu (search "Accio").
echo   Tip: right-click the Start Menu entry and choose "Pin to taskbar".
echo.
start "" "%DEST%\.venv\Scripts\pythonw.exe" -m accio
timeout /t 6 >nul
