@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TRASHMIC - demo
python trashmic.py --preset mild --demo 5 --demo-file demo.wav
start "" demo.wav
pause
