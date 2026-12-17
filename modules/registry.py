"""Registro de módulos (ADR 003).

Éste es el único archivo que hay que tocar para añadir o quitar un módulo.
Un módulo que no cumple el contrato no se registra: falla cerrado.

Para desactivar uno, se comenta su línea. El shell sigue arrancando.
"""

from __future__ import annotations

from typing import Callable

from core.module import Modulo, validar
from core.telegram import Registro, registro_de

from .agenda.module import Agenda
from .capture.module import Captura
from .finance.module import Finance
from .markets.module import Cartera
from .reader.module import Lector
from .trading.module import Analisis
from .weather.module import Clima


def construir(conn_provider: Callable[[], object], config=None) -> list[Modulo]:
    """Devuelve los módulos activos, ya validados."""
    candidatos: list[Modulo] = [
        Clima(conn_provider),
        Captura(config.vaults if config else ()),
        Cartera(conn_provider),
        Analisis(conn_provider),
        Finance(conn_provider),
        Lector(conn_provider),
        Agenda(conn_provider),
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


def consultas_telegram(modulos: list[Modulo]) -> dict:
    """Los temas de sólo lectura que declaran los módulos activos (S10).

    Un módulo dueño de datos puede ofrecer `consultas_de_telegram()`, que devuelve
    `{tema: {"descripcion": str, "leer": callable}}`. Un módulo sin ese hook no
    aporta temas y nada se rompe: es el caso de los que sólo tienen pantalla.

    Si dos módulos declaran el mismo tema se queda el primero, igual que con el
    intérprete: dos contestando lo mismo darían dos respuestas para un mensaje.
    """
    temas: dict = {}
    for modulo in modulos:
        ofrecer = getattr(modulo, "consultas_de_telegram", None)
        if ofrecer is None:
            continue
        for tema, consulta in (ofrecer() or {}).items():
            temas.setdefault(tema, consulta)
    return temas


def comandos_telegram(modulos: list[Modulo]) -> Registro:
    """Los comandos de Telegram que declaran los módulos activos.

    Es el mismo reparto que el de la barra lateral: el bot recorre el registro y
    no conoce a nadie por su nombre. Un módulo comentado en `construir` se lleva
    sus comandos y el bot sigue arrancando (ADR 003, regla 1).

    Un módulo que no declara `comandos_telegram` no aporta ninguno, y eso no es
    un error: es el caso de los que sólo tienen pantalla.
    """
    registro = registro_de(modulos)
    # Los temas de sólo lectura se juntan antes de enchufar el intérprete: el
    # intérprete es uno solo para el bot y recibe los temas de todos los módulos,
    # no los del módulo que lo ofrece (S10).
    consultas = consultas_telegram(modulos)
    # Un módulo puede ofrecer el intérprete de mensajes sueltos. Se enchufa el
    # primero: dos interpretando el mismo mensaje se pisarían la respuesta.
    for modulo in modulos:
        ofrecer = getattr(modulo, "interprete_de_telegram", None)
        if ofrecer is None:
            continue
        registro.anadir_interprete(ofrecer(consultas))
        break
    return registro
