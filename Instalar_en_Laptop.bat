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
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
    if %errorlevel%==0 set "PY_CMD=py -3"
)

if "%PY_CMD%"=="" (
    where python >nul 2>&1
    if %errorlevel%==0 (
        python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
        if %errorlevel%==0 set "PY_CMD=python"
    )
)

if "%PY_CMD%"=="" (
    for %%P in (
        "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
        "%LOCALAPPDATA%\Python\pythoncore-3.15-64\python.exe"
        "%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
        "%LOCALAPPDATA%\Python\pythoncore-3.13-64\python.exe"
        "%LOCALAPPDATA%\Python\pythoncore-3.12-64\python.exe"
        "%LOCALAPPDATA%\Python\pythoncore-3.11-64\python.exe"
        "%ProgramFiles%\Python313\python.exe"
        "%ProgramFiles%\Python312\python.exe"
        "%ProgramFiles%\Python311\python.exe"
        "%ProgramFiles%\Python310\python.exe"
    ) do (
        if exist %%P (
            set "PY_CMD=%%~P"
            goto :found_py
        )
    )
)

:found_py
if "%PY_CMD%"=="" (
    echo [ERROR] No se encontro Python 3.10 o superior ^(64-bit^) en esta laptop.
    echo Descarga Python 3.11 ^(64-bit^) desde https://www.python.org/downloads/
    echo IMPORTANTE: Marca la casilla "Add Python to PATH" al instalar.
    echo.
    pause
    exit /b 1
)

echo [1/3] Python detectado: %PY_CMD%
%PY_CMD% --version

echo.
echo [2/3] Creando entorno local aislado ^(.venv^) dentro de la carpeta...
if not exist ".venv\Scripts\python.exe" (
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] No se pudo crear el entorno virtual .venv.
        pause
        exit /b 1
    )
)

echo.
echo [3/3] Instalando dependencias cientificas ^(numpy, pandas, plotly, pillow, openpyxl, fpdf2^)...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Fallo la instalacion de paquetes. Verifica tu conexion a internet.
    pause
    exit /b 1
)

echo.
echo Verificando biblioteca nativa LSL ^(libs\lsl.dll^)...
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
