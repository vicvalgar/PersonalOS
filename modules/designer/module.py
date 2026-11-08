"""Módulo Project Designer: de una idea a un brief con diagrama.

Clasificación `internal`: escribe en el vault general y no envía nada afuera.

No necesita LLM. El brief es un formulario; el modelo sólo ahorraría tipeo
(hallazgo de D1, regla dura 7).
"""

from __future__ import annotations

from pathlib import Path

from core.module import ModuloBase

from . import service

TABLAS: list[str] = []  # escribe en el vault, no en SQLite


class Designer(ModuloBase):
    def __init__(self, vaults: tuple) -> None:
        super().__init__(
            nombre="designer",
            titulo="Proyectos",
            clasificacion="internal",
            necesita_llm=False,
            tablas=TABLAS,
            prefijo_tablas="",
        )
        self._vaults = vaults

    def _vault(self):
        for v in self._vaults:
            if v.nombre == "general":
                return v
        return self._vaults[0] if self._vaults else None

    def queries(self):
        return {
            "listar": self.listar,
            "diagrama": service.diagrama,
            "dibujo": service.dibujo,
        }

    def commands(self):
        return {"crear": self.crear}

    def listar(self) -> list[dict]:
        vault = self._vault()
        if vault is None or not vault.presente:
            return []
        return service.listar(vault.ruta)

    def crear(self, brief: service.Brief) -> service.Resultado:
        vault = self._vault()
        if vault is None:
            return service.Resultado(ok=False, error="no hay vaults configurados")
        return service.crear(vault.ruta, brief)
