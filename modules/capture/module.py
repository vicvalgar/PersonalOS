"""Módulo Notas (internamente `captura`): del mensaje al vault.

Clasificación `internal`: escribe en el vault general, cuyo techo es `internal`.
No envía nada a ningún proveedor; el dato se queda en disco.

No necesita LLM. Reconocer `/libro` y escribir una línea no requiere modelo
(regla dura 7).

El destino es un archivo que **el bot posee**. Nunca edita `Libros.md`, que es
del usuario y tiene su propia jerarquía (regla dura 3).
"""

from __future__ import annotations

from pathlib import Path

from core.module import ModuloBase

from . import service, telegram

TABLAS: list[str] = []  # la captura escribe en el vault, no en SQLite


class Captura(ModuloBase):
    def __init__(self, vaults: tuple) -> None:
        super().__init__(
            nombre="captura",
            titulo="Notas",
            clasificacion="internal",
            necesita_llm=False,
            tablas=TABLAS,
            prefijo_tablas="",
        )
        self._vaults = vaults

    def _vault(self):
        """El vault general es el destino de las capturas personales."""
        for v in self._vaults:
            if v.nombre == "general":
                return v
        return self._vaults[0] if self._vaults else None

    def commands(self):
        # Escritura idempotente: reenviar el mismo libro no duplica.
        return {
            "capturar": self.capturar,
        }

    def comandos_telegram(self):
        """Los comandos que Notas le declara al bot compartido: `/nota` y `/enlace`.

        El bot vive en `core/telegram.py` y no sabe de vaults: los manejadores
        escriben por `capturar`, que es el camino del módulo y no toca nada fuera
        de `Bandeja/`. Sin vault, los dos contestan el motivo y no escriben.
        """
        return telegram.comandos(self)

    def queries(self):
        # `es_comando` es un predicado: lee, no escribe.
        return {
            "destino": self.destino,
            "es_comando": service.es_comando,
            "detectar_tipo": service.detectar_tipo,
            "bandeja": self.bandeja,
        }

    def destino(self) -> Path | None:
        """Carpeta de bandeja del vault general."""
        vault = self._vault()
        if vault is None or not vault.presente:
            return None
        return vault.ruta / "Bandeja"

    def bandeja(self) -> dict:
        """Lo pendiente en la bandeja, o vacío si el vault no está."""
        vault = self._vault()
        if vault is None or not vault.presente:
            return {"libros": [], "enlaces": [], "notas": [], "total": 0}
        return service.listar_bandeja(vault.ruta)

    def capturar(self, texto: str) -> service.Resultado:
        vault = self._vault()
        if vault is None:
            return service.Resultado(ok=False, error="no hay vaults configurados")
        return service.capturar(vault.ruta, texto)
