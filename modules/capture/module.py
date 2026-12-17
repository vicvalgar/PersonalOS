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
        # Escritura idempotente: reenviar el mismo libro no duplica, y una nota
        # con el mismo título tampoco: el archivo ya está y no se pisa.
        return {
            "capturar": self.capturar,
            "anadir": self.anadir,
            "resolver": self.resolver,
        }

    def comandos_telegram(self):
        """Los comandos que Notas le declara al bot: `/nota`, `/enlace` y `/ver`.

        El bot vive en `core/telegram.py` y no sabe de vaults: los manejadores
        escriben por `capturar`, que es el camino del módulo y no toca nada fuera
        de `Bandeja/`. Sin vault, los tres contestan el motivo y no escriben.
        """
        return telegram.comandos(self)

    def recibir_telegram(self):
        """El mensaje sin comando: el bot lo enruta acá y el módulo decide qué es.

        El bot no deduce un dueño: pregunta quién reclama el mensaje y le pasa el
        texto. Qué es lo que llegó lo dice `clasificar_telegram`, porque sólo el
        módulo sabe qué es una nota y qué es un enlace (ADR 003, regla 1).
        """
        return telegram.recibir(self)

    def reclama_telegram(self, texto: str) -> bool:
        """Si el mensaje es de la captura: todo lo que no es un comando de nadie.

        El reparto es del módulo, no del bot (S1): el core le pregunta en el
        orden del registro y el primero que lo reclama se queda el mensaje.
        """
        return telegram.reclama_telegram(texto)

    def clasificar_telegram(self, texto: str) -> str | None:
        """Qué es el mensaje que la captura atiende, en el vocabulario del bot (S2).

        Un enlace es «leer», un `/ver` es «ver» y una nota es «nota». Lo que
        devuelve manda sobre la deducción del core, que se queda como respaldo.
        """
        return telegram.clasificar_telegram(texto)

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

    def capturar(
        self,
        texto: str,
        *,
        clase: str | None = None,
        origen: str = service.ORIGEN_TELEGRAM,
        en_vault: bool = True,
    ) -> service.Resultado:
        """Guarda el mensaje. `clase` es el género que ya decidió el bot, si lo hubo.

        `origen` y `en_vault` conservan lo de siempre por defecto: lo que entra
        por el bot viene de Telegram y se escribe en la bandeja del vault. La
        pantalla es la única que dice otra cosa (A6).
        """
        vault = self._vault()
        if vault is None:
            return service.Resultado(ok=False, error="no hay vaults configurados")
        return service.capturar(
            vault.ruta, texto, clase=clase, origen=origen, en_vault=en_vault
        )

    def anadir(
        self, titulo: str, contenido: str = "", *, en_vault: bool = False
    ) -> service.Resultado:
        """Crea una nota desde la pantalla de Notas (A7).

        `en_vault` llega apagado: sin marcarlo, la nota se queda en VictorIA y no
        aparece en Obsidian. Sin vault configurado contesta el motivo y no
        escribe, igual que `capturar`.
        """
        vault = self._vault()
        if vault is None:
            return service.Resultado(ok=False, error="no hay vaults configurados")
        return service.anadir_nota(vault.ruta, titulo, contenido, en_vault=en_vault)

    def resolver(
        self,
        tipo_origen: str,
        clave: str,
        accion: str,
        *,
        carpeta: str = "Conceptos",
    ) -> service.ResultadoResolucion:
        """Resuelve una entrada tras leerla: integrar, procesar (RAG) o quitar (A19)."""
        vault = self._vault()
        if vault is None:
            return service.ResultadoResolucion(ok=False, error="no hay vaults configurados")
        return service.resolver_post_lectura(
            vault.ruta, tipo_origen, clave, accion, carpeta=carpeta
        )
