@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - demo
if exist "%~dp0trashmic.exe" (
    "%~dp0trashmic.exe" --preset mild --demo 5 --demo-file demo.wav %*
) else (
    python "%~dp0trashmic.py" --preset mild --demo 5 --demo-file demo.wav %*
)
start "" demo.wav
pause
