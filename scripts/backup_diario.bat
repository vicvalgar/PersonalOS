@echo off
REM VictorIA · copia diaria. Lo lanza el Programador de tareas de Windows.
REM Crea, verifica y rota. Si la verificación falla, deja constancia en el log.

cd /d "%~dp0.."

if not exist "data\backups" mkdir "data\backups"

echo. >> "data\backups\backup.log"
echo === %DATE% %TIME% === >> "data\backups\backup.log"
python scripts\backup.py --crear --mantener 7 >> "data\backups\backup.log" 2>&1

if errorlevel 1 (
    echo FALLO: la copia no se pudo verificar >> "data\backups\backup.log"
    exit /b 1
)

echo OK >> "data\backups\backup.log"
exit /b 0
