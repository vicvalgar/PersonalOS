"""`/gasto` y `/debe` por Telegram: registrar y confirmar, nada más (S8).

S8: «Para Finance: registrar gastos por Telegram, con respuestas limitadas a
confirmaciones mínimas. Saldos, historiales y detalles se quedan en la web hasta
que se apruebe expresamente su exposición por el bot.»

Dos comandos, los dos de escritura:

  - `/gasto <importe> [categoría] [nota]` registra un gasto en una cuenta.
  - `/debe <persona> <importe> [concepto]` apunta que alguien te debe dinero
    (S12: una deuda personal es un préstamo, no un gasto compartido).

Este archivo es el adaptador del módulo, no el módulo: sabe leer esos dos
mensajes y llamar a `service.py`. No conoce HTTP, ni tokens, ni la API de
Telegram, ni el bucle del bot, así que se prueba con una conexión en memoria y un
string. El bucle vive en `core/telegram.py` y Finance sólo **declara** sus dos
comandos con `comandos()`: el bot los junta con los de los demás módulos (ADR
003: nada de imports cruzados entre módulos, y el bot no depende de ninguno).

Sin LLM: separar un importe de una categoría es un `split` (regla dura 7).

Dos reglas que no son obvias y están aquí a propósito:

  - **La categoría no se crea ni se ignora.** Si el nombre no coincide con
    ninguna categoría de gasto, se responde el error y no se registra nada. Crear
    categorías al vuelo llenaría la tabla de erratas, y tragárselas en silencio
    dejaría gastos sin clasificar que el usuario cree clasificados.
  - **La cuenta no se adivina.** Con una sola cuenta se usa; con varias, se lee
    `VICTORIA_FINANCE_CUENTA`. Si no se puede decidir, no se registra: un gasto
    en la cuenta equivocada falsea dos saldos y hay que buscarlo a mano.
"""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import date

from core.money import ErrorDinero, a_centimos, formatear
from core.telegram import Comando

from . import service
from .service import ErrorFinanzas

__all__ = [
    "COMANDO",
    "USO",
    "COMANDO_DEBE",
    "USO_DEBE",
    "VARIABLE_CUENTA",
    "DESCRIPCION_GASTO",
    "DESCRIPCION_DEBE",
    "Orden",
    "Debe",
    "es_gasto",
    "es_debe",
    "reclama_telegram",
    "clasificar_telegram",
    "parsear",
    "parsear_debe",
    "manejar",
    "manejar_debe",
    "comandos",
]

COMANDO = "/gasto"
USO = "uso: /gasto <importe> [categoría] [nota]"
COMANDO_DEBE = "/debe"
USO_DEBE = "uso: /debe <persona> <importe> [concepto]"
VARIABLE_CUENTA = "VICTORIA_FINANCE_CUENTA"

# Lo que se cuenta de cada comando en `/ayuda` y en el menú del bot. No repite la
# sintaxis: para eso está `USO`, que se contesta cuando falta un dato.
DESCRIPCION_GASTO = "registra un gasto con importe, categoría y nota"
DESCRIPCION_DEBE = "apunta que alguien te debe dinero"

# Cuántas palabras puede ocupar como mucho el nombre de la categoría al partirlo
# de la nota. No hay límite real: se prueban todas las palabras disponibles.
_ESPACIOS = re.compile(r"\s+")


@dataclass(frozen=True)
class Orden:
    """Lo que dice el mensaje, ya separado. `resto` es categoría + nota."""

    importe: str
    resto: tuple[str, ...] = ()


def _normalizar(texto: str) -> str:
    """Minúsculas, sin acentos y con espacios colapsados.

    Se escribe aquí en vez de reutilizar `modules.capture` porque ADR 003
    prohíbe los imports cruzados entre módulos. Son cuatro líneas.
    """
    sin_acentos = "".join(
        letra
        for letra in unicodedata.normalize("NFD", texto.lower())
        if unicodedata.category(letra) != "Mn"
    )
    return _ESPACIOS.sub(" ", sin_acentos).strip()


def es_gasto(texto: str) -> bool:
    """True si el mensaje abre con `/gasto` y límite de palabra.

    Sin el límite, «/gastos» se leería como un gasto y el bot registraría un
    importe que nadie escribió para eso. Es la misma regla que usa la captura.
    """
    limpio = (texto or "").strip().lower()
    return limpio == COMANDO or limpio.startswith(COMANDO + " ")


def parsear(texto: str) -> Orden:
    """Lee `/gasto <importe> [categoría] [nota]`.

    No consulta la base: devuelve el importe tal cual llegó (la conversión la
    hace el servicio con `core.money.a_centimos`) y las palabras que quedan, que
    `manejar` parte en categoría y nota.
    """
    if not es_gasto(texto):
        raise ErrorFinanzas(USO)
    palabras = (texto or "").strip()[len(COMANDO):].split()
    if not palabras:
        raise ErrorFinanzas(USO)
    return Orden(importe=palabras[0], resto=tuple(palabras[1:]))


@dataclass(frozen=True)
class Debe:
    """Lo que dice un `/debe`, ya separado. `concepto` es texto libre."""

    persona: str
    importe: str
    concepto: str = ""


def es_debe(texto: str) -> bool:
    """True si el mensaje abre con `/debe` y límite de palabra.

    Misma regla que `es_gasto`: sin el límite, «/debes» se leería como una deuda
    y el bot apuntaría un importe que nadie escribió para eso.
    """
    limpio = (texto or "").strip().lower()
    return limpio == COMANDO_DEBE or limpio.startswith(COMANDO_DEBE + " ")


def parsear_debe(texto: str) -> Debe:
    """Lee `/debe <persona> <importe> [concepto libre...]`.

    La persona es la primera palabra y el importe la segunda, tal como dice la
    sintaxis. El resto es concepto y puede estar vacío. No consulta la base: la
    conversión del importe la hace el servicio con `core.money.a_centimos`.
    """
    if not es_debe(texto):
        raise ErrorFinanzas(USO_DEBE)
    palabras = (texto or "").strip()[len(COMANDO_DEBE):].split()
    if len(palabras) < 2:
        raise ErrorFinanzas(USO_DEBE)
    return Debe(
        persona=palabras[0],
        importe=palabras[1],
        concepto=" ".join(palabras[2:]),
    )


def _cuenta(conn, entorno) -> service.Cuenta:
    """La cuenta donde va el gasto. Nunca una por defecto en silencio."""
    disponibles = service.cuentas(conn)
    if not disponibles:
        raise ErrorFinanzas(
            "no hay ninguna cuenta en Finance: creala en la web antes de usar /gasto"
        )
    if len(disponibles) == 1:
        return disponibles[0]

    nombre = (entorno.get(VARIABLE_CUENTA) or "").strip()
    if not nombre:
        raise ErrorFinanzas(
            f"hay {len(disponibles)} cuentas: decime cuál con {VARIABLE_CUENTA}"
        )
    buscado = _normalizar(nombre)
    for cuenta in disponibles:
        if _normalizar(cuenta.nombre) == buscado:
            return cuenta
    raise ErrorFinanzas(f"no existe ninguna cuenta llamada «{nombre}»")


def _categoria(conn, palabras: tuple[str, ...]) -> tuple[str | None, str, str]:
    """Separa categoría y nota. Devuelve (id, nombre, nota).

    La categoría son las palabras iniciales que coinciden con una categoría de
    gasto existente, y se prueba de la más larga a la más corta para que «Comida
    fuera» no se lea como «Comida» + nota «fuera».

    Sin palabras no hay categoría ni nota. Con palabras que no coinciden con
    ninguna categoría, es un error: no se crea la categoría ni se registra el
    gasto sin ella.
    """
    if not palabras:
        return None, "", ""

    disponibles = service.categorias(conn, tipo="gasto")
    for cuantas in range(len(palabras), 0, -1):
        intento = _normalizar(" ".join(palabras[:cuantas]))
        for categoria in disponibles:
            if _normalizar(categoria.nombre) == intento:
                return categoria.id, categoria.nombre, " ".join(palabras[cuantas:])

    raise ErrorFinanzas(f"no existe la categoría «{palabras[0]}». Se crea en la web")


def manejar(
    conn, texto: str, update_id: int | None = None, entorno=None
) -> str | None:
    """Registra el gasto y devuelve la confirmación para el chat.

    Devuelve `None` si el mensaje no es un `/gasto`: el bot lo manda a captura.
    Nunca devuelve un saldo, un total ni una lista de cuentas (S8).

    `update_id` es la clave de idempotencia: Telegram entrega *al menos una vez*,
    así que el mismo update dos veces tiene que registrar un solo gasto. Va como
    `tg:<update_id>` en `clave`, que es UNIQUE en la tabla.
    """
    if not es_gasto(texto):
        return None

    entorno = os.environ if entorno is None else entorno
    try:
        orden = parsear(texto)
        centimos = a_centimos(orden.importe)
        cuenta = _cuenta(conn, entorno)
        categoria_id, categoria, nota = _categoria(conn, orden.resto)
        registrado = service.registrar(
            conn,
            cuenta_id=cuenta.id,
            fecha=date.today().isoformat(),
            tipo="gasto",
            importe=orden.importe,
            categoria_id=categoria_id,
            nota=nota,
            clave=None if update_id is None else f"tg:{update_id}",
        )
    except (ErrorFinanzas, ErrorDinero) as error:
        # El mensaje de dominio ya está escrito para leerse: va tal cual.
        return str(error)

    if not registrado:
        return "ya estaba registrado"

    confirmacion = f"registrado: {formatear(centimos, cuenta.moneda)}"
    return f"{confirmacion} — {categoria}" if categoria else confirmacion


def manejar_debe(conn, texto: str, update_id: int | None = None) -> str | None:
    """Apunta la deuda y devuelve la confirmación para el chat.

    Devuelve `None` si el mensaje no es un `/debe`: el bot lo manda a captura.
    Nunca devuelve un total, una lista de deudores ni ningún agregado (S8).

    Una deuda personal no lleva cuenta ni moneda en el mensaje: es un préstamo
    entre dos personas y se apunta en la moneda por defecto del servicio. La
    idempotencia va por `clave`, igual que en `/gasto`: Telegram entrega *al
    menos una vez* y el mismo update dos veces apunta una sola deuda.
    """
    if not es_debe(texto):
        return None

    try:
        orden = parsear_debe(texto)
        centimos = a_centimos(orden.importe)
        apuntada = service.crear_deuda(
            conn,
            orden.persona,
            orden.concepto,
            orden.importe,
            clave=None if update_id is None else f"tg:{update_id}",
        )
    except (ErrorFinanzas, ErrorDinero) as error:
        # El mensaje de dominio ya está escrito para leerse: va tal cual.
        return str(error)

    if apuntada is None:
        return "ya estaba apuntado"

    confirmacion = f"apuntado: {orden.persona} te debe {formatear(centimos)}"
    return f"{confirmacion} — {orden.concepto}" if orden.concepto else confirmacion


def reclama_telegram(texto: str) -> bool:
    """Si el mensaje es de Finance: `/gasto` y `/debe`, sus dos comandos.

    Es lo que el bot le preguntaba al core antes de que el reparto se declarara;
    ahora lo dice el módulo, en el orden del registro.
    """
    return es_gasto(texto) or es_debe(texto)


def clasificar_telegram(texto: str) -> str | None:
    """Qué es un mensaje de Finance, en el vocabulario de la bandeja.

    Un `/gasto` es un gasto y un `/debe` es una deuda: son los dos únicos
    contenidos que este módulo atiende. Cualquier otra cosa devuelve `None`, que
    deja en pie la deducción de respaldo del bot: Finance no opina sobre lo que
    no es suyo.
    """
    if es_gasto(texto):
        return "gasto"
    if es_debe(texto):
        return "deuda"
    return None


def comandos(conexion) -> tuple[Comando, ...]:
    """Lo que Finance le declara al bot: `/gasto` y `/debe`, con su ayuda.

    `conexion` es un gestor de contexto que entrega una conexión, no una
    conexión: el bot abre una por comando, igual que el shell abre una por
    consulta (SQLite no cruza hilos). El módulo resuelve esa forma en
    `Finance._conexion`; acá sólo se usa.

    El parseo, la voz y las reglas son los de siempre: esto no reimplementa
    nada, sólo le dice al bot cómo se llaman los dos comandos.
    """

    def gasto(texto: str, update_id: int | None = None) -> str | None:
        with conexion() as conn:
            return manejar(conn, texto, update_id=update_id)

    def debe(texto: str, update_id: int | None = None) -> str | None:
        with conexion() as conn:
            return manejar_debe(conn, texto, update_id=update_id)

    return (
        Comando(
            nombre="gasto", descripcion=DESCRIPCION_GASTO, manejar=gasto,
            clasificar=clasificar_telegram,
        ),
        Comando(
            nombre="debe", descripcion=DESCRIPCION_DEBE, manejar=debe,
            clasificar=clasificar_telegram,
        ),
    )
