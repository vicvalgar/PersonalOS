"""Módulo TutorIA. Cumple el contrato del ADR 003.

Vive en un módulo propio y no en una pestaña del Lector (S8): el tutor explica
cualquier cosa que quieras entender, y el Lector es una de las puertas a ese
texto, no su casa.

Clasificación `private`: el MoE corre en este equipo (S4), así que lo que estás
leyendo no sale de tus dispositivos (ADR 007 §2). `internal` diría que puede ir a
un procesador de la UE, y con el modelo caído eso mandaría el texto a Mistral, que
es justo lo que S4 prohíbe.

Necesita LLM para el resumen, así que declara `ruta_sin_llm` (regla dura 7): sin
modelo la pantalla sigue entera —el cuadro de texto, lo que el Lector tiene
guardado y el motivo— y lo único que falta es la explicación (S6).

No tiene tablas: el resumen se lee y se tira, y guardarlo en el vault es la
rebanada siguiente (S9). El proveedor de conexión se acepta igual, por
uniformidad con el registro, y se usa para que la pasada deje su fila en
`router_tool_call_log` (ADR 002, regla 5).
"""

from __future__ import annotations

from typing import Callable

from core.module import ModuloBase

from . import service


class Tutor(ModuloBase):
    """Recibe un proveedor de conexión, no una conexión.

    FastAPI ejecuta los endpoints síncronos en un pool de hilos y una conexión
    SQLite no cruza hilos. Abrir una por consulta resuelve el problema y en
    SQLite cuesta nada.
    """

    # Lo que el módulo sigue haciendo sin modelo. `validar()` falla cerrado si
    # `necesita_llm` es True y esto falta: un módulo que no sabe vivir sin LLM no
    # puede declarar que lo necesita.
    ruta_sin_llm = (
        "La pantalla sigue entera: el cuadro de texto, lo que el Lector tiene "
        "guardado y el estado del modelo con su motivo. Lo único que falta es la "
        "explicación, y pedirla devuelve el motivo en la misma pantalla."
    )

    def __init__(self, conn_provider: Callable[[], object] | None = None) -> None:
        """`conn_provider` con valor por defecto para que `Tutor()` siga valiendo.

        No hay tablas propias (S9 es de otra rebanada), pero la conexión se usa
        para que la pasada quede registrada: una llamada al modelo que no deja
        rastro no se puede auditar después.
        """
        super().__init__(
            nombre="tutor",
            titulo="TutorIA",
            clasificacion=service.CLASIFICACION,
            necesita_llm=True,
            tablas=service.TABLAS,
            prefijo_tablas="tutor",
        )
        self._conn_provider = conn_provider

    def _router(self, router=None):
        """El router que se va a usar: el inyectado, o el real con la conexión.

        La conexión se abre sólo si hay proveedor: un módulo construido con
        `Tutor()` —el que usan los tests del registro— no tiene base y no la
        necesita para contestar que no hay modelo.
        """
        if router is not None:
            return router
        if self._conn_provider is None:
            return service._router_por_defecto()
        with self._conn_provider() as conn:
            return service._router_por_defecto(conn)

    def queries(self):
        return {"estado": self.estado}

    def commands(self):
        """`resumir` es un comando porque lo dispara el usuario y cuesta una pasada.

        En esta rebanada no escribe nada (S9), así que la idempotencia que el
        contrato pide para los comandos la cumple el estado —dos pasadas dejan el
        mismo estado, ninguno— y no la respuesta: el modelo puede contestar
        distinto dos veces, y fingir lo contrario sería mentir sobre lo que hace.
        """
        return {"resumir": self.resumir}

    def estado(self, *, router=None) -> dict:
        """Si el MoE puede contestar ahora, y si no, el motivo (S6)."""
        return service.estado(router=self._router(router))

    def resumir(self, texto: str, *, router=None, fuente: str = "") -> dict:
        """Una pasada sobre el texto: la explicación por partes ordenadas (S1).

        `router` se inyecta para poder probar sin red y sin modelo. Cuando nadie
        lo pasa se construye el router real **con la conexión**, para que la
        llamada deje su fila en `router_tool_call_log` (ADR 002, regla 5).

        Nunca levanta: un texto vacío, un rechazo del router o un proveedor caído
        vuelven como `motivo` (S6).
        """
        return service.resumir(texto, router=self._router(router), fuente=fuente)
