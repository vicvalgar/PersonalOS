"""La agenda del día sale sola a una hora fija, y tarde si el PC estaba apagado.

S7 de `buzon-nube.md` deja los avisos en el PC a propósito: mandarlos desde la
nube exige una copia del estado y dos escritores sobre los mismos datos. Lo que
se paga es esto: si la máquina está apagada a la hora del envío, la agenda sale
al arrancar, marcada como atrasada. La alternativa —no mandarla— sería perder el
día entero por no haber estado encendido.

La hora se configura con `VICTORIA_AGENDA_HORA` (`08:00` por defecto). Un valor
que no se entiende cae al de la casa y se dice en la salida de error: una agenda
que no sale porque la variable está mal escrita es peor que una a las ocho.

El estado de «ya salió hoy» vive en la tabla `agenda_envio`, no en memoria: un
reinicio a las nueve no puede mandar la agenda por segunda vez, y el techo de
`INTENTOS_MAXIMOS` impide que un envío roto martille a Telegram hasta la noche.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

from core import agenda, db, recordatorios, telegram

from . import service

VARIABLE_HORA = "VICTORIA_AGENDA_HORA"
HORA_POR_DEFECTO = "08:00"

# El aviso a la nube de que la agenda ya salió. Son dos y opcionales: sin ellas
# la máquina no tiene red de seguridad y no manda nada, que es el caso normal.
VARIABLE_LATIDO_URL = "VICTORIA_LATIDO_URL"
VARIABLE_LATIDO_SECRETO = "VICTORIA_LATIDO_SECRETO"

# Tres segundos: el latido cierra una pasada que ya entregó la agenda, así que
# una nube caída no puede alargarla.
TIEMPO_MAXIMO_LATIDO = 3

# Tres intentos: el primero y dos reintentos por si la red estaba caída. Pasado
# eso, el día se da por perdido y se cuenta en la salida de error, en vez de
# seguir tirando de la API cada minuto.
INTENTOS_MAXIMOS = 3

# Dentro de esta ventana la agenda sigue siendo «la de hoy a su hora» y sale sin
# decir nada; fuera, sale diciendo que llegó tarde. Diez minutos es la diferencia
# entre un arranque y un PC que estuvo apagado toda la tarde.
TOLERANCIA = timedelta(minutes=10)

# Cada cuánto se mira el reloj. Un minuto es lo que tarda una agenda en salir
# después de la hora; no hay costo, es una consulta local.
INTERVALO = 60.0

PIE_ATRASADA = "La agenda de hoy, con retraso: el PC estaba apagado a su hora."


def hora(entorno=None) -> str:
    """La hora del envío, en `HH:MM`. Un valor raro cae al de la casa."""
    crudo = ((os.environ if entorno is None else entorno).get(VARIABLE_HORA) or "").strip()
    try:
        return datetime.strptime(crudo, "%H:%M").strftime("%H:%M")
    except ValueError:
        if crudo:
            print(
                f"agenda: {VARIABLE_HORA} no es una hora ({crudo!r}); "
                f"se usa {HORA_POR_DEFECTO}",
                file=sys.stderr,
            )
        return HORA_POR_DEFECTO


def _programada(ahora: datetime, hora_texto: str) -> datetime:
    """El momento de hoy en que tocaba el envío."""
    reloj = datetime.strptime(hora_texto, "%H:%M").time()
    return datetime.combine(ahora.date(), reloj)


def _fila(conn, dia: date) -> dict | None:
    fila = conn.execute(
        "SELECT * FROM agenda_envio WHERE dia = ?", (dia.isoformat(),)
    ).fetchone()
    return dict(fila) if fila is not None else None


def ya_enviada(conn, dia: date) -> bool:
    """Si la agenda de ese día llegó a entregarse de verdad.

    `message_id` en 0 es un intento fallido: el día no está cumplido y el bucle
    puede reintentar.
    """
    fila = _fila(conn, dia)
    return fila is not None and fila["message_id"] != 0


def toca_enviar(conn, ahora: datetime, hora_texto: str) -> bool:
    """Si a esta hora corresponde mandar la agenda de hoy y todavía se puede."""
    if ahora < _programada(ahora, hora_texto):
        return False
    fila = _fila(conn, ahora.date())
    if fila is None:
        return True
    return fila["message_id"] == 0 and fila["intentos"] < INTENTOS_MAXIMOS


def _mandar_resumen_clima_matutino(token_: str, chats, conn) -> None:
    """Genera y envía la tarjeta de previsión a 3 días vista con estética Cobalt Screenprint."""
    if not (token_ or "").strip() or not chats:
        return
    try:
        from modules.weather.module import Clima
        from contextlib import contextmanager

        @contextmanager
        def conexion():
            yield conn

        clima_mod = Clima(conexion)
        consultas = clima_mod.consultas_de_telegram()
        res = consultas["clima"]["leer"]()
        if isinstance(res, dict) and res.get("foto"):
            for chat in chats:
                telegram.enviar_foto(token_, chat, res["foto"], pie=res.get("texto", ""))
    except Exception as error:  # noqa: BLE001 - un fallo en el clima no anula la agenda
        print(f"agenda-clima: no se pudo enviar el resumen matutino ({type(error).__name__}: {error})", file=sys.stderr)


def _avisar_latido(dia: date) -> None:
    """Le dice a la nube que la agenda de hoy ya salió, si hay nube configurada.

    Sin URL o sin secreto no se intenta nada ni se dice nada: es el caso normal
    de una máquina que no usa la red de seguridad. No levanta nunca porque la
    agenda ya está entregada: un latido perdido sólo puede hacer que la nube
    mande un aviso de más, nunca que se pierda el de menos.
    """
    url = (os.environ.get(VARIABLE_LATIDO_URL) or "").strip()
    secreto = (os.environ.get(VARIABLE_LATIDO_SECRETO) or "").strip()
    if not url or not secreto:
        return
    try:
        peticion = urllib.request.Request(
            url,
            data=json.dumps({"dia": dia.isoformat()}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Victoria-Latido": secreto,
                # Cloudflare corta con un 403 (error 1010) una petición sin
                # `user-agent`: sin esta cabecera el latido no llega nunca y la
                # nube hablaría todos los días, que es justo lo que evita.
                "User-Agent": "victoria-latido/1.0",
            },
        )
        with urllib.request.urlopen(peticion, timeout=TIEMPO_MAXIMO_LATIDO) as respuesta:
            respuesta.read()
    except Exception as error:  # noqa: BLE001 - un latido perdido no toca la agenda
        print(
            f"agenda-latido: no se pudo avisar a la nube "
            f"({type(error).__name__}: {error})",
            file=sys.stderr,
        )


def registrar(
    conn, dia: date, message_id: int | None, atrasada: bool, ahora: datetime
) -> None:
    """Apunta el intento del día. El primero entra, los demás suman.

    Se registra también el que falló (`message_id` en 0): sin esa fila no habría
    forma de contar los intentos y el bucle reintentaría para siempre.
    """
    with conn:
        conn.execute(
            """
            INSERT INTO agenda_envio (dia, enviado_at, message_id, atrasada, intentos)
            VALUES (?, ?, ?, ?, 1)
            ON CONFLICT(dia) DO UPDATE SET
                enviado_at = excluded.enviado_at,
                message_id = excluded.message_id,
                atrasada   = excluded.atrasada,
                intentos   = agenda_envio.intentos + 1
            """,
            (
                dia.isoformat(),
                ahora.strftime(recordatorios.AHORA),
                int(message_id or 0),
                1 if atrasada else 0,
            ),
        )


def una_pasada(
    conn,
    token_: str,
    chats,
    carpeta,
    *,
    ahora: datetime | None = None,
    hora_texto: str | None = None,
) -> dict:
    """Dibuja la agenda de hoy y la manda, si toca. Devuelve qué pasó.

    Recibe `ahora` y la hora por parámetro para poder probar el arranque tarde
    sin tocar el reloj de la máquina, y porque una función que lee el reloj dos
    veces puede caer a los dos lados de la hora en el mismo envío.
    """
    cuando_ahora = ahora if ahora is not None else recordatorios.ahora()
    cuando_toca = hora_texto or hora()
    dia = cuando_ahora.date()

    if not toca_enviar(conn, cuando_ahora, cuando_toca):
        return {"enviada": False, "atrasada": False, "message_id": None}

    atrasada = cuando_ahora - _programada(cuando_ahora, cuando_toca) > TOLERANCIA
    filas = service.de_la_agenda(conn, dia, maximo=agenda.MAXIMO_FILAS)
    ruta = agenda.dibujar(agenda.ruta_de(Path(carpeta), dia), dia, filas, ahora=cuando_ahora)
    pie = PIE_ATRASADA if atrasada else ""

    ids = [telegram.enviar_foto(token_ or "", chat, ruta, pie) for chat in chats]
    entregados = [message_id for message_id in ids if message_id]

    # Envío matutino complementario: Tarjeta de tiempo a 3 días vista (Cobalt Screenprint)
    _mandar_resumen_clima_matutino(token_, chats, conn)
    # Qué viajó en cada mensaje: es lo que después permite que un 👍 marque
    # exactamente esas entregas y no otras. Se apunta **todos** los envíos, no
    # sólo el primero: con dos destinatarios hay dos tarjetas, y la reacción a la
    # segunda también tiene que marcar.
    for message_id in entregados:
        service.apuntar_aviso(conn, filas, message_id)
    registrar(conn, dia, entregados[0] if entregados else None, atrasada, cuando_ahora)
    # La nube sólo calla si la agenda salió de verdad: un envío que falló tiene
    # que dejar que la red de seguridad hable.
    if entregados:
        _avisar_latido(dia)
    return {
        "enviada": bool(entregados),
        "atrasada": atrasada,
        "message_id": entregados[0] if entregados else None,
    }


class BucleDiario:
    """El hilo que mira el reloj: arranca con la app y se para con ella.

    Es `daemon` y no propaga errores, por el mismo motivo que el bot: la web no
    puede depender de que Telegram conteste (ADR 003, regla 1). La primera
    pasada va en cuanto arranca, que es el envío atrasado de S7.
    """

    def __init__(
        self,
        token_: str,
        chats,
        ruta_db,
        carpeta,
        entorno=None,
        intervalo: float = INTERVALO,
    ) -> None:
        self._token = (token_ or "").strip()
        self._chats = tuple(chats)
        self._ruta_db = Path(ruta_db)
        self._carpeta = Path(carpeta)
        self._entorno = entorno
        self._intervalo = intervalo
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None

    def arrancar(self) -> None:
        """Empieza a mirar el reloj. Sin token o sin destinatario no hace nada."""
        if not self._token or not self._chats:
            return
        self._hilo = threading.Thread(
            target=self._correr, name="agenda-diaria", daemon=True
        )
        self._hilo.start()

    def _correr(self) -> None:
        conn = None
        try:
            conn = db.conectar(self._ruta_db)
            while not self._parar.is_set():
                try:
                    una_pasada(
                        conn,
                        self._token,
                        self._chats,
                        self._carpeta,
                        hora_texto=hora(self._entorno),
                    )
                except Exception as error:  # noqa: BLE001 - el hilo no tumba la app
                    print(
                        f"agenda: no se pudo mandar "
                        f"({type(error).__name__}: {error})",
                        file=sys.stderr,
                    )
                self._parar.wait(self._intervalo)
        except Exception as error:  # noqa: BLE001 - el hilo no tumba la app
            print(
                f"agenda: el bucle se detuvo ({type(error).__name__}: {error})",
                file=sys.stderr,
            )
        finally:
            if conn is not None:
                conn.close()

    def parar(self) -> None:
        """Pide al hilo que termine; el `wait` lo despierta."""
        self._parar.set()
