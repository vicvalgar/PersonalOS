"""Módulo Lector. Cumple el contrato del ADR 003.

Clasificación `private`: lo que leés es tuyo. Ni el texto extraído ni el estado
de la cola salen del equipo (S3); la única salida a la red es la URL que el
usuario pide, y la hace el servicio.

No necesita LLM: extraer texto y sintetizar voz son deterministas y locales
(regla dura 7).

El estado de la reproducción vive en SQLite (S4), así que retomar donde quedaste
funciona después de cerrar la app: no hay nada en el navegador que se pierda.
"""

from __future__ import annotations

from typing import Callable

from core.module import ModuloBase

from . import service


class Lector(ModuloBase):
    """Recibe un proveedor de conexión, no una conexión.

    FastAPI ejecuta los endpoints síncronos en un pool de hilos y una conexión
    SQLite no cruza hilos. Abrir una por consulta resuelve el problema y en
    SQLite cuesta nada.
    """

    def __init__(self, conn_provider: Callable[[], object]) -> None:
        super().__init__(
            nombre="lector",
            titulo="Lector",
            clasificacion="private",
            necesita_llm=False,
            tablas=service.TABLAS,
            prefijo_tablas="reader",
        )
        self._conn_provider = conn_provider

    def _con(self, fn):
        """El proveedor entrega un gestor de contexto, no una conexión suelta.

        Así el módulo no cierra una conexión que no creó: en la app cada llamada
        abre y cierra la suya; en los tests se comparte una en memoria.
        """
        with self._conn_provider() as conn:
            return fn(conn)

    def queries(self):
        return {
            "documento": self.documento,
            "estado": self.estado,
            "documentos": self.documentos,
            "resumen": self.resumen,
        }

    def commands(self):
        """Escrituras por el contrato del ADR 003.

        `guardar` no es idempotente por naturaleza (dos envíos del mismo
        formulario son dos documentos): la spec no define una clave natural y no
        se inventa una. `avanzar` sí lo es en los bordes, porque recorta.
        """
        return {
            "guardar": self.guardar,
            "avanzar": self.avanzar,
            "velocidad": self.velocidad,
            "resumir": self.resumir,
        }

    def documento(self, documento_id: int) -> dict:
        """El documento con sus párrafos, listo para leer.

        Levanta `service.ErrorLector` (un `ValueError`) si el id no existe: quien
        pinta la pantalla tiene que decirlo, no inventar un documento vacío.
        """
        return self._con(lambda conn: service.documento(conn, documento_id))

    def estado(self, documento_id: int) -> dict:
        """`{"parrafo", "velocidad", "total"}`. Falla si el documento no existe."""
        return self._con(lambda conn: service.estado(conn, documento_id))

    def documentos(self) -> list[dict]:
        """Los documentos guardados, el más nuevo primero."""
        return self._con(service.documentos)

    def guardar(self, extraccion: dict) -> dict:
        """Guarda lo extraído. Un fallo vuelve como `error`, no como excepción."""
        try:
            documento_id = self._con(lambda conn: service.guardar(conn, extraccion))
        except service.ErrorLector as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "id": documento_id}

    def avanzar(self, documento_id: int, delta: int = 1) -> dict:
        """Mueve el párrafo actual. Devuelve `ok` y el estado nuevo."""
        try:
            nuevo = self._con(lambda conn: service.avanzar(conn, documento_id, delta))
        except service.ErrorLector as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, **nuevo}

    def velocidad(self, documento_id: int, valor: str) -> dict:
        """Cambia la velocidad. Fuera de rango es un `error`, no un recorte."""
        try:
            nuevo = self._con(lambda conn: service.velocidad(conn, documento_id, valor))
        except service.ErrorLector as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, **nuevo}

    def resumen(self, documento_id: int) -> dict | None:
        """Devuelve el último resumen guardado del documento, o `None`."""
        return self._con(lambda conn: service.resumen_guardado(conn, documento_id))

    def resumir(
        self, documento_id: int, *, router, escalar: bool = False, formato: str = "estandar"
    ) -> dict:
        """Resume el documento usando el Router inyectado."""
        try:
            res = self._con(
                lambda conn: service.resumir_documento(
                    conn, documento_id, router=router, escalar=escalar, formato=formato
                )
            )
        except service.ErrorLector as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, **res}
