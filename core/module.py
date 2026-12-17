"""Contrato de módulo (ADR 003).

Un módulo es una pieza enchufable. Estas son las reglas que el registro hace
cumplir, no sugerencias:

  1. Declara su clasificación de datos. Sin ella no se registra (ADR 002).
  2. Declara si necesita LLM. Si lo necesita, debe ofrecer ruta sin LLM.
  3. Declara sus tablas con prefijo propio. Ningún módulo escribe en las de otro.
  4. Expone `queries` (lecturas) y `commands` (escrituras idempotentes).
  5. Se puede borrar sin romper el shell: si el dashboard no arranca sin él,
     está mal hecho.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Protocol, runtime_checkable

CLASIFICACIONES = ("private", "internal", "public")

# Un `--` tapa el resto de su línea: un `CREATE TABLE` dentro de un comentario no
# declara nada, y un prefijo mencionado ahí no es una tabla con ese prefijo.
_COMENTARIO = re.compile(r"--[^\n]*")

# Las dos formas que se usan acá: con y sin `IF NOT EXISTS`. El nombre se lee del
# DDL —no se busca el prefijo en el texto— porque `mi_weather_cache` contiene el
# prefijo y no lo lleva.
_CREAR_TABLA = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"`\[]?(\w+)",
    re.IGNORECASE,
)


def _nombres_de_tabla(tablas: list[str]) -> list[str]:
    """Los nombres de tabla que el módulo declara, en el orden del DDL."""
    nombres: list[str] = []
    for ddl in tablas:
        nombres.extend(_CREAR_TABLA.findall(_COMENTARIO.sub("", ddl or "")))
    return nombres


@runtime_checkable
class Modulo(Protocol):
    """Lo mínimo que el shell necesita de un módulo."""

    nombre: str
    titulo: str
    clasificacion: str
    necesita_llm: bool
    tablas: list[str]

    def queries(self) -> dict[str, Callable[..., object]]:
        ...

    def commands(self) -> dict[str, Callable[..., object]]:
        ...


@dataclass
class ModuloBase:
    """Implementación por defecto. Un módulo hereda o cumple el Protocol."""

    nombre: str
    titulo: str
    clasificacion: str
    necesita_llm: bool = False
    tablas: list[str] = field(default_factory=list)
    prefijo_tablas: str = ""

    def __post_init__(self) -> None:
        # La regla 3 no se comprueba acá: vive en `validar()`, que es lo que el
        # registro llama antes de dar de alta. Duplicarla sería tener dos
        # verdades sobre el mismo contrato.
        if self.clasificacion not in CLASIFICACIONES:
            raise ValueError(
                f"{self.nombre}: clasificación '{self.clasificacion}' no válida. "
                f"Usá una de {CLASIFICACIONES}."
            )

    def queries(self) -> dict[str, Callable[..., object]]:
        return {}

    def commands(self) -> dict[str, Callable[..., object]]:
        return {}


def validar(modulo: Modulo) -> None:
    """Comprueba el contrato antes de registrar. Falla cerrado."""
    if modulo.clasificacion not in CLASIFICACIONES:
        raise ValueError(f"{modulo.nombre}: clasificación inválida")
    if modulo.necesita_llm and not getattr(modulo, "ruta_sin_llm", None):
        raise ValueError(
            f"{modulo.nombre}: declara necesitar LLM pero no ofrece ruta sin LLM "
            f"(regla dura 7)."
        )
    prefijo = getattr(modulo, "prefijo_tablas", "")
    for nombre_tabla in _nombres_de_tabla(modulo.tablas):
        if not prefijo:
            raise ValueError(
                f"{modulo.nombre}: la tabla '{nombre_tabla}' no tiene prefijo. Un "
                f"módulo que declara tablas tiene que declarar `prefijo_tablas` y "
                f"cada tabla empezar por él (ADR 003, regla 3)."
            )
        if not nombre_tabla.startswith(f"{prefijo}_"):
            raise ValueError(
                f"{modulo.nombre}: la tabla '{nombre_tabla}' no empieza por "
                f"'{prefijo}_'. Toda tabla que declara un módulo lleva su prefijo "
                f"(ADR 003, regla 3)."
            )
