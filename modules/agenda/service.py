"""Los recordatorios vistos por el bot: crear, ver el mes y marcarlos.

El usuario eligió empezar por Telegram (`buzon-nube.md`, L9), así que esta capa
no dibuja nada: convierte lo que se escribe en el chat en filas de `recordatorio`
y las filas en texto para el chat. El dibujo de la tarjeta vive en
`core/agenda.py` y la pantalla web es otra tarea (T8).

Nada de esto usa LLM: leer una fecha ISO al final de una frase es una expresión
regular. Aceptar «el jueves que viene» sería prometer un idioma que después no
se cumple, y una fecha mal entendida es peor que una fecha que se pide de nuevo
(regla dura 7).

La fecha va **al final** y el título delante a propósito: el título es lo que el
usuario escribe primero y lo que puede llevar cualquier palabra, y la fecha es
lo único que hay que reconocer. Al revés habría que adivinar dónde termina.
"""

from __future__ import annotations

import calendar
import re
import sqlite3
from datetime import date, datetime

from core import recordatorios

from . import google

# Lo que se contesta cuando no hay fecha que leer. Es el uso con un ejemplo
# completo: el usuario no tiene que recordar el formato.
SIN_FECHA = (
    "no entendí la fecha. Pruébalo así: "
    "/recordar Trabajo de Historia el 2026-12-12 a las 18:00"
)

# El día y, si viene, la hora. Lo de antes es el título, con o sin «el» delante.
# `\s` inicial y final porque en el chat se escribe con espacios, y el final
# ancla la fecha al cierre del mensaje: una fecha en medio de una frase es un
# título, no una fecha.
_FECHA = re.compile(
    r"(?:^|\s)(?:el\s+)?(\d{4}-\d{2}-\d{2})"
    r"(?:\s+a\s+las\s+(\d{1,2}:\d{2}))?\s*$",
    re.IGNORECASE,
)

# Un recordatorio que ya se entregó o se anuló no está pendiente de nada: no
# sale en la agenda ni en el mes. `avisado` sí: el aviso salió y la entrega sigue
# debiendo.
PENDIENTES = ("pendiente", "avisado")

# A dónde va una entrega cuando el usuario la da por hecha.
ESTADO_ENTREGADO = "entregado"


class SinFecha(recordatorios.FechaInvalida):
    """No se pudo leer una fecha del mensaje. El texto es el que se contesta."""


class SinTitulo(ValueError):
    """Hay fecha pero no hay nada que recordar."""


def interpretar(texto: str) -> tuple[str, str, str | None]:
    """El título, el vencimiento y el aviso, a partir de una línea del chat.

    Devuelve `vence_en` en el formato que guarda la base, y `avisa_en` en `None`
    para que `recordatorios.crear` aplique su margen: el aviso por defecto es una
    decisión de la base y no se duplica acá.
    """
    limpio = (texto or "").strip()
    encontrado = _FECHA.search(limpio)
    if encontrado is None:
        raise SinFecha(SIN_FECHA)
    titulo = limpio[: encontrado.start()].strip()
    if not titulo:
        raise SinTitulo("falta el título")
    cuando = encontrado.group(1)
    if encontrado.group(2):
        cuando += " " + encontrado.group(2)
    try:
        vence = recordatorios.momento(cuando)
    except recordatorios.FechaInvalida as error:
        # El 30 de febrero se lee igual que una fecha que falta: el usuario
        # escribió una fecha y no existe. Se conserva el motivo, que ya dice
        # cuál es el formato bueno, y se unifica el tipo para el llamante.
        raise SinFecha(str(error)) from error
    return titulo, vence.strftime(recordatorios.FORMATO), None


def crear(
    conn: sqlite3.Connection, texto: str, ahora: datetime | None = None
) -> dict:
    """Guarda el recordatorio y devuelve su id, la fila y lo que se contesta.

    La confirmación es el resumen de siempre —con el día de la semana, que es lo
    que corrige una fecha mal dicha— y el `#id` al final, porque es lo que
    después se teclea para marcarlo (`/entregado 3`).

    `google` es lo que contestó el calendario: `None` si no está configurado,
    `"ok"` si se apuntó, o el motivo corto del fallo. Se apunta **después** de
    guardar y nunca levanta, así que la fila ya existe pase lo que pase.
    """
    titulo, vence_en, avisa_en = interpretar(texto)
    ident = recordatorios.crear(
        conn, titulo, "", vence_en, avisa_en, ahora=ahora
    )
    fila = recordatorios.leer(conn, ident)
    return {
        "id": ident,
        "fila": fila,
        "texto": f"{recordatorios.resumen(fila)}\n🆔 #{ident}",
        "google": google.enviar(fila),
    }


def de_la_agenda(
    conn: sqlite3.Connection, dia: date, maximo: int | None = None
) -> list[dict]:
    """Lo que hay que hacer hoy: lo atrasado primero y lo de hoy después.

    «Pendiente» incluye lo que vence hoy a cualquier hora: un recordatorio de las
    18:00 sigue debiendo a las 08:00, que es cuando sale la agenda. Lo que ya se
    entregó o se anuló no aparece: la agenda es trabajo por hacer, no historial.
    """
    filas = [
        fila
        for fila in recordatorios.listar(conn, hasta=dia.isoformat())
        if fila["estado"] in PENDIENTES
    ]
    filas.sort(key=lambda fila: (fila["vence_en"], fila["id"]))
    return filas[:maximo] if maximo else filas


def texto_de_hoy(conn: sqlite3.Connection, dia: date) -> str | None:
    """La agenda del día en texto, o `None` si no hay nada.

    Es la respuesta de `/agenda`. La tarjeta se manda sola a su hora; acá el
    texto alcanza y no gasta una foto para diez palabras.
    """
    filas = de_la_agenda(conn, dia)
    if not filas:
        return None
    cabecera = f"🗓 {recordatorios.DIAS[dia.weekday()]} {dia.day} de {recordatorios.MESES[dia.month - 1]}"
    return "\n".join([cabecera, ""] + [linea(fila) for fila in filas])


def filas_del_mes(
    conn: sqlite3.Connection, anio: int, mes: int, hoy: date | None = None
) -> list[dict]:
    """Las filas pendientes del mes listas para pintar en la vista web."""
    referencia = hoy or recordatorios.ahora().date()
    ultimo = calendar.monthrange(anio, mes)[1]
    crudo = [
        fila
        for fila in recordatorios.listar(
            conn,
            desde=f"{anio:04d}-{mes:02d}-01",
            hasta=f"{anio:04d}-{mes:02d}-{ultimo:02d}",
        )
        if fila["estado"] in PENDIENTES
    ]
    crudo.sort(key=lambda fila: (fila["vence_en"], fila["id"]))
    salida: list[dict] = []
    for fila in crudo:
        cuando = recordatorios.momento(fila["vence_en"])
        dia_item = cuando.date()
        salida.append(
            {
                "id": fila["id"],
                "dia": cuando.day,
                "dia_semana": recordatorios.DIAS[cuando.weekday()],
                "hora": cuando.strftime("%H:%M"),
                "titulo": str(fila["titulo"]),
                "categoria": str(fila.get("categoria") or ""),
                "estado": fila["estado"],
                "es_hoy": dia_item == referencia,
                "atrasado": dia_item < referencia,
            }
        )
    return salida


def texto_del_mes(conn: sqlite3.Connection, anio: int, mes: int) -> str:
    """El mes entero, un día por línea, con la hora y el `#id` de cada cosa.

    Es la vista mensual que el usuario pidió «para visualizar lo que haya
    puesto» (S6), pedida desde el chat. Vacío se dice con una frase y no con una
    cabecera sin filas: un mensaje con sólo «diciembre de 2026» parece cortado.
    """
    nombre = f"{recordatorios.MESES[mes - 1]} de {anio}"
    ultimo = calendar.monthrange(anio, mes)[1]
    filas = [
        fila
        for fila in recordatorios.listar(
            conn, desde=f"{anio:04d}-{mes:02d}-01", hasta=f"{anio:04d}-{mes:02d}-{ultimo:02d}"
        )
        if fila["estado"] in PENDIENTES
    ]
    if not filas:
        return f"No hay nada en {nombre}."
    return "\n".join([nombre, ""] + [linea(fila) for fila in filas])


def linea(fila: dict) -> str:
    """Una fila de la agenda en una línea: día, hora, qué es y su número.

    El día de la semana va porque es lo que se lee al pasar, y el `#id` porque es
    lo que se teclea para marcarlo.
    """
    cuando = recordatorios.momento(fila["vence_en"])
    partes = [
        f"{cuando.day}",
        recordatorios.DIAS[cuando.weekday()],
        cuando.strftime("%H:%M"),
        str(fila["titulo"]),
    ]
    if fila.get("categoria"):
        partes.append(f"· {fila['categoria']}")
    partes.append(f"· #{fila['id']}")
    return " · ".join(partes)


def marcar(
    conn: sqlite3.Connection, ident: int, estado: str
) -> dict | None:
    """Cambia el estado y devuelve la fila, o `None` si ese id no existe.

    `None` y no una excepción: el bot contesta «no existe el 99» y el usuario
    sigue teniendo el chat, que es lo que quiere.
    """
    try:
        fila = recordatorios.leer(conn, ident)
    except LookupError:
        return None
    recordatorios.marcar(conn, ident, estado)
    return fila


def apuntar_aviso(
    conn: sqlite3.Connection, filas: list[dict], message_id: int | None
) -> int:
    """Apunta qué recordatorios viajaron en el mensaje `message_id`.

    `recordatorio_aviso` existe en el esquema desde la ronda de recordatorios
    justo para esto: la reacción del usuario llega con el `message_id` del
    mensaje y, sin esta fila, no hay forma de saber qué se reaccionó. Se apunta
    lo que la tarjeta mostró —las filas que se dibujaron, no todas las del día—
    porque marcar lo que el usuario no vio sería adivinar.
    """
    if not message_id:
        return 0
    marca = recordatorios.ahora().strftime(recordatorios.AHORA)
    apuntados = 0
    with conn:
        for fila in filas:
            conn.execute(
                """
                INSERT INTO recordatorio_aviso
                    (recordatorio_id, message_id, enviado_at)
                VALUES (?, ?, ?)
                """,
                (fila["id"], int(message_id), marca),
            )
            apuntados += 1
    return apuntados


def marcar_por_mensaje(
    conn: sqlite3.Connection, message_id
) -> list[dict]:
    """Marca entregado lo que viajó en ese mensaje y seguía pendiente.

    Devuelve lo que se marcó, para que la respuesta del bot pueda decir qué.
    Lo que ya estaba entregado o anulado no se toca: repetir la reacción no
    cambia nada, y eso es lo que hace que Telegram pueda entregarla dos veces.
    """
    if not message_id:
        return []
    filas = [
        dict(fila)
        for fila in conn.execute(
            """
            SELECT r.* FROM recordatorio r
              JOIN recordatorio_aviso a ON a.recordatorio_id = r.id
             WHERE a.message_id = ? AND r.estado IN ('pendiente', 'avisado')
             GROUP BY r.id
             ORDER BY r.vence_en, r.id
            """,
            (int(message_id),),
        )
    ]
    for fila in filas:
        recordatorios.marcar(conn, fila["id"], ESTADO_ENTREGADO)
    return filas
