"""Módulo Papers. Cumple el contrato del ADR 003.

Clasificación `internal` y no `private`: el resumen (T4) manda el abstract del
paper a un proveedor externo, así que el dato sale del equipo. `private`
significaría que nada sale de tus dispositivos, y sería mentira (ADR 002, regla
1). El router es quien lo hace cumplir.

Necesita LLM para el resumen, así que declara `ruta_sin_llm` (regla dura 7): sin
modelo el feed sigue listando los papers con su título, su abstract y su fuente;
lo único que falta es la síntesis.
"""

from __future__ import annotations

from typing import Callable

from core.module import ModuloBase

from . import service


class Papers(ModuloBase):
    """Recibe un proveedor de conexión, no una conexión.

    FastAPI ejecuta los endpoints síncronos en un pool de hilos y una conexión
    SQLite no cruza hilos. Abrir una por consulta resuelve el problema y en
    SQLite cuesta nada.
    """

    # Lo que el módulo sigue haciendo sin modelo. `validar()` falla cerrado si
    # `necesita_llm` es True y esto falta: un módulo que no sabe vivir sin LLM no
    # puede declarar que lo necesita.
    ruta_sin_llm = (
        "El feed sigue listando los papers con su título, su abstract y su "
        "fuente; lo único que falta es el resumen."
    )

    def __init__(self, conn_provider: Callable[[], object]) -> None:
        super().__init__(
            nombre="papers",
            titulo="Papers",
            clasificacion="internal",
            necesita_llm=True,
            tablas=service.TABLAS,
            prefijo_tablas="papers",
        )
        self._conn_provider = conn_provider

    def queries(self):
        return {
            "feed": self.feed,
            "estado": self.estado,
        }

    def commands(self):
        """Escrituras por el contrato del ADR 003: idempotentes o nada.

        `refrescar` todavía no escribe: la fuente es T2. Cuando escriba, la clave
        natural `(fuente, id_externo)` mantiene la misma propiedad, así que dos
        refrescos seguidos dejan la tabla igual que uno.
        """
        return {"refrescar": self.refrescar}

    def feed(self) -> list[dict]:
        """Los papers guardados, el más nuevo primero.

        Se lee de la tabla y no de memoria: el feed es lo que quedó guardado de
        la última consulta, y una caché vacía es una lista vacía. El motivo de
        ese vacío lo da `estado()`.
        """
        with self._conn_provider() as conn:
            return service.leer_feed(conn)

    def estado(self) -> str:
        """Por qué el feed está como está, en una frase.

        Hoy siempre es el motivo del vacío: el módulo no tiene fuente todavía.
        El estado vacío lleva motivo (S5) porque una pantalla en blanco sin
        explicación es indistinguible de un módulo roto.
        """
        return service.sin_red()["motivo"]

    def refrescar(self) -> dict:
        """Vuelve a pedir el feed. Por ahora no sale a la red: la fuente es T2.

        Idempotente por construcción: no escribe nada, así que llamarlo dos veces
        deja la tabla igual que una. Devuelve el estado vacío con su motivo, que
        es la verdad de lo que hay guardado hoy.
        """
        return {"ok": True, **service.sin_red()}
