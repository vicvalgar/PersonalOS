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

from dataclasses import dataclass, field
from typing import Callable, Protocol, runtime_checkable

CLASIFICACIONES = ("private", "internal", "public")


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
        if self.clasificacion not in CLASIFICACIONES:
            raise ValueError(
                f"{self.nombre}: clasificación '{self.clasificacion}' no válida. "
                f"Usá una de {CLASIFICACIONES}."
            )
        for ddl in self.tablas:
            if self.prefijo_tablas and f"{self.prefijo_tablas}_" not in ddl:
                raise ValueError(
                    f"{self.nombre}: toda tabla debe empezar por "
                    f"'{self.prefijo_tablas}_' (ADR 003, regla 3)."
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
