@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - cable test
if exist "%~dp0trashmic.exe" (
    "%~dp0trashmic.exe" --beep 5
) else (
    python "%~dp0trashmic.py" --beep 5
)
echo.
pause
