@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - setup
echo Installing Python dependencies...
echo.
python --version >nul 2>&1
if errorlevel 1 goto nopython
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo.
echo Done. Now run start.bat / trash.bat / kid.bat / girl.bat / man.bat.
pause
exit /b 0

:nopython
echo Python not found.
echo Install Python 3.10 or newer from https://python.org
echo and enable "Add python.exe to PATH" during setup.
pause
exit /b 1

:failed
echo.
echo Failed to install dependencies. Check your internet connection.
pause
exit /b 1
