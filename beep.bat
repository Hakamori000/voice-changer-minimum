@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - cable test
python trashmic.py --beep 5
echo.
pause
