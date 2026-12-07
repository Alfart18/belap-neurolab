@echo off
chcp 65001 >nul
title Instalador NeuroLab Desktop - BELAP
cd /d "%~dp0"

echo ============================================================
echo   NeuroLab Desktop (BELAP - UAC) - Configuracion en Laptop
echo ============================================================
echo.

set "PY_CMD="
where py >nul 2>&1
if %errorlevel%==0 (
    set "PY_CMD=py -3"
) else (
    where python >nul 2>&1
    if %errorlevel%==0 (
        set "PY_CMD=python"
    ) else if exist "%LOCALAPPDATA%\Python\pythoncore-3.15-64\python.exe" (
        set "PY_CMD=%LOCALAPPDATA%\Python\pythoncore-3.15-64\python.exe"
    )
)

if "%PY_CMD%"=="" (
    echo [ERROR] No se encontro Python en esta laptop.
    echo Descarga Python 3.10 o 3.11 (64-bit) desde https://www.python.org/downloads/
    echo IMPORTANTE: Marca la casilla "Add Python to PATH" al instalar.
    echo.
    pause
    exit /b 1
)

echo [1/3] Python detectado: %PY_CMD%
%PY_CMD% --version

echo.
echo [2/3] Creando entorno local aislado (.venv) dentro de NeuroLab_Desktop...
if not exist ".venv\Scripts\python.exe" (
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] No se pudo crear el entorno virtual .venv.
        pause
        exit /b 1
    )
)

echo.
echo [3/3] Instalando dependencias cientificas (numpy, pandas, plotly, pillow, openpyxl, fpdf2)...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Fallo la instalacion de paquetes. Verifica la conexion a internet.
    pause
    exit /b 1
)

echo.
echo Verificando biblioteca nativa LSL (libs\lsl.dll)...
if exist "libs\lsl.dll" (
    echo [OK] libs\lsl.dll presente y lista.
) else (
    echo [AVISO] Falta libs\lsl.dll en la carpeta libs\.
)

echo.
echo ============================================================
echo   INSTALACION COMPLETADA CORRECTAMENTE
echo   Ahora puedes abrir la app con doble clic en: NeuroLab.vbs
echo ============================================================
echo.
pause
