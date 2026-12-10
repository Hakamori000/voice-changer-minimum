@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - girl
if exist "%~dp0trashmic.exe" (
    "%~dp0trashmic.exe" --preset girl %*
) else (
    python "%~dp0trashmic.py" --preset girl %*
)
echo.
pause
