"""Módulo Agenda. Cumple el contrato del ADR 003.

Clasificación `private`: los recordatorios son la vida del usuario —entregas,
exámenes, citas— y no salen del equipo.

No tiene tablas propias: `recordatorio`, `recordatorio_aviso` y `agenda_envio`
viven en el esquema del núcleo (`core/db.py`) porque nacieron antes que este
módulo y son compartidas con la tarjeta. Declararlas acá con un prefijo
`agenda_` sería una migración de datos para no ganar nada.

No necesita LLM: leer una fecha ISO y listar filas no lo requiere (regla dura 7).
La pantalla web es la tarea T8; por ahora el módulo tiene una página con el mes
en la misma forma que `/mes`, para que la barra no lleve a un 404.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from typing import Callable

from core.module import ModuloBase

from . import service, telegram

_MES = re.compile(r"^(\d{4})-(\d{1,2})$")

# El mes pedido dentro de una frase suelta («devolveme lo de 2020-01»), no el
# texto entero: la consulta llega como el usuario la escribió.
_MES_EN_TEXTO = re.compile(r"(\d{4})-(\d{1,2})")

# El gesto que ya se usa en el chat para decir «esto está hecho».
REACCION_ENTREGADO = "👍"


def _mes_pedido(texto: str) -> str:
    """El `AAAA-MM` que aparece en la frase, o "" si no pide ninguno.

    La consulta llega como el usuario la escribió —«devolveme lo de 2020-01»— y
    la query del mes espera sólo el mes. Buscarlo en vez de exigirlo entero es
    una regla, no una llamada al modelo (regla dura 7); sin mes, la pantalla y
    la consulta contestan lo mismo: el mes de hoy.
    """
    encontrado = _MES_EN_TEXTO.search(texto or "")
    if encontrado is None:
        return ""
    anio, mes = int(encontrado.group(1)), int(encontrado.group(2))
    return f"{anio:04d}-{mes:02d}" if 1 <= mes <= 12 else ""


class Agenda(ModuloBase):
    """Recibe un proveedor de conexión, no una conexión (SQLite no cruza hilos)."""

    def __init__(self, conn_provider: Callable[[], object]) -> None:
        super().__init__(
            nombre="agenda",
            titulo="Agenda",
            clasificacion="private",
            necesita_llm=False,
        )
        self._conn_provider = conn_provider

    def queries(self):
        """Lecturas: las mismas que usan los comandos, para la pantalla."""
        return {
            "del_mes": self._del_mes,
            "de_hoy": self._de_hoy,
        }

    def commands(self):
        """Escrituras idempotentes, por el contrato del ADR 003."""

        def recordar(texto: str, update_id: int | None = None) -> str | None:
            with self._conexion() as conn:
                return telegram.manejar_recordar(conn, texto, update_id=update_id)

        def entregado(texto: str, update_id: int | None = None) -> str | None:
            with self._conexion() as conn:
                return telegram.manejar_entregado(conn, texto, update_id=update_id)

        def anulado(texto: str, update_id: int | None = None) -> str | None:
            with self._conexion() as conn:
                return telegram.manejar_anulado(conn, texto, update_id=update_id)

        return {"recordar": recordar, "entregado": entregado, "anulado": anulado}

    def comandos_telegram(self):
        """Los cinco comandos que la agenda le declara al bot compartido.

        Si esta línea de `registry.py` se comenta, los comandos desaparecen con
        el módulo y el bot sigue arrancando (ADR 003, regla 1).
        """
        return telegram.comandos(self._conexion)

    def consultas_de_telegram(self):
        """Lo que el asistente puede leer de acá, sin escribir nada (S10).

        Cada tema envuelve una de las `queries()` del módulo: el hook no calcula
        nada nuevo ni toca la base, sólo le pone nombre y descripción a lo que la
        agenda ya sabe contestar. `leer` recibe el texto de la consulta —de ahí
        sale el mes pedido, si viene— y devuelve el texto que se le manda al
        usuario.

        El tema que un módulo no declara acá no se puede pedir: el vocabulario es
        cerrado y lo valida el intérprete antes de preguntar.
        """
        consultas = self.queries()

        def hoy(_texto: str) -> str:
            """Lo de hoy y lo atrasado: lo que se mira de un vistazo."""
            return consultas["de_hoy"]()["texto"]

        def mes(texto: str) -> str:
            """El mes pedido en la frase, o el de hoy si no dice cuál."""
            return consultas["del_mes"](_mes_pedido(texto))["texto"]

        return {
            "hoy": {"descripcion": "lo apuntado para hoy y lo atrasado", "leer": hoy},
            "mes": {"descripcion": "el mes entero, día por día", "leer": mes},
        }

    def _del_mes(self, texto: str) -> dict:
        """El mes completo, ya armado para la plantilla.

        Un `?mes=` que no se entiende vuelve al de hoy: la pantalla se abre con
        un valor raro en la barra de direcciones y un 500 por eso sería peor que
        mostrar el mes que el usuario vino a ver.
        """
        from core import recordatorios

        hoy = recordatorios.ahora()
        anio, mes = hoy.year, hoy.month
        encontrado = _MES.match((texto or "").strip())
        if encontrado is not None and 1 <= int(encontrado.group(2)) <= 12:
            anio, mes = int(encontrado.group(1)), int(encontrado.group(2))
        with self._conexion() as conn:
            return {
                "anio": anio,
                "mes": mes,
                "nombre": recordatorios.MESES[mes - 1],
                "texto": service.texto_del_mes(conn, anio, mes),
                "filas": service.filas_del_mes(conn, anio, mes, hoy=hoy.date()),
            }

    def _de_hoy(self) -> dict:
        """Lo de hoy y lo atrasado, como lo manda `/agenda`."""
        from core import recordatorios

        hoy = recordatorios.ahora().date()
        with self._conexion() as conn:
            return {
                "dia": hoy,
                "texto": service.texto_de_hoy(conn, hoy)
                or telegram.SIN_NADA_HOY,
            }

    def recibir_reaccion(self):
        """Lo que hace una reacción al mensaje de la agenda.

        El pulgar sobre la tarjeta del día marca entregado todo lo que esa
        tarjeta traía y seguía pendiente: es el gesto más corto que hay —abrir
        el chat, tocar el mensaje, elegir 👍— sin teclear un número.

        Cualquier otra reacción se ignora (`None`) y el bot no contesta nada:
        una reacción que no es una orden no merece un mensaje.
        """

        def reaccion(datos):
            if (datos.get("reaccion") or "") != REACCION_ENTREGADO:
                return None
            with self._conexion() as conn:
                filas = service.marcar_por_mensaje(conn, datos.get("message_id"))
            if not filas:
                return None
            if len(filas) == 1:
                return "✅ Entregado: " + filas[0]["titulo"]
            titulos = ", ".join(str(fila["titulo"]) for fila in filas)
            return f"✅ {len(filas)} entregas marcadas: {titulos}"

        return reaccion

    @contextmanager
    def _conexion(self):
        """Una conexión de verdad, venga directa o por gestor de contexto.

        El shell pasa el gestor `conexion()` —abre y cierra— y los tests pasan
        `lambda: conn` —una conexión abierta—. Se cierra sólo lo que abrimos.
        """
        dado = self._conn_provider()
        if hasattr(dado, "__enter__"):
            with dado as conn:
                yield conn
        else:
            yield dado
