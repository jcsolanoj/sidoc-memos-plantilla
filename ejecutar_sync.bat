@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"

if not exist "logs" mkdir "logs"
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd"') do set "FECHA=%%i"
set "LOGFILE=logs\sync_%FECHA%.log"

echo [%date% %time%] Iniciando sincronizacion SIDOC... >> "%LOGFILE%"

if "%~1"=="--manual" (
    python -u descargar_memos.py --dias 7 --sync
    echo [%date% %time%] Fin ejecucion manual ^(exit=!ERRORLEVEL!^) >> "%LOGFILE%"
    echo.
    echo Proceso finalizado. Revisa el detalle arriba o en %LOGFILE%.
    pause
) else (
    python -u descargar_memos.py --dias 7 --sync >> "%LOGFILE%" 2>&1
    echo [%date% %time%] Fin ejecucion automatica ^(exit=!ERRORLEVEL!^) >> "%LOGFILE%"
)
