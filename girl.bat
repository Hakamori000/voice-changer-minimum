@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - girl
python trashmic.py --preset girl %*
echo.
pause
