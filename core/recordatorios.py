"""Recordatorios: una entrega o una cita, con dos fechas.

Un recordatorio no es una nota: tiene un momento en el que vence y otro en el que
empieza a avisar. La diferencia es lo que permite decir «entregá el 12» y
«avisame el 9» sin que el aviso llegue el mismo día del vencimiento
(`odd/tasks/recordatorios.md`, S2).

La hora se guarda en **hora local del sistema**, sin zona explícita, porque el
asistente corre en la máquina del usuario y todos los avisos se comparan contra
`datetime.now()`. Guardar UTC y convertir en cada lectura agregaría una
conversión que nadie configuró y un error de dos horas que nadie vería hasta que
un aviso llegara tarde.

La fecha se valida al guardar: el usuario creía que el 7 de diciembre de 2026 era
sábado y es lunes (S6). Una fecha imposible aceptada es peor que un error en el
momento de decirla, y por eso `momento` levanta `FechaInvalida` en vez de
adivinar.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# Formato en que se guarda y se compara: hasta el minuto. Los segundos no
# aportan a un recordatorio y hacen que dos marcas del mismo minuto no
# coincidan al comparar cadenas.
FORMATO = "%Y-%m-%d %H:%M"

# Formato de la marca de creación, que sí lleva segundos porque ordena.
AHORA = "%Y-%m-%d %H:%M:%S"

DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")

# Los meses en castellano y en minúscula: es como se lee un mes en una frase
# («en diciembre de 2026») y como ya los dibuja la tarjeta de la agenda.
MESES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)

ESTADOS = ("pendiente", "avisado", "entregado", "anulado")

# Cuánto margen tiene por defecto un aviso: tres días antes del vencimiento, a
# las nueve de la mañana. Es lo que el usuario pidió para una entrega de clase
# —margen para hacer el trabajo— y se puede pisar pasando `avisa_en`.
MARGEN = timedelta(days=3)
HORA_DE_AVISO = "09:00"


# La zona del usuario, fija: España/Madrid. No la del sistema, porque el sistema
# puede estar en UTC —o cambiar— y entonces el aviso de las 9 se movería dos
# horas sin que nadie lo haya pedido. `zoneinfo` aplica el horario de verano solo:
# +1 en invierno, +2 en verano, así que el aviso tampoco se corre en marzo ni en
# octubre.
ZONA = ZoneInfo("Europe/Madrid")


class FechaInvalida(ValueError):
    """La fecha escrita no existe como día, o no se entiende."""


def momento(texto) -> datetime:
    """Convierte lo que escribió el usuario en un `datetime` de hora de Madrid.

    Acepta `AAAA-MM-DD`, `AAAA-MM-DD HH:MM` y el ISO con `T`. Una fecha sin hora
    es el final de ese día (23:59): «entrego el 12» significa el 12, no la
    madrugada del 12.
    """
    limpio = (texto or "").strip().replace("T", " ")
    if not limpio:
        raise FechaInvalida("No dijiste ninguna fecha.")

    for formato, relleno in (
        (FORMATO, ""),
        ("%Y-%m-%d", " 23:59"),
    ):
        try:
            return datetime.strptime(limpio + relleno, FORMATO)
        except ValueError:
            continue

    # `strptime` ya rechaza el 30 de febrero, así que llegar acá significa que
    # el formato no se entiende, no que el día no exista.
    raise FechaInvalida(f"No entiendo la fecha «{texto}». Pruébalo así: 2026-12-12.")


def dia_de(texto) -> str:
    """El día de la semana, en castellano. Es lo que corrige un error de fecha."""
    return DIAS[momento(texto).weekday()]


def _reloj() -> datetime:
    return datetime.now(ZONA).replace(tzinfo=None)


def ahora() -> datetime:
    """La hora de Madrid, sin `tzinfo`: es la que se guarda y con la que se compara.

    Sin zona en el valor guardado a propósito: comparar cadenas de texto ordena
    fechas y el `WHERE avisa_en <= ?` no saca filas de más. La zona vive acá, en
    un solo sitio, para que cambiar de país sea cambiar una línea.
    """
    return _reloj()


def en_madrid(marca_utc: datetime) -> datetime:
    """Pasa un instante UTC a la hora de Madrid, con el cambio de hora aplicado.

    Sirve cuando la marca viene de fuera —de un log, de la base, de un update de
    Telegram en UTC— y no se quiere comparar peras con manzanas.
    """
    return marca_utc.replace(tzinfo=timezone.utc).astimezone(ZONA).replace(tzinfo=None)


def _texto(marca: datetime) -> str:
    return marca.strftime(FORMATO)


def crear(
    conn: sqlite3.Connection,
    titulo: str,
    categoria: str = "",
    vence_en: str = "",
    avisa_en: str | None = None,
    repite: bool = True,
    ahora: datetime | None = None,
) -> int:
    """Guarda un recordatorio y devuelve su id.

    `avisa_en` vacío no significa «sin aviso»: significa el margen por defecto.
    Un aviso que caería en el pasado se adelanta a `ahora`, porque un
    recordatorio nacido tarde tiene que avisar igual (S6).
    """
    titulo = (titulo or "").strip()
    if not titulo:
        raise ValueError("Un recordatorio necesita un título.")

    vence = momento(vence_en)
    cuando_ahora = ahora if ahora is not None else _reloj()

    if avisa_en in (None, ""):
        avisa = datetime.combine(
            vence.date() - MARGEN, datetime.strptime(HORA_DE_AVISO, "%H:%M").time()
        )
    else:
        avisa = momento(avisa_en)

    if avisa < cuando_ahora:
        avisa = cuando_ahora

    with conn:
        cursor = conn.execute(
            """
            INSERT INTO recordatorio
                (titulo, categoria, vence_en, avisa_en, repite, estado, creado_at)
            VALUES (?, ?, ?, ?, ?, 'pendiente', ?)
            """,
            (
                titulo,
                (categoria or "").strip(),
                _texto(vence),
                _texto(avisa),
                1 if repite else 0,
                cuando_ahora.strftime(AHORA),
            ),
        )
    return int(cursor.lastrowid)


def leer(conn: sqlite3.Connection, ident: int) -> dict:
    """Una fila por id. Revienta si no existe: el llamante ya la tenía."""
    fila = conn.execute("SELECT * FROM recordatorio WHERE id = ?", (ident,)).fetchone()
    if fila is None:
        raise LookupError(f"No existe el recordatorio {ident}.")
    return dict(fila)


def listar(
    conn: sqlite3.Connection,
    categoria: str | None = None,
    estado: str | None = None,
    desde: str | None = None,
    hasta: str | None = None,
) -> list[dict]:
    """Los recordatorios que cumplen los filtros, del que vence antes al después.

    Así se contesta «dime todas las fechas de entrega de los trabajos» sin leer
    ningún calendario: es una consulta a lo que el usuario ya dijo (S5).
    """
    condiciones: list[str] = []
    valores: list[object] = []

    if categoria:
        condiciones.append("categoria = ?")
        valores.append(categoria)
    if estado:
        condiciones.append("estado = ?")
        valores.append(estado)
    if desde:
        condiciones.append("vence_en >= ?")
        valores.append(_texto(momento(desde)))
    if hasta:
        condiciones.append("vence_en <= ?")
        valores.append(_texto(momento(hasta)))

    donde = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
    filas = conn.execute(
        f"SELECT * FROM recordatorio {donde} ORDER BY vence_en, id", valores
    ).fetchall()
    return [dict(fila) for fila in filas]


def marcar(conn: sqlite3.Connection, ident: int, estado: str) -> bool:
    """Cambia el estado de uno solo. Un estado inventado no se guarda."""
    if estado not in ESTADOS:
        raise ValueError(
            f"«{estado}» no es un estado. Los que hay: {', '.join(ESTADOS)}."
        )
    with conn:
        cursor = conn.execute(
            "UPDATE recordatorio SET estado = ? WHERE id = ?", (estado, ident)
        )
    return cursor.rowcount > 0


def resumen(fila: dict) -> str:
    """Una línea corta con lo que hay que confirmar antes de guardar (S1, S4).

    Dice el día de la semana a propósito: es lo que hace evidente una fecha mal
    dicha antes de que el recordatorio exista.
    """
    vence = momento(fila["vence_en"])
    partes = [f"📌 {fila['titulo']}"]
    if fila.get("categoria"):
        partes.append(f"· {fila['categoria']}")
    linea = " ".join(partes)
    return (
        f"{linea}\n"
        f"🗓 Vence el {DIAS[vence.weekday()]} {vence.day}/{vence.month} "
        f"a las {vence.strftime('%H:%M')}\n"
        f"⏰ Te aviso desde el {momento(fila['avisa_en']).strftime('%d/%m')}"
        f"{', cada día' if fila.get('repite') else ''}"
    )
