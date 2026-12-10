@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - kid
if exist "%~dp0trashmic.exe" (
    "%~dp0trashmic.exe" --preset kid %*
) else (
    python "%~dp0trashmic.py" --preset kid %*
)
echo.
pause
