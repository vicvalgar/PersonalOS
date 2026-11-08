"""Módulo Clima. Cumple el contrato del ADR 003.

Clasificación `public`: lo único que sale del equipo es una celda de rejilla de
unos 11 km y nada más. No viaja contenido del vault, ni identificadores, ni
claves. La previsión que vuelve es un dato público.

No necesita LLM. Mostrar el tiempo no requiere modelo (regla dura 7).
"""

from __future__ import annotations

from typing import Callable

from core.module import ModuloBase

from . import service


class Clima(ModuloBase):
    """Recibe un proveedor de conexión, no una conexión.

    FastAPI ejecuta los endpoints síncronos en un pool de hilos, y una conexión
    SQLite no se puede usar desde un hilo distinto al que la creó. Abrir una por
    consulta resuelve el problema y en SQLite cuesta nada.
    """

    def __init__(self, conn_provider: Callable[[], object]) -> None:
        super().__init__(
            nombre="clima",
            titulo="Clima",
            clasificacion="public",
            necesita_llm=False,
            tablas=service.TABLAS,
            prefijo_tablas="weather",
        )
        self._conn_provider = conn_provider

    def queries(self):
        return {
            "prevision": self.prevision,
            "celda": service.celda,
        }

    def commands(self):
        # Sin escrituras propias: la caché la gestiona el servicio.
        # Un `commands` vacío es válido; uno inventado no.
        return {}

    def prevision(self, buscador=service.obtener_remoto) -> dict:
        """La previsión de siete días que consume la plantilla.

        Cada día es un `service.Dia` con los campos de siempre (`fecha`,
        `dia_semana`, `descripcion`, `llueve`, `t_max`, `t_min`, `lluvia_mm`,
        `viento_kmh`) más dos nuevos, sin una segunda API al lado:

          - `prob_lluvia`: el máximo del día en porcentaje (0–100), o `None`
            cuando Open-Meteo no lo da.
          - `horas`: las horas de ese día, en orden, cada una un
            `service.Hora(hora, temperatura, prob_lluvia)` con `hora` de 0 a
            23. Vacío si no hay dato horario.

        El proveedor entrega un gestor de contexto: el módulo no cierra nada.
        """
        with self._conn_provider() as conn:
            return service.previsión(conn, buscador=buscador)
