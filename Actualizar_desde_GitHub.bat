@echo off
chcp 65001 >nul
title Actualizar NeuroLab Desktop desde GitHub
cd /d "%~dp0"

echo ============================================================
echo   NeuroLab Desktop (BELAP) - Actualizar desde GitHub
echo ============================================================
echo.

if not exist ".git" (
    echo [AVISO] Esta carpeta fue descargada como ZIP y no es un clon Git.
    echo Para recibir actualizaciones con 1 clic, clona el repositorio con:
    echo   git clone ^<URL_DEL_REPOSITORIO^>
    echo.
    pause
    exit /b 1
)

where git >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Git no esta instalado en esta laptop.
    echo Descargalo desde https://git-scm.com/download/win
    echo.
    pause
    exit /b 1
)

echo [1/2] Descargando ultimos cambios desde GitHub...
git pull --ff-only
if errorlevel 1 (
    echo [ERROR] No se pudo actualizar desde GitHub. Verifica tu conexion o cambios locales.
    pause
    exit /b 1
)

if exist ".venv\Scripts\python.exe" (
    echo.
    echo [2/2] Actualizando dependencias en .venv...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

echo.
echo [OK] Actualizacion completada. Ya puedes abrir NeuroLab.vbs.
pause
