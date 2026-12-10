@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - trash
python trashmic.py --preset trash %*
echo.
pause
