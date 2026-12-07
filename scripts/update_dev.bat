@echo off
chcp 65001 >nul
title BELAP NeuroLab Desktop - Git Update
cd /d "%~dp0\.."

if not exist ".git" (
    echo [INFO] This directory is not a Git clone. Download the latest release from GitHub Releases.
    pause
    exit /b 1
)

where git >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Git is not installed on this system.
    pause
    exit /b 1
)

echo [1/2] Pulling latest changes from GitHub...
git pull --ff-only
if errorlevel 1 (
    echo [ERROR] git pull failed. Check connectivity or local uncommitted changes.
    pause
    exit /b 1
)

if exist ".venv\Scripts\python.exe" (
    echo [2/2] Syncing Python dependencies...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

echo [OK] Repository updated.
pause
