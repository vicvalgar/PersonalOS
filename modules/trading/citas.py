"""La auditoría de citas: qué frases entrecomilladas del texto **no aparecen** en los informes.

`verificacion.py` audita cifras. En la corrida real de NVDA marcó cuatro cifras y
las cuatro eran falsas alarmas, y mientras tanto el oso escribió:

    «el sentimiento minorista… incluye un mensaje bajista explícito
     («let the flush begin»)»

El informe de sentimiento tenía **cero mensajes y un 403**. La cita es una
atribución a una fuente que no dijo nada, y la auditoría de cifras la dejó pasar
porque no tiene ningún dígito. Es la peor invención de este proyecto: no una
cifra equivocada, sino una frase puesta en boca de quien no la dijo.

Esta capa hace lo mismo que la de cifras, con frases en vez de números: cada
fragmento entrecomillado se contrasta contra los informes y se dice cuáles
aparecen y cuáles no.

**La afirmación es «no aparece en los informes», nunca «es falsa».** Este módulo
no sabe si alguien dijo algo en StockTwits ni qué escribió un analista: sabe si
la frase está en el material que se le dio al modelo. Por eso el campo se llama
`sin_respaldo` y no hay ninguna `falsa` ni `inventada` en la salida. Una cita sin
respaldo puede ser auténtica y aun así no estar sostenida por los informes, y esa
es exactamente la distinción que hay que poder mostrar.

**Las cinco marcas que se leen, y por qué esas cinco.** Son las que aparecen en
los textos reales: la española del original, la tipográfica que mete el
corrector, la recta del teclado y las dos simples. Ninguna es decorativa: si
falta una, la cita pasa sin auditar, que es justo el fallo que esto viene a
cerrar.

  ==========================  =====  ======  ================================
  `marca`                     abre   cierra  por qué está
  ==========================  =====  ======  ================================
  `comillas_angulares`        «      »       la española de la RAE, y la que
                                              usó el oso en la corrida real
  `comillas_inglesas`         “      ”       la tipográfica doble del corrector
                                              y del propio modelo
  `comillas_rectas`           "      "       la del teclado, la de los prompts
                                              y la de los informes en JSON
  `comillas_simples`          ‘      ’       la tipográfica simple, para citar
                                              dentro de una cita
  `comillas_simples_rectas`   '      '       la del teclado; es la difícil,
                                              porque comparte carácter con el
                                              apóstrofo de «don't»
  ==========================  =====  ======  ================================

**El apóstrofo no abre nada.** `'` y `’` son a la vez comilla y apóstrofo, y en
un texto en inglés hay apóstrofos en cada línea. Una comilla recta abre una cita
sólo si no lleva una letra pegada por delante, y cierra sólo si no lleva una
letra pegada por detrás: en «don't y can't» no hay ninguna cita, y en «'don't
stop'» hay una que contiene el apóstrofo. Sin esa regla, el auditor inventaría
citas al emparejar apóstrofos, que es exactamente lo que no puede hacer.

**Una cita dentro de otra se lee entera desde la de fuera.** En «dijo «el
analista escribió “no hay cambio”»» hay una cita, no dos: se toma la apertura
más cercana y se cierra en su pareja, de modo que lo de dentro queda dentro. Es
lo que se quiere, porque lo que se contrasta es la atribución completa.

**Normalización antes de comparar**, y sólo esta: mayúsculas, tildes, espacios y
las propias marcas de cita.

  - Mayúsculas: `casefold()`, así que «El Cierre» y «el cierre» son lo mismo.
  - Tildes: se descompone en NFKD y se quitan los diacríticos, así que
    «inflación» e «inflacion» son la misma palabra (y «año» y «ano» también).
  - Espacios: cualquier racha de espacios, tabuladores o saltos de línea es un
    espacio.
  - Marcas de cita: se quitan todas, así que una cita escrita con `«»` y la
    misma escrita con `"` son la misma cita.
  - La puntuación de los extremos tampoco cuenta: el que cita arrastra el punto
    de su propia frase, y «…terminó.» y «…terminó» son la misma cita. Los
    guiones **no** se quitan, porque un menos delante de una cifra cambia lo que
    se dijo.

Nada más se normaliza. En particular **no** se comparan palabras sueltas ni se
busca por parecido: una cita está en el informe o no está.

**`minimo` existe porque las citas cortas se respaldan solas.** «sí», «no» y «el»
aparecen en cualquier informe por casualidad, y contarlas como respaldadas
inflaría el resultado a favor del texto auditado. Un fragmento de menos de
`minimo` caracteres **no se audita**, y se cuenta aparte en `omitidas`: el lector
tiene que saber que se saltó, no que pasó. Doce es el valor por defecto porque es
donde una frase empieza a tener palabras propias.

**Lo que se compara es el texto, no el sentido.** Si el informe dice «no hay
cambio de guía» y el debate cita «hay cambio de guía», la cita aparece en el
informe y sale respaldada. Esta capa no lee negaciones, igual que la de cifras no
sabe si un número es verdad.

**Nunca lanza.** Una entrada mala devuelve la forma de siempre con un `error` en
español y la auditoría vacía. Unos informes vacíos no son una excepción: no hay
contra qué contrastar, así que ninguna cita tiene respaldo y el `error` lo dice.

Sin LLM, por la misma razón que en `verificacion.py`: un modelo auditando a otro
modelo no es una auditoría. Sin dependencias nuevas y sin imports cruzados entre
módulos (ADR 003): sólo la biblioteca estándar. El aplanado de los informes y el
contexto se **reutilizan** de `verificacion` a propósito: `donde` y `contexto`
tienen que significar lo mismo en las dos auditorías, y duplicarlos sería dos
formas de leer el mismo informe que se separan con el tiempo.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping

from .verificacion import _contexto, _informes

__all__ = ["citas", "verificar_citas", "MARCAS", "MINIMO"]

# Doce caracteres: por debajo de eso una cita se respalda sola con cualquier
# informe. Ver el docstring del módulo.
MINIMO = 12

# Marca -> (apertura, cierre). El orden no decide nada: en cada paso se toma la
# apertura más cercana de todas.
MARCAS: dict[str, tuple[str, str]] = {
    "comillas_angulares": ("«", "»"),
    "comillas_inglesas": ("“", "”"),
    "comillas_simples": ("‘", "’"),
    "comillas_rectas": ('"', '"'),
    "comillas_simples_rectas": ("'", "'"),
}

# Las que comparten carácter con el apóstrofo. Se distinguen por el vecino: ver
# `_abre_en` y `_cierra_en`.
_APERTURA_AMBIGUA = frozenset({"comillas_rectas", "comillas_simples_rectas"})
_CIERRE_AMBIGUO = frozenset({"comillas_simples", "comillas_simples_rectas"})

# Todo lo que es una marca de cita y no forma parte de lo que se compara.
_COMILLAS = "«»“”\"'‘’"

# La puntuación que el que cita arrastra de su propia frase. Los guiones no
# están: un menos delante de una cifra cambia lo que se dijo.
_PUNTUACION = ".,;:!?…"


# --- La forma de la salida ---------------------------------------------------


def _vacio() -> dict:
    """La forma que devuelve `verificar_citas()`, siempre la misma. Nunca lanza."""
    return {"citas": [], "total": 0, "sin_respaldo": 0, "omitidas": 0, "error": ""}


def _fallo(salida: dict, error: str) -> dict:
    """El único sitio que escribe `error`: así no hay dos formatos de fallo."""
    salida["error"] = error
    return salida


# --- Las comillas ------------------------------------------------------------


def _abre_en(texto: str, pos: int, marca: str) -> bool:
    """Si la marca en `pos` abre una cita y no es un apóstrofo.

    En «don't» el apóstrofo lleva una letra pegada por delante; una cita recta
    no. En «'don't stop'» la de apertura está al principio y sí abre.
    """
    if marca not in _APERTURA_AMBIGUA:
        return True
    return pos == 0 or not texto[pos - 1].isalnum()


def _cierra_en(texto: str, pos: int, marca: str) -> bool:
    """Si la marca en `pos` cierra una cita y no es un apóstrofo.

    El apóstrofo lleva una letra pegada por detrás («don't»); el cierre de una
    cita, no.
    """
    if marca not in _CIERRE_AMBIGUO:
        return True
    return pos + 1 >= len(texto) or not texto[pos + 1].isalnum()


def _apertura(texto: str, desde: int, marca: str, abre: str) -> int:
    """La posición de la primera apertura válida desde `desde`, o -1."""
    pos = texto.find(abre, desde)
    while pos >= 0:
        if _abre_en(texto, pos, marca):
            return pos
        pos = texto.find(abre, pos + 1)
    return -1


def _cierre(texto: str, desde: int, marca: str, cierra: str) -> int:
    """La posición del primer cierre válido desde `desde`, o -1."""
    pos = texto.find(cierra, desde)
    while pos >= 0:
        if _cierra_en(texto, pos, marca):
            return pos
        pos = texto.find(cierra, pos + 1)
    return -1


def citas(texto: str) -> list[dict]:
    """Cada fragmento entrecomillado del texto, con su marca y su contexto.

    Devuelve `[{"texto", "marca", "contexto"}]`, en el orden en que aparecen.
    `texto` es lo de dentro de las comillas, sin las comillas y sin los espacios
    de los extremos; `marca` es la clave de `MARCAS` que las abrió; `contexto`
    son las palabras de alrededor, con la cita y sus comillas dentro.

    Se leen las cinco marcas de `MARCAS` (ver el docstring del módulo). Una
    apertura sin cierre no es una cita y no se inventa una: se descarta. Una cita
    dentro de otra se lee entera desde la de fuera.

    Nunca lanza: lo que no es texto devuelve una lista vacía.
    """
    if not isinstance(texto, str) or not texto:
        return []

    salida: list[dict] = []
    desde = 0
    while desde < len(texto):
        # La apertura más cercana de todas las marcas: así lo que está dentro de
        # una cita no se parte en dos.
        elegida: tuple[int, str, str, str] | None = None
        for marca, (abre, cierra) in MARCAS.items():
            pos = _apertura(texto, desde, marca, abre)
            if pos < 0:
                continue
            if elegida is None or pos < elegida[0]:
                elegida = (pos, marca, abre, cierra)
        if elegida is None:
            break

        pos, marca, abre, cierra = elegida
        fin_cierre = _cierre(texto, pos + len(abre), marca, cierra)
        if fin_cierre < 0:
            # Sin cierre no hay cita. Se sigue buscando después de esta apertura,
            # por si más adelante hay otra completa.
            desde = pos + len(abre)
            continue

        fin = fin_cierre + len(cierra)
        contenido = texto[pos + len(abre):fin_cierre].strip()
        if contenido:
            salida.append(
                {
                    "texto": contenido,
                    "marca": marca,
                    "contexto": _contexto(texto, pos, fin),
                }
            )
        desde = fin
    return salida


# --- La comparación ----------------------------------------------------------


def _normalizar(texto: str) -> str:
    """El texto comparable: sin tildes, sin mayúsculas, sin comillas, sin
    espacios de más.

    Se descompone en NFKD y se quitan los diacríticos, así que «inflación» e
    «inflacion» son la misma palabra. Es lo que se quiere para comparar una
    cita: la tilde que se comió el modelo no cambia lo que se dijo.
    """
    descompuesto = unicodedata.normalize("NFKD", texto)
    sin_tildes = "".join(c for c in descompuesto if not unicodedata.combining(c))
    for marca in _COMILLAS:
        sin_tildes = sin_tildes.replace(marca, "")
    return re.sub(r"\s+", " ", sin_tildes).casefold().strip()


def _sin_puntuacion(texto: str) -> str:
    """La cita sin la puntuación de sus extremos.

    El que cita arrastra el punto de su propia frase: «…terminó.» y «…terminó»
    son la misma cita. Los guiones no se quitan (ver el docstring del módulo).
    """
    return texto.strip().strip(_PUNTUACION).strip()


def _contiene(pajar: str, aguja: str) -> bool:
    """Si la cita aparece entera en el informe, y como palabras.

    Se exige que no esté pegada a una letra por ninguno de los dos lados: «el
    alza» no está en «el alzamiento». Sin esa condición una cita corta se
    respaldaría con media palabra.
    """
    patron = re.escape(aguja)
    if aguja[:1].isalnum():
        patron = r"(?<!\w)" + patron
    if aguja[-1:].isalnum():
        patron = patron + r"(?!\w)"
    return re.search(patron, pajar) is not None


def _validar_minimo(minimo: object) -> str:
    """`minimo` tiene que ser un entero no negativo.

    Un booleano es un entero en Python (`True == 1`), así que se rechaza aparte:
    `minimo=True` no es una decisión, es un error de quien llama.
    """
    if isinstance(minimo, bool) or not isinstance(minimo, int):
        return (
            f"'minimo' tiene que ser un entero, y llegó {type(minimo).__name__}: "
            "no se audita nada"
        )
    if minimo < 0:
        return f"'minimo' no puede ser negativo, y llegó {minimo}: no se audita nada"
    return ""


def verificar_citas(texto: str, informes: dict, *, minimo: int = MINIMO) -> dict:
    """Qué citas del texto **no aparecen** en los informes.

    Devuelve `{"citas", "total", "sin_respaldo", "omitidas", "error"}`, donde
    cada cita es `{"texto", "respaldada", "donde"}` y `donde` es la clave del
    informe que la contiene (`"tecnico"`, `"sentimiento"`, …), `""` si no está en
    ninguno, o las claves separadas por coma si está en más de uno.

    `total` cuenta las citas **auditadas**, que son exactamente las que están en
    `citas`. `omitidas` cuenta las que **no se auditaron**: las más cortas que
    `minimo` y las que no dejan ninguna palabra que comparar. Se cuentan aparte a
    propósito —el lector tiene que saber que se saltaron, no que pasaron—, así
    que `len(citas(texto)) == total + omitidas`.

    `informes` es un `dict` con una entrada por analista; cada valor puede ser un
    `str` (se usa tal cual) o un `dict` (se aplana legible), igual que en
    `debate()` y en `verificar()`.

    `minimo` es la longitud a partir de la cual una cita se audita, por defecto
    doce caracteres (`MINIMO`).

    `respaldada` quiere decir «esta frase está en los informes», **no** «esta
    frase es auténtica». Una cita sin respaldo puede ser real y aun así no estar
    sostenida por el material que se le dio al modelo.

    Nunca lanza. Un texto vacío no tiene citas y no es un error. Unos informes
    vacíos no tienen contra qué contrastar: ninguna cita queda respaldada y el
    `error` lo dice.
    """
    salida = _vacio()
    try:
        if not isinstance(texto, str):
            return _fallo(
                salida,
                f"'texto' tiene que ser un texto, y llegó {type(texto).__name__}: "
                "no se audita nada",
            )
        if not isinstance(informes, Mapping):
            return _fallo(
                salida,
                f"'informes' tiene que ser un diccionario, y llegó "
                f"{type(informes).__name__}: no hay contra qué contrastar",
            )
        motivo = _validar_minimo(minimo)
        if motivo:
            return _fallo(salida, motivo)

        planos = _informes(informes)
        # El texto de cada informe se normaliza una vez, no una vez por cita.
        normalizados = {
            clave: _normalizar(plano) for clave, plano in planos.items()
        }

        auditadas: list[dict] = []
        omitidas = 0
        for cita in citas(texto):
            aguja = _sin_puntuacion(_normalizar(cita["texto"]))
            if len(cita["texto"]) < minimo or not aguja:
                omitidas += 1
                continue
            donde = [
                clave
                for clave, pajar in normalizados.items()
                if _contiene(pajar, aguja)
            ]
            auditadas.append(
                {
                    "texto": cita["texto"],
                    "respaldada": bool(donde),
                    "donde": ", ".join(donde),
                }
            )

        salida["citas"] = auditadas
        salida["total"] = len(auditadas)
        salida["sin_respaldo"] = sum(1 for c in auditadas if not c["respaldada"])
        salida["omitidas"] = omitidas

        if not any(plano.strip() for plano in planos.values()):
            return _fallo(
                salida,
                "no hay ningún informe contra el que contrastar: sin informes, "
                "ninguna cita tiene respaldo",
            )
        return salida
    except Exception as exc:  # noqa: BLE001 - el contrato es no lanzar nunca
        return _fallo(
            salida, f"la verificación de citas falló: {type(exc).__name__}: {exc}"
        )
