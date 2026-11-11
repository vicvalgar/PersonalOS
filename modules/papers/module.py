"""Módulo Papers. Cumple el contrato del ADR 003.

Clasificación `internal` y no `private`: el resumen (T4) manda el abstract del
paper a un proveedor externo, así que el dato sale del equipo. `private`
significaría que nada sale de tus dispositivos, y sería mentira (ADR 002, regla
1). El router es quien lo hace cumplir.

Necesita LLM para el resumen, así que declara `ruta_sin_llm` (regla dura 7): sin
modelo el feed sigue listando los papers con su título, su abstract y su fuente;
lo único que falta es la síntesis.

El resumen (T4) no habla con ningún proveedor: arma el pedido, lo declara
`internal` y se lo pasa al router, que es quien decide si puede salir y deja
constancia de la llamada (ADR 002, reglas 1 y 5).
"""

from __future__ import annotations

import json
from typing import Callable

from core.module import ModuloBase

from . import service


def _autores(crudo) -> list[str]:
    """Los autores de la columna JSON, o una lista vacía.

    La tabla guarda los nombres como JSON porque una lista no cabe en una
    columna, y la plantilla no puede leer JSON sin un filtro que la app no tiene.
    Un JSON roto no puede tumbar el feed: la tarjeta se pinta sin autores, igual
    que una fila que no los trae.
    """
    try:
        nombres = json.loads(crudo or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(nombres, list):
        return []
    return [str(nombre) for nombre in nombres if str(nombre).strip()]


class Papers(ModuloBase):
    """Recibe un proveedor de conexión, no una conexión.

    FastAPI ejecuta los endpoints síncronos en un pool de hilos y una conexión
    SQLite no cruza hilos. Abrir una por consulta resuelve el problema y en
    SQLite cuesta nada.
    """

    # Lo que el módulo sigue haciendo sin modelo. `validar()` falla cerrado si
    # `necesita_llm` es True y esto falta: un módulo que no sabe vivir sin LLM no
    # puede declarar que lo necesita.
    ruta_sin_llm = (
        "El feed sigue listando los papers con su título, su abstract y su "
        "fuente; lo único que falta es la síntesis, y pedirla sin modelo devuelve "
        "el motivo en la misma pantalla."
    )

    def __init__(self, conn_provider: Callable[[], object]) -> None:
        super().__init__(
            nombre="papers",
            titulo="Papers",
            clasificacion="internal",
            necesita_llm=True,
            tablas=service.TABLAS,
            prefijo_tablas="papers",
        )
        self._conn_provider = conn_provider

    def queries(self):
        return {
            "feed": self.feed,
            "tarjetas": self.tarjetas,
            "estado": self.estado,
            "resumen": self.resumen,
        }

    def commands(self):
        """Escrituras por el contrato del ADR 003: idempotentes o nada.

        `refrescar` escribe, pero la clave natural `(fuente, id_externo)` mantiene
        la propiedad: dos refrescos seguidos dejan la tabla igual que uno.

        `resumir` también: `UNIQUE (paper_id)` hace que resumir dos veces el mismo
        paper deje una fila y no dos verdades sobre él. Lo que no es idempotente
        es la llamada al modelo —cuesta y puede decir otra cosa—, y por eso el
        botón es explícito y no se dispara solo.
        """
        return {"refrescar": self.refrescar, "resumir": self.resumir}

    def feed(self) -> list[dict]:
        """Los papers guardados, el más nuevo primero.

        Se lee de la tabla y no de memoria: el feed es lo que quedó guardado de
        la última consulta, y una caché vacía es una lista vacía. El motivo de
        ese vacío lo da `estado()`.
        """
        with self._conn_provider() as conn:
            return service.leer_feed(conn)

    def tarjetas(self) -> list[dict]:
        """El feed listo para pintar: una tarjeta por paper, el más nuevo primero.

        `feed()` devuelve las columnas de la tabla; la tarjeta es lo que la
        plantilla puede enseñar. La conversión se hace acá y no en el shell
        porque el formato de la columna es cosa del módulo: los autores están en
        JSON y la fecha llega con la hora de arXiv. El día que cambie cómo se
        guardan, cambia en un solo sitio.

        La fecha se queda con el día —`service._fecha` ya resuelve ese recorte y
        una fecha rota no levanta— porque la hora de arXiv no cambia ninguna
        decisión. El orden es el de `leer_feed`, y el abstract se entrega entero:
        recortarlo es cosa de la pantalla, que es quien sabe cuánto cabe.

        Cada tarjeta lleva el `id` del paper porque es lo único que el formulario
        de «Resumir» manda de vuelta: sin él, el POST no sabría qué paper
        resumir. Y lleva su resumen ya resuelto —texto y modelo, vacíos si no
        tiene— porque la tarjeta enseña una cosa o la otra, y cruzar dos listas
        en la plantilla sería pedirle a Jinja que sepa de ids.
        """
        with self._conn_provider() as conn:
            filas = service.leer_feed(conn)
        return [
            {
                "id": fila["id"],
                "titulo": fila["titulo"],
                "url": fila["url"],
                "autores": _autores(fila["autores"]),
                "publicado": service._fecha(fila["publicado"]),
                "abstract": fila["abstract"],
                "fuente": fila["fuente"],
                "resumen": fila["resumen"] or "",
                "resumen_modelo": fila["resumen_modelo"] or "",
            }
            for fila in filas
        ]

    def estado(self) -> str:
        """Por qué el feed está como está, en una frase.

        Lo decide el servicio: con la caché vacía es el motivo del vacío (S5) y
        con papers guardados dice cuántos hay y de cuándo son. El estado vacío
        lleva motivo porque una pantalla en blanco sin explicación es
        indistinguible de un módulo roto.
        """
        with self._conn_provider() as conn:
            return service.estado(conn)

    def resumen(self, paper_id: int) -> dict:
        """El resumen guardado de un paper, para la plantilla.

        Devuelve la forma vacía si todavía no tiene: la tarjeta decide con
        `texto` si enseña la síntesis o el botón de pedirla, y así la plantilla
        no tiene que preguntar dos veces por lo mismo.
        """
        with self._conn_provider() as conn:
            return service.resumen_de(conn, paper_id)

    def resumir(self, paper_id: int, *, router=None) -> dict:
        """Resume un paper de la caché y guarda su síntesis.

        `router` se inyecta para poder probar sin red y sin modelo, igual que el
        `transporte` del refresco. Cuando nadie lo pasa, el servicio construye el
        router real **con la conexión**: ADR 002, regla 5, cada llamada externa
        deja su fila en `router_tool_call_log`, y sin `conn` el abstract saldría
        del equipo sin dejar rastro.

        Idempotente por `UNIQUE (paper_id)`: resumir dos veces el mismo paper
        reemplaza la síntesis anterior en vez de acumular dos. Devuelve el texto
        y el modelo que lo escribió, o el motivo por el que no se pudo; nunca
        levanta, así que la ruta que lo llama sigue respondiendo (S5).
        """
        with self._conn_provider() as conn:
            return service.resumir(conn, paper_id, router=router)

    def refrescar(self, transporte=service.obtener_remoto) -> dict:
        """Pide el feed a arXiv y lo guarda en la caché.

        `transporte` se inyecta para poder probar sin red, igual que el `buscador`
        del Clima: recibe la URL y el plazo, y devuelve el Atom.

        Idempotente: la clave natural `(fuente, id_externo)` convierte el segundo
        refresco en una actualización, así que dos llamadas seguidas no duplican
        filas. Devuelve lo justo para que la pantalla lo diga —cuántos vinieron,
        cuántos eran nuevos y cuántos hay en total— o el motivo por el que no se
        pudo. Sin red el módulo no se rompe: dice por qué (S5), y la caché se
        queda como estaba.
        """
        resultado = service.consultar(transporte=transporte)
        if resultado["motivo"]:
            with self._conn_provider() as conn:
                return {
                    "ok": False,
                    "recibidos": 0,
                    "nuevos": 0,
                    "total": service.total(conn),
                    "motivo": resultado["motivo"],
                }

        with self._conn_provider() as conn:
            guardado = service.guardar(conn, resultado["papers"])
        return {
            "ok": True,
            "recibidos": len(resultado["papers"]),
            **guardado,
            "motivo": "",
        }
