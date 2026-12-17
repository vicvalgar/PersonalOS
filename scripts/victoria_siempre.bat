@echo off
REM VictorIA · mantener el bot escuchando.
REM Lo lanza el Programador de tareas de Windows al iniciar sesion.
REM Un bot apagado no oye nada: los mensajes que llegan mientras no corre se
REM pierden cuando Telegram los descarta, a las 24 horas.
REM
REM El puerto se puede pisar con una variable de entorno; si no, 8000.

cd /d "%~dp0.."

if "%VICTORIA_PUERTO%"=="" set VICTORIA_PUERTO=8000
if not exist "data\logs" mkdir "data\logs"

echo. >> "data\logs\victoria.log"
echo === %DATE% %TIME% === >> "data\logs\victoria.log"

python -m uvicorn app:app --host 127.0.0.1 --port %VICTORIA_PUERTO% >> "data\logs\victoria.log" 2>&1

if errorlevel 1 (
    echo FALLO: la aplicacion termino con error >> "data\logs\victoria.log"
    exit /b 1
)
exit /b 0
