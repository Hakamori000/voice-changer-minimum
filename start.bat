@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC
python trashmic.py --preset mild %*
echo.
pause
