"""Módulo Finance. Cumple el contrato del ADR 003.

Clasificación `private`: son datos financieros y no salen del equipo. La
auditoría §4 lo dice explícito: «**Finance fuera del portátil:** si el portátil
recibe copias de seguridad, van **cifradas** [...] o sin datos de Finance.»

No necesita LLM: sumar importes y repartir céntimos no requiere modelo (regla
dura 7). El reparto lo hace `core/money.py`, que es determinista y se puede
probar.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Callable

from core.module import ModuloBase

from . import service, telegram


class Finance(ModuloBase):
    """Recibe un proveedor de conexión, no una conexión.

    FastAPI ejecuta los endpoints síncronos en un pool de hilos y una conexión
    SQLite no cruza hilos. Abrir una por consulta resuelve el problema y en
    SQLite cuesta nada.
    """

    def __init__(self, conn_provider: Callable[[], object]) -> None:
        super().__init__(
            nombre="finance",
            # «AvaricIA»: avaricia + IA. El módulo se llama `finance` por dentro
            # —tablas, ruta y comando— porque renombrar lo de dentro sería una
            # migración de datos para no ganar nada. Lo que cambia es lo que se ve.
            titulo="AvaricIA",
            clasificacion="private",
            necesita_llm=False,
            tablas=service.TABLAS,
            prefijo_tablas="finance",
        )
        self._conn_provider = conn_provider

    def queries(self):
        return {}

    def commands(self):
        """Escrituras idempotentes, por el contrato del ADR 003.

        `gasto` es el `/gasto` de Telegram (S8) y `debe` el `/debe` (S12): los dos
        registran y devuelven la confirmación mínima. El adaptador no conoce ni
        HTTP ni tokens, así que el bot los llama por aquí y no por una función
        privada.
        """

        def gasto(texto: str, update_id: int | None = None) -> str | None:
            return telegram.manejar(self._conn_provider(), texto, update_id=update_id)

        def debe(texto: str, update_id: int | None = None) -> str | None:
            return telegram.manejar_debe(self._conn_provider(), texto, update_id=update_id)

        return {"gasto": gasto, "debe": debe}

    def comandos_telegram(self):
        """Los comandos que Finance le declara al bot compartido.

        El bucle del bot vive en `core/telegram.py` y no conoce a Finance: pide
        los comandos a los módulos activos y los junta. Si esta línea de
        `registry.py` se comenta, `/gasto` y `/debe` desaparecen con el módulo y
        el bot sigue arrancando (ADR 003, regla 1).
        """
        return telegram.comandos(self._conexion)

    @contextmanager
    def _conexion(self):
        """Una conexión de verdad, venga directa o por gestor de contexto.

        El shell le pasa el gestor `conexion()` —abre y cierra— y los tests le
        pasan `lambda: conn` —una conexión ya abierta—. Los comandos de Telegram
        necesitan la conexión, no el gestor: se aceptan las dos formas y se
        cierra sólo lo que abrimos nosotros.
        """
        dado = self._conn_provider()
        if hasattr(dado, "__enter__"):
            with dado as conn:
                yield conn
        else:
            yield dado
