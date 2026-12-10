@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - man
if exist "%~dp0trashmic.exe" (
    "%~dp0trashmic.exe" --preset man %*
) else (
    python "%~dp0trashmic.py" --preset man %*
)
echo.
pause
