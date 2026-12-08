@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"

if not exist "logs" mkdir "logs"
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd"') do set "FECHA=%%i"
set "LOGFILE=logs\listener_%FECHA%.log"

echo [%date% %time%] Iniciando listener IMAP IDLE (etiqueta SIDOC)... >> "%LOGFILE%"
python -u imap_listener.py >> "%LOGFILE%" 2>&1
