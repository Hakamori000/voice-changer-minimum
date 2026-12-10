@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - man
python trashmic.py --preset man %*
echo.
pause
