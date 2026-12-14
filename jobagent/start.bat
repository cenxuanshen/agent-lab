@echo off
chcp 65001 >nul
cd /d "%~dp0"
title JobHunter Workbench

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python not found. Install Python 3.10+ and add it to PATH.
  echo Or run:  py launcher.py
  pause
  exit /b 1
)

echo Starting JobHunter workbench ...
python launcher.py
if errorlevel 1 (
  echo.
  echo [ERROR] Launch failed. Run "python app.py" to see details.
  pause
)
