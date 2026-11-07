"""Módulo Finance. Cumple el contrato del ADR 003.

Clasificación `private`: son datos financieros y no salen del equipo. La
auditoría §4 lo dice explícito: «**Finance fuera del portátil:** si el portátil
recibe copias de seguridad, van **cifradas** [...] o sin datos de Finance.»

No necesita LLM: sumar importes y repartir céntimos no requiere modelo (regla
dura 7). El reparto lo hace `core/money.py`, que es determinista y se puede
probar.
"""

from __future__ import annotations

from typing import Callable

from core.module import ModuloBase

from . import service


class Finance(ModuloBase):
    """Recibe un proveedor de conexión, no una conexión.

    FastAPI ejecuta los endpoints síncronos en un pool de hilos y una conexión
    SQLite no cruza hilos. Abrir una por consulta resuelve el problema y en
    SQLite cuesta nada.
    """

    def __init__(self, conn_provider: Callable[[], object]) -> None:
        super().__init__(
            nombre="finance",
            titulo="Finance",
            clasificacion="private",
            necesita_llm=False,
            tablas=service.TABLAS,
            prefijo_tablas="finance",
        )
        self._conn_provider = conn_provider

    def queries(self):
        return {}

    def commands(self):
        # Las escrituras llegan en T3 y T4. El esquema ya está y los triggers
        # hacen cumplir la invariante del reparto desde ahora.
        return {}
