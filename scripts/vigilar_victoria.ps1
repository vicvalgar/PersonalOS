# VictorIA · si la aplicacion no esta escuchando, la arranca.
#
# Pensado para el Programador de tareas cada pocos minutos. No toca la BIOS ni
# nada de la nube: cubre el caso real, que es el equipo encendido con la
# aplicacion cerrada o caida.
#
# No hace nada si el puerto ya responde: dos instancias pelearian por el offset
# de Telegram y una de las dos perderia mensajes.

param(
    [int]$Puerto = $(if ($env:VICTORIA_PUERTO) { [int]$env:VICTORIA_PUERTO } else { 8000 })
)

$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$log = Join-Path $raiz "data\logs\vigilante.log"
$lanzador = Join-Path $raiz "scripts\victoria_siempre.bat"

New-Item -ItemType Directory -Force -Path (Join-Path $raiz "data\logs") | Out-Null

function Escribir($texto) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $texto" | Add-Content -Path $log -Encoding utf8
}

function Esta-Escuchando([int]$p) {
    $cliente = New-Object Net.Sockets.TcpClient
    try {
        $tarea = $cliente.ConnectAsync("127.0.0.1", $p)
        # Un segundo alcanza: en local, si no contesta, no está.
        return $tarea.Wait(1000) -and $cliente.Connected
    } catch {
        return $false
    } finally {
        $cliente.Dispose()
    }
}

if (-not (Test-Path $lanzador)) {
    Escribir "FALLO: no encuentro $lanzador"
    exit 1
}

if (Esta-Escuchando $Puerto) {
    exit 0
}

Escribir "no escucha en el puerto $Puerto: arrancando"
Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "`"$lanzador`"" -WindowStyle Hidden
exit 0
