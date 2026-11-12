"""Registro de módulos (ADR 003).

Éste es el único archivo que hay que tocar para añadir o quitar un módulo.
Un módulo que no cumple el contrato no se registra: falla cerrado.

Para desactivar uno, se comenta su línea. El shell sigue arrancando.
"""

from __future__ import annotations

from typing import Callable

from core.module import Modulo, validar
from core.telegram import Registro, registro_de

from .capture.module import Captura
from .designer.module import Designer
from .finance.module import Finance
from .markets.module import Cartera
from .papers.module import Papers
from .reader.module import Lector
from .trading.module import Analisis
from .tutor.module import Tutor
from .weather.module import Clima


def construir(conn_provider: Callable[[], object], config=None) -> list[Modulo]:
    """Devuelve los módulos activos, ya validados."""
    candidatos: list[Modulo] = [
        Clima(conn_provider),
        Captura(config.vaults if config else ()),
        Designer(config.vaults if config else ()),
        Cartera(conn_provider),
        # S1: el análisis va justo debajo de la cartera. El orden de la barra es
        # este, no el de la macro: `navegacion()` recorre el registro y se pinta
        # dos veces (escritorio y móvil) desde el mismo sitio.
        Analisis(conn_provider),
        Finance(conn_provider),
        Lector(conn_provider),
        # S1: papers va justo debajo del lector, que es donde se lee. El orden de
        # la barra es este, no el de la macro: `navegacion()` recorre el registro
        # y se pinta dos veces (escritorio y móvil) desde el mismo sitio.
        # Los vaults se pasan como a Captura y al Designer: sin ellos el módulo
        # se construye igual y el botón de guardar contesta «no hay vaults
        # configurados». Los tests no lo veían porque inyectan los vaults por
        # constructor; en producción los pone esta línea.
        Papers(conn_provider, config.vaults if config else ()),
        # S8 de `tutor-lector.md`: TutorIA tiene módulo propio y va al final de la
        # barra, después de lo que se lee. Necesita la conexión para que su pasada
        # deje fila en `router_tool_call_log` (ADR 002, regla 5), aunque no tenga
        # tablas propias: el resumen se lee y se tira (S9).
        Tutor(conn_provider),
    ]

    activos: list[Modulo] = []
    for modulo in candidatos:
        validar(modulo)
        activos.append(modulo)
    return activos


def tablas_de(modulos: list[Modulo]) -> list[str]:
    """Todas las tablas declaradas por los módulos activos."""
    salida: list[str] = []
    for modulo in modulos:
        salida.extend(modulo.tablas)
    return salida


def comandos_telegram(modulos: list[Modulo]) -> Registro:
    """Los comandos de Telegram que declaran los módulos activos.

    Es el mismo reparto que el de la barra lateral: el bot recorre el registro y
    no conoce a nadie por su nombre. Un módulo comentado en `construir` se lleva
    sus comandos y el bot sigue arrancando (ADR 003, regla 1).

    Un módulo que no declara `comandos_telegram` no aporta ninguno, y eso no es
    un error: es el caso de los que sólo tienen pantalla.
    """
    return registro_de(modulos)
