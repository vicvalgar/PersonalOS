"""Registro de módulos (ADR 003).

Éste es el único archivo que hay que tocar para añadir o quitar un módulo.
Un módulo que no cumple el contrato no se registra: falla cerrado.

Para desactivar uno, se comenta su línea. El shell sigue arrancando.
"""

from __future__ import annotations

from typing import Callable

from core.module import Modulo, validar

from .capture.module import Captura
from .designer.module import Designer
from .finance.module import Finance
from .markets.module import Cartera
from .papers.module import Papers
from .reader.module import Lector
from .trading.module import Analisis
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
