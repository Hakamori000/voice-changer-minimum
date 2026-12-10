@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - kid
python trashmic.py --preset kid %*
echo.
pause
