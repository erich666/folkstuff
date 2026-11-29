@echo off
rem Double-click to refresh the folk calendar and open it in your browser.
cd /d "%~dp0"
python folkcal.py --open
if errorlevel 1 pause
