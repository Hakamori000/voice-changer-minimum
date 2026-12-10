@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - trash
if exist "%~dp0trashmic.exe" (
    "%~dp0trashmic.exe" --preset trash %*
) else (
    python "%~dp0trashmic.py" --preset trash %*
)
echo.
pause
