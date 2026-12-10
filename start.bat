@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC
if exist "%~dp0trashmic.exe" (
    "%~dp0trashmic.exe" --preset mild %*
) else (
    python "%~dp0trashmic.py" --preset mild %*
)
echo.
pause
