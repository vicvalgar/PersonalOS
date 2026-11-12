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

La nota (T5) va al vault, en una carpeta que el módulo posee y no el usuario
(regla dura 3). Los vaults llegan por el constructor, como en Captura y en el
Designer: el módulo no lee `vaults.yaml` por su cuenta (ADR 005).
"""

from __future__ import annotations

from typing import Callable

from core.module import ModuloBase

from . import service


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

    def __init__(
        self, conn_provider: Callable[[], object], vaults: tuple = ()
    ) -> None:
        """`vaults` con valor por defecto para que `Papers(conn_provider)` siga.

        Es la misma forma que Captura y el Designer: la tupla de vaults la pasa
        el registro desde `config.vaults`. Sin vaults el módulo funciona igual y
        sólo la nota (T5) contesta con el motivo, que es lo que mantiene la
        propiedad de S6: borrar la línea del registro no rompe nada, y un módulo
        que se puede construir sin vaults tampoco.
        """
        super().__init__(
            nombre="papers",
            titulo="Papers",
            clasificacion="internal",
            necesita_llm=True,
            tablas=service.TABLAS,
            prefijo_tablas="papers",
        )
        self._conn_provider = conn_provider
        self._vaults = vaults

    def _vault(self):
        """El vault general, que es el cerebro y el destino de la nota (ADR 005)."""
        for v in self._vaults:
            if v.nombre == "general":
                return v
        return self._vaults[0] if self._vaults else None

    def queries(self):
        return {
            "feed": self.feed,
            "tarjetas": self.tarjetas,
            "estado": self.estado,
            "resumen": self.resumen,
            "niveles": self.niveles,
            "notas": self.notas,
        }

    def commands(self):
        """Escrituras por el contrato del ADR 003: idempotentes o nada.

        `refrescar` escribe, pero la clave natural `(fuente, id_externo)` mantiene
        la propiedad: dos refrescos seguidos dejan la tabla igual que uno.

        `resumir` también: `UNIQUE (paper_id, nivel)` hace que resumir dos veces
        el mismo nivel deje una fila y no dos verdades sobre él, y que regenerar
        el básico no toque el avanzado ni el experto. Lo que no es idempotente es
        la llamada al modelo —cuesta y puede decir otra cosa—, y por eso el botón
        es explícito y no se dispara solo.

        `guardar_nota` lo es por el nombre del archivo, que sale del id del
        paper: guardar dos veces el mismo paper deja una nota, no dos.
        """
        return {
            "refrescar": self.refrescar,
            "resumir": self.resumir,
            "guardar_nota": self.guardar_nota,
        }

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

        Cada tarjeta lleva el `id` del paper porque es lo único que los
        formularios de «Resumir» mandan de vuelta —el nivel va en su propio
        campo oculto—: sin él, el POST no sabría qué paper resumir. Y lleva sus
        lecturas ya resueltas, por nivel, porque la tarjeta enseña las que hay y
        ofrece las que faltan; cruzar dos listas en la plantilla sería pedirle a
        Jinja que sepa de ids y de niveles.
        """
        with self._conn_provider() as conn:
            filas = service.leer_feed(conn)
        return [
            {
                "id": fila["id"],
                "titulo": fila["titulo"],
                "url": fila["url"],
                "autores": service.autores_de(fila),
                "publicado": service._fecha(fila["publicado"]),
                "abstract": fila["abstract"],
                "fuente": fila["fuente"],
                "resumenes": fila["resumenes"],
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

    def niveles(self) -> list[dict]:
        """Las tres lecturas, con su nombre y para quién es cada una.

        La pantalla pinta los niveles que existen y ofrece los que faltan, y
        necesita el nombre y la línea que dice para qué sirve cada uno: sin ella,
        «Básico» y «Experto» son dos etiquetas que no dicen qué cambia entre una
        y otra. La lista vive en el servicio y no en la plantilla para que la
        tarjeta, la nota y el pedido no puedan discrepar sobre cuáles hay.
        """
        return [dict(nivel) for nivel in service.NIVELES]

    def resumen(self, paper_id: int, nivel: str = service.NIVEL_POR_DEFECTO) -> dict:
        """La lectura guardada de un nivel, para la plantilla.

        Devuelve la forma vacía si todavía no tiene: la tarjeta decide con
        `texto` si enseña la lectura o el botón de pedirla, y así la plantilla
        no tiene que preguntar dos veces por lo mismo.
        """
        with self._conn_provider() as conn:
            return service.resumen_de(conn, paper_id, nivel)

    def resumir(
        self,
        paper_id: int,
        *,
        nivel: str = service.NIVEL_POR_DEFECTO,
        router=None,
    ) -> dict:
        """Escribe la lectura de un nivel y la guarda.

        `router` se inyecta para poder probar sin red y sin modelo, igual que el
        `transporte` del refresco. Cuando nadie lo pasa, el servicio construye el
        router real **con la conexión**: ADR 002, regla 5, cada llamada externa
        deja su fila en `router_tool_call_log`, y sin `conn` el abstract saldría
        del equipo sin dejar rastro.

        Idempotente por `UNIQUE (paper_id, nivel)`: resumir dos veces el mismo
        nivel reemplaza la lectura anterior en vez de acumular dos, y no toca los
        otros niveles. Devuelve el texto y el modelo que lo escribió, o el motivo
        por el que no se pudo; nunca levanta, así que la ruta que lo llama sigue
        respondiendo (S5).
        """
        with self._conn_provider() as conn:
            return service.resumir(conn, paper_id, nivel=nivel, router=router)

    def notas(self) -> dict:
        """Qué papers ya tienen su nota en el vault, por id y con su ruta.

        Lo decide el servicio: sin vault, o con un vault que no está en este
        equipo, es un diccionario vacío y no un error (S5). La tarjeta lo usa
        para enseñar la marca y para saber si el botón guarda o actualiza.
        """
        vault = self._vault()
        with self._conn_provider() as conn:
            return service.notas_guardadas(conn, vault.ruta if vault else None)

    def guardar_nota(self, paper_id: int) -> dict:
        """Escribe la nota del paper en la carpeta que el módulo posee (S4).

        Idempotente: el nombre del archivo sale del id del paper, así que dos
        llamadas dejan una nota con la última síntesis en vez de dos.

        Nunca levanta. Sin vault configurado, con el vault ausente o con un
        disco que no deja escribir, devuelve el motivo y la ruta sigue
        respondiendo (S5, ADR 003 regla 1). La raíz se pasa al servicio tal cual
        aunque el vault no esté: el motivo tiene que decir cuál falta, y «no hay
        vaults configurados» sería mentira si lo que pasa es que no está el
        disco.
        """
        vault = self._vault()
        with self._conn_provider() as conn:
            return service.guardar_nota(conn, vault.ruta if vault else None, paper_id)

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
