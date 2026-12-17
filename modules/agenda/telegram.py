"""Los comandos de la agenda: `/recordar`, `/mes`, `/agenda`, `/entregado`, `/anulado`.

Cinco comandos y ninguna puerta para lo que llega suelto: un mensaje sin comando
sigue siendo de la captura. El bot despacha por nombre y no sabe que la agenda
existe (ADR 003).

  - `/recordar <título> el 2026-12-12 a las 18:00` crea y confirma con el día de
    la semana y el `#id`.
  - `/mes [2026-12]` devuelve el mes, con hoy por defecto (S6).
  - `/agenda` devuelve hoy en texto, para no esperar a la hora del envío.
  - `/entregado <id>` y `/anulado <id>` marcan el estado (S10).

Sin LLM y sin red: los cinco escriben y leen en la base que reciben.
"""

from __future__ import annotations

import re

from core.telegram import Comando, abre_con

from . import service

COMANDO_RECORDAR = "/recordar"
COMANDO_MES = "/mes"
COMANDO_AGENDA = "/agenda"
COMANDO_ENTREGADO = "/entregado"
COMANDO_ANULADO = "/anulado"

USO_RECORDAR = "uso: /recordar <título> el 2026-12-12 a las 18:00"
USO_MES = "uso: /mes 2026-12"
USO_ENTREGADO = "uso: /entregado <número>"
USO_ANULADO = "uso: /anulado <número>"

DESCRIPCION_RECORDAR = "apunta una entrega o una cita con su fecha"
DESCRIPCION_MES = "muestra el mes con los recordatorios por día"
DESCRIPCION_AGENDA = "muestra lo de hoy y lo atrasado"
DESCRIPCION_ENTREGADO = "marca un recordatorio como entregado"
DESCRIPCION_ANULADO = "anula un recordatorio que ya no aplica"

SIN_FECHA = service.SIN_FECHA
SIN_NADA_HOY = "hoy no hay nada en la agenda."
NO_EXISTE = "no existe el recordatorio {ident}."

_MES = re.compile(r"^(\d{4})-(\d{1,2})$")


def _cuerpo(texto: str, comando: str) -> str:
    """Lo que queda del mensaje al quitarle el comando, sin espacios de sobra."""
    limpio = (texto or "").strip()
    if limpio.lower().startswith(comando):
        return limpio[len(comando):].strip()
    return limpio


def manejar_recordar(conn, texto: str, update_id: int | None = None) -> str | None:
    """Crea el recordatorio y devuelve la confirmación. `None` si no es suyo."""
    if not abre_con(texto, COMANDO_RECORDAR):
        return None
    cuerpo = _cuerpo(texto, COMANDO_RECORDAR)
    if not cuerpo:
        return USO_RECORDAR
    try:
        creado = service.crear(conn, cuerpo)
    except service.SinTitulo:
        return USO_RECORDAR
    except service.SinFecha as error:
        return str(error)
    return creado["texto"] + _linea_google(creado.get("google"))


def _linea_google(estado) -> str:
    """Lo que se añade a la confirmación por el calendario, o nada.

    Sin Google configurado la confirmación no cambia ni un carácter: el usuario
    que no lo configuró no tiene que leer que no lo configuró. Con Google, una
    coletilla corta al final; el mensaje es de una línea y una acción (S4).
    """
    if estado is None:
        return ""
    if estado == "ok":
        return " · en Google"
    return f" · Google: {estado}"


def manejar_mes(conn, texto: str, update_id: int | None = None) -> str | None:
    """El mes pedido, o el de hoy. `None` si el mensaje no es un `/mes`."""
    if not abre_con(texto, COMANDO_MES):
        return None
    from core import recordatorios

    cuerpo = _cuerpo(texto, COMANDO_MES)
    if not cuerpo:
        hoy = recordatorios.ahora()
        return service.texto_del_mes(conn, hoy.year, hoy.month)
    encontrado = _MES.match(cuerpo)
    if encontrado is None:
        return USO_MES
    anio, mes = int(encontrado.group(1)), int(encontrado.group(2))
    if not 1 <= mes <= 12:
        return USO_MES
    return service.texto_del_mes(conn, anio, mes)


def manejar_agenda(
    conn, texto: str, update_id: int | None = None, ahora=None
) -> str | None:
    """Lo de hoy y lo atrasado, en texto. `None` si no es un `/agenda`.

    `ahora` entra por parámetro para probar la respuesta sin depender del reloj
    de la máquina; en el bot es la hora de Madrid de siempre.
    """
    if not abre_con(texto, COMANDO_AGENDA):
        return None
    from core import recordatorios

    hoy = (ahora or recordatorios.ahora()).date()
    return service.texto_de_hoy(conn, hoy) or SIN_NADA_HOY


def _marcar(
    conn, texto: str, comando: str, estado: str, uso: str
) -> str | None:
    """El camino común de los dos comandos de estado.

    Marcar algo que ya está en ese estado no es un error: la respuesta lo dice y
    la fila queda igual. Eso es lo que hace que reenviar el mismo mensaje —algo
    que Telegram hace— no rompa nada.
    """
    if not abre_con(texto, comando):
        return None
    cuerpo = _cuerpo(texto, comando)
    if not cuerpo:
        return uso
    try:
        ident = int(cuerpo.split()[0])
    except ValueError:
        return uso
    fila = service.marcar(conn, ident, estado)
    if fila is None:
        return NO_EXISTE.format(ident=ident)
    return f"✅ {fila['titulo']} → {estado}"


def manejar_entregado(conn, texto: str, update_id: int | None = None) -> str | None:
    """Marca entregado. `None` si el mensaje no es un `/entregado`."""
    return _marcar(conn, texto, COMANDO_ENTREGADO, "entregado", USO_ENTREGADO)


def manejar_anulado(conn, texto: str, update_id: int | None = None) -> str | None:
    """Marca anulado: lo saca de la agenda sin borrar el historial."""
    return _marcar(conn, texto, COMANDO_ANULADO, "anulado", USO_ANULADO)


def comandos(conexion) -> tuple[Comando, ...]:
    """Lo que la agenda le declara al bot compartido.

    `conexion` es el gestor de conexión del módulo: el bot abre una por comando,
    igual que el shell abre una por consulta, porque SQLite no cruza hilos.
    """

    def recordar(texto: str, update_id: int | None = None) -> str | None:
        with conexion() as conn:
            return manejar_recordar(conn, texto, update_id=update_id)

    def mes(texto: str, update_id: int | None = None) -> str | None:
        with conexion() as conn:
            return manejar_mes(conn, texto, update_id=update_id)

    def agenda(texto: str, update_id: int | None = None) -> str | None:
        with conexion() as conn:
            return manejar_agenda(conn, texto, update_id=update_id)

    def entregado(texto: str, update_id: int | None = None) -> str | None:
        with conexion() as conn:
            return manejar_entregado(conn, texto, update_id=update_id)

    def anulado(texto: str, update_id: int | None = None) -> str | None:
        with conexion() as conn:
            return manejar_anulado(conn, texto, update_id=update_id)

    return (
        Comando(
            nombre="recordar",
            descripcion=DESCRIPCION_RECORDAR,
            manejar=recordar,
            # Lo que el usuario escribe cuando no se acuerda del nombre exacto.
            alias=("recordatorio", "recordame"),
        ),
        Comando(nombre="mes", descripcion=DESCRIPCION_MES, manejar=mes),
        Comando(nombre="agenda", descripcion=DESCRIPCION_AGENDA, manejar=agenda),
        Comando(
            nombre="entregado", descripcion=DESCRIPCION_ENTREGADO, manejar=entregado
        ),
        Comando(nombre="anulado", descripcion=DESCRIPCION_ANULADO, manejar=anulado),
    )
