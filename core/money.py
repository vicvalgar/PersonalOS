"""Dinero de VictorIA: enteros en unidades menores.

Regla de la auditoría §3.6: «Dinero en unidades menores (enteros); moneda por
grupo. `sum(split) = amount` siempre; los céntimos sobrantes, por el método del
mayor resto.»

Por qué enteros y no `Decimal`: un reparto tiene que sumar el importe **exacto**,
y eso se comprueba en SQLite con un `CHECK`. `Decimal` no se puede sumar dentro
de un `CHECK`, y guardado como texto tampoco. Con enteros, la invariante vive en
la base y no sólo en Python.

`modules/markets` sigue con `Decimal` por herencia de `gestor-inversion-v2`. Es
una divergencia declarada: ADR 003 prohíbe imports cruzados, así que este módulo
no reutiliza las reglas de Markets. Migrar Markets es una decisión aparte.
"""

from __future__ import annotations

import re
from typing import Sequence

__all__ = [
    "ErrorDinero",
    "a_centimos",
    "formatear",
    "repartir",
    "repartir_igual",
]

# Sin separador de miles a propósito: "1.234,56" es ambiguo entre locales y un
# importe mal leído es peor que un importe rechazado.
_IMPORTE = re.compile(r"^(-?)(\d+)(?:[.,](\d{1,2}))?$")
_MONEDA = re.compile(r"^[A-Z]{3}$")

_SIMBOLOS = {"EUR": "€"}


class ErrorDinero(ValueError):
    """Un importe o un reparto no se puede representar sin inventar precisión."""


def _entero(valor: object, nombre: str) -> int:
    """Comprueba que es un entero de verdad, no un float ni un booleano."""
    if isinstance(valor, bool):
        raise ErrorDinero(f"{nombre} no puede ser un booleano")
    if isinstance(valor, float):
        raise ErrorDinero(
            f"{nombre} no puede ser float: un float ya perdió precisión antes de llegar"
        )
    if not isinstance(valor, int):
        raise ErrorDinero(f"{nombre} tiene que ser un entero de unidades menores")
    return valor


def a_centimos(valor: object) -> int:
    """Convierte un importe a unidades menores.

    Acepta un entero (que ya son unidades menores) o una cadena decimal con
    coma o punto. Rechaza `float` y `Decimal`: el primero ya perdió precisión y
    el segundo es otro modelo de dinero, y mezclarlos es cómo aparecen dos
    definiciones de «importe» que se desincronizan.
    """
    if isinstance(valor, str):
        texto = valor.strip()
        encontrado = _IMPORTE.match(texto)
        if not encontrado:
            raise ErrorDinero(
                f"importe no válido: {valor!r}. Se espera algo como '12,34' o 1234"
            )
        signo, entera, decimales = encontrado.groups()
        centimos = int(entera) * 100 + int((decimales or "").ljust(2, "0") or 0)
        return -centimos if signo else centimos

    if isinstance(valor, bool):
        raise ErrorDinero("un importe no puede ser un booleano")
    if isinstance(valor, float):
        raise ErrorDinero(
            "un importe no puede ser float: ya perdió precisión. Usa la cadena o el entero"
        )
    if type(valor).__name__ == "Decimal":
        raise ErrorDinero(
            "un importe no puede ser Decimal: el dinero de Finance son enteros en "
            "unidades menores. Convierte explícitamente con a_centimos(str(valor))"
        )
    if not isinstance(valor, int):
        raise ErrorDinero(f"importe no válido: {valor!r}")
    return valor


def formatear(centimos: int, moneda: str = "EUR") -> str:
    """Devuelve el importe para leer, con coma decimal.

    La moneda la fija el grupo y aquí sólo se muestra: este módulo no convierte.
    """
    if not isinstance(moneda, str) or not _MONEDA.match(moneda):
        raise ErrorDinero(f"moneda no válida: {moneda!r}. Se espera un código de tres letras")
    centimos = _entero(centimos, "el importe")

    signo = "-" if centimos < 0 else ""
    absoluto = abs(centimos)
    simbolo = _SIMBOLOS.get(moneda, moneda)
    return f"{signo}{absoluto // 100},{absoluto % 100:02d} {simbolo}"


def repartir(total: int, pesos: Sequence[int]) -> list[int]:
    """Reparte `total` entre los pesos dados por el método del mayor resto.

    Garantiza que la suma de las partes es exactamente `total`, y que ninguna
    parte se desvía del reparto exacto en un céntimo o más.

    Los empates de resto se rompen por orden de la lista, así que el céntimo
    sobrante va siempre al mismo miembro y el resultado es reproducible. Un peso
    cero no paga nada.
    """
    total = _entero(total, "el total")
    pesos = list(pesos)
    if not pesos:
        raise ErrorDinero("hace falta al menos un peso para repartir")
    for peso in pesos:
        if isinstance(peso, bool) or not isinstance(peso, int):
            raise ErrorDinero(f"peso no válido: {peso!r}. Tiene que ser un entero")
        if peso < 0:
            raise ErrorDinero(f"peso no válido: {peso}. No puede ser negativo")
    suma_pesos = sum(pesos)
    if suma_pesos == 0:
        raise ErrorDinero("los pesos suman cero: no se puede repartir nada entre nadie")

    signo = -1 if total < 0 else 1
    magnitud = abs(total)

    partes: list[int] = []
    restos: list[tuple[int, int]] = []
    for indice, peso in enumerate(pesos):
        numerador = magnitud * peso
        partes.append(numerador // suma_pesos)
        restos.append((numerador % suma_pesos, indice))

    faltan = magnitud - sum(partes)
    # Mayor resto primero; empate por índice, que es estable.
    orden = sorted(restos, key=lambda resto: (-resto[0], resto[1]))
    for posicion in range(faltan):
        partes[orden[posicion][1]] += 1

    return [signo * parte for parte in partes]


def repartir_igual(total: int, miembros: int) -> list[int]:
    """Reparte `total` en partes iguales, con los céntimos por mayor resto."""
    miembros = _entero(miembros, "el número de miembros")
    if miembros < 1:
        raise ErrorDinero(f"hacen falta al menos un miembro, no {miembros}")
    return repartir(total, [1] * miembros)
