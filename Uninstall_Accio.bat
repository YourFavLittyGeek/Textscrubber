@echo off
title Uninstall Accio
set "DEST=%LOCALAPPDATA%\Programs\Accio"
echo.
echo   This removes the Accio program and its shortcuts.
echo   Your profiles and settings in Documents\Accio are kept.
echo.
choice /c YN /m "  Uninstall Accio now"
if errorlevel 2 exit /b 0
powershell -NoProfile -Command "Remove-Item -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Accio.lnk'), (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Accio.lnk'), (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Uninstall Accio.lnk')"
cd /d "%TEMP%"
echo   Accio has been removed.
timeout /t 3 >nul
start "" /b cmd /c "timeout /t 1 >nul & rmdir /s /q "%DEST%""
