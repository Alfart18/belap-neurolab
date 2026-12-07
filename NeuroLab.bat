@echo off
title NeuroLab Desktop - BELAP
cd /d "%~dp0"
if exist "runtime\python.exe" (
    "runtime\python.exe" -I NeuroLab.py
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" NeuroLab.py
) else if exist "%LOCALAPPDATA%\Python\pythoncore-3.15-64\python.exe" (
    "%LOCALAPPDATA%\Python\pythoncore-3.15-64\python.exe" NeuroLab.py
) else (
    where py >nul 2>&1 && (py -3 NeuroLab.py) || (python NeuroLab.py)
)
