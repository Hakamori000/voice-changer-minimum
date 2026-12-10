@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - build exe
python -m pip install --upgrade pyinstaller
if errorlevel 1 goto failed
python -m PyInstaller --noconfirm --clean --onefile --name trashmic --collect-all sounddevice --console trashmic.py
if errorlevel 1 goto failed
echo.
echo Done: dist\trashmic.exe
pause
exit /b 0

:failed
echo.
echo Build failed. Check that Python and internet are available.
pause
exit /b 1
