@echo off
REM VictorIA - arranca la app y abre el navegador.
REM Si ya esta corriendo, no arranca otra: solo abre la pestana.
REM Para parar: cerra esta ventana o pulsa Ctrl+C.

setlocal
cd /d "%~dp0"

REM Cambia el puerto aca si el 8000 choca con otra cosa.
set "PUERTO=8000"
set "URL=http://127.0.0.1:%PUERTO%/"

REM --- Ya hay algo escuchando en ese puerto? ---
powershell -NoProfile -Command "try { $c = New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1', %PUERTO%); $c.Close(); exit 0 } catch { exit 1 }"
if not errorlevel 1 (
    echo VictorIA ya esta corriendo en %URL%
    start "" "%URL%"
    exit /b 0
)

REM --- Abre el navegador cuando el servidor responda, sin bloquear esta ventana ---
start "" powershell -NoProfile -WindowStyle Hidden -Command "for ($n = 0; $n -lt 60; $n++) { try { $c = New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1', %PUERTO%); $c.Close(); Start-Process '%URL%'; break } catch { Start-Sleep -Milliseconds 500 } }"

echo VictorIA - servidor en %URL%
echo Para parar: cerra esta ventana o pulsa Ctrl+C.
echo.

python -m uvicorn app:app --host 127.0.0.1 --port %PUERTO%

echo.
echo El servidor se detuvo. Si arriba hay un error, esta ventana queda abierta para leerlo.
pause
