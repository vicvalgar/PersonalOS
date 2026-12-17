"""Módulo Análisis: el informe de mercado, con su coste y sus auditorías.

Clasificación `public`: **todo lo que entra es dato público** (S1). El ticker, los
cierres guardados, las cuentas de la SEC, los titulares y los mensajes de
StockTwits son de dominio público; no hay ninguna posición, cantidad ni importe
en el camino. Por eso el router lo deja salir a un proveedor externo, que es lo
que la clasificación declara en el punto de origen (ADR 002).

Necesita LLM: el debate (toro, oso, riesgo y gestor) es un modelo leyendo los
cuatro informes. La ruta sin LLM está escrita en `ruta_sin_llm` y es real: los
cuatro analistas, las dos auditorías y el coste de red se calculan igual; lo que
no hay es debate ni `rating`, y el informe lo dice.

El módulo **no habla con el proveedor**: el debate va por `core.router`, que
resuelve la clave y aplica la clasificación. Acá no se lee ninguna credencial ni
se abre ningún socket propio.

**Nunca lanza.** Un `command` devuelve `{"ok": True, ...}` o
`{"ok": False, "error": str}`; una `query` devuelve la misma forma con `error`
puesto en vez de reventar, porque la pantalla (T8) no tiene por qué envolver cada
llamada en un `try`.

**Dos pantallas y dos caminos que no se tocan.** `analizar` es un instrumento y
un informe; `correr_consejo` es la cartera entera y una corrida guardada. Mirar
la última corrida (`consejo`) no corre nada: leer no cuesta dinero y el modelo
sólo entra por el `command`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Callable

from core.module import ModuloBase

from . import service


# El orden en que se apilan las clases en la barra: de lo que más pesa a lo que
# menos, y las declaradas al final. Es el orden en que se lee una cartera.
ORDEN_CLASES = ("accion", "fondo", "materia", "cripto", "indice",
                "gestionado", "efectivo")

# Los meses en castellano, para la fecha de la foto del consejo. No se usa
# `strftime` con `%B`: depende del idioma del equipo y la pantalla está en
# castellano en todos los equipos.
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre")


def _fecha_local(creado: object) -> str:
    """La fecha de una corrida en hora del equipo y en palabras: «9 de noviembre».

    **La conversión se hace acá y no en la plantilla.** El `creado` se guarda en
    UTC con su zona y Jinja no sabe de zonas horarias: compararlo con la fecha
    del equipo sin convertir diría «ayer» de una corrida de las 00:30. Es la
    misma conversión que hace la app para el aviso de la corrida de hoy.

    **Sin año.** La foto se lee como se lee una foto —«del 9 de noviembre»— y el
    sello completo, con el año y la hora, sigue en la línea de metadatos de la
    corrida. Un `creado` que no se puede leer no inventa una fecha: vuelve vacío
    y la pantalla dice que no hay una fecha legible, en vez de poner una de
    mentira.
    """
    try:
        instante = datetime.fromisoformat(str(creado or "").replace("Z", "+00:00"))
    except ValueError:
        return ""
    if instante.tzinfo is not None:
        instante = instante.astimezone()
    return f"{instante.day} de {MESES[instante.month - 1]}"


def _composicion(posiciones: list) -> list:
    """Qué tiene la cartera, por clase, con el peso de cada una. En vivo.

    **Se lee de la cartera, no de la corrida.** Qué tienes es un hecho sobre la
    cartera y el consejo es un hecho sobre un análisis: si la composición saliera
    de la corrida, abrir la pantalla un lunes mostraría la cartera del viernes.

    **El peso puede faltar, y se dice.** Sin tipo de cambio guardado, una posición
    en otra moneda no tiene peso, y sumarle un cero sería mentir: la clase queda
    con `peso` en `None` y `sin_peso` diciendo cuántas posiciones no entraron en la
    cuenta. Es lo que pasa hoy con las 15 posiciones en dólares.
    """
    por_clase: dict[str, dict] = {}
    for p in posiciones:
        clase = str(p.get("clase") or "sin clase")
        fila = por_clase.setdefault(
            clase, {"clase": clase, "posiciones": 0, "peso": None, "sin_peso": 0}
        )
        fila["posiciones"] += 1
        peso = p.get("peso")
        if peso is None:
            fila["sin_peso"] += 1
        else:
            fila["peso"] = (fila["peso"] or 0) + peso

    orden = {clase: i for i, clase in enumerate(ORDEN_CLASES)}
    return sorted(
        por_clase.values(),
        key=lambda f: (orden.get(f["clase"], len(orden)), f["clase"]),
    )


def _redes(posiciones: list) -> dict:
    """Qué se puede decir de la lectura de redes con lo que la corrida guardó.

    S3 pide que la lectura de redes no se descarte, así que la pantalla la muestra
    siempre y, cuando no hay datos, dice por qué. Lo que la corrida guarda por
    posición son nueve campos y el informe de sentimiento no es uno de ellos
    (L14): no hay texto que pintar. Lo que sí se puede decir es a qué posiciones
    se les pidió esa lectura y a cuáles no, y eso lo decide `evidencia_para()`
    —la misma función que corre el análisis—, no una lista paralela acá.

    Las clases que no piden redes se agrupan por clase y en orden alfabético: dos
    corridas sobre la misma cartera tienen que decir lo mismo.
    """
    piden = 0
    con_veredicto = 0
    clases: list[str] = []
    sin_redes: dict[str, int] = {}
    for posicion in posiciones:
        clase = str(posicion.get("clase") or "")
        if "sentimiento" in service.evidencia_para(clase):
            piden += 1
            if clase and clase not in clases:
                clases.append(clase)
            if posicion.get("veredicto"):
                con_veredicto += 1
            continue
        sin_redes[clase] = sin_redes.get(clase, 0) + 1

    return {
        "piden": piden,
        "piden_clases": clases,
        "con_veredicto": con_veredicto,
        "no_piden": [
            {"clase": clase, "cuantas": cuantas}
            for clase, cuantas in sorted(sin_redes.items())
        ],
        "no_piden_total": sum(sin_redes.values()),
    }


class Analisis(ModuloBase):
    """Recibe un proveedor de conexión, no una conexión.

    FastAPI ejecuta los endpoints síncronos en un pool de hilos y una conexión
    SQLite no cruza hilos. Abrir una por consulta resuelve el problema y en
    SQLite cuesta nada.
    """

    # La ruta sin LLM, escrita donde `validar()` la encuentra (regla dura 7). No
    # es una promesa: es lo que hace `service.analizar` cuando el debate falla.
    ruta_sin_llm = (
        "Sin LLM el informe se genera igual: los cuatro analistas, las dos "
        "auditorías y el coste de red son aritmética y datos públicos. El debate "
        "no se corre, el rating queda vacío y el informe lo dice. El módulo no "
        "llama a ningún proveedor por su cuenta: el debate va por el router, que "
        "puede rechazarlo sin que nada se rompa."
    )

    def __init__(self, conn_provider: Callable[[], object]) -> None:
        super().__init__(
            nombre="trading",
            titulo="Análisis",
            clasificacion="public",
            necesita_llm=True,
            tablas=service.TABLAS,
            prefijo_tablas="trading",
        )
        self._conn_provider = conn_provider

    def _con(self, fn):
        """El proveedor entrega un gestor de contexto, no una conexión suelta.

        Así el módulo no cierra una conexión que no creó: en la app cada llamada
        abre y cierra la suya; en los tests se comparte una en memoria.
        """
        with self._conn_provider() as conn:
            return fn(conn)

    def queries(self):
        return {
            "informe": self.informe,
            "informes": self.informes,
            "consejo": self.consejo,
        }

    def commands(self):
        """Escrituras por el contrato del ADR 003.

        `analizar` no es idempotente por naturaleza: dos corridas son dos
        informes, con su fecha y su coste. La spec no define una clave natural y
        no se inventa una. `consejo` corre lo mismo sobre la cartera entera, y
        dos corridas son dos corridas por el mismo motivo.
        """
        return {
            "analizar": self.analizar,
            "consejo": self.correr_consejo,
        }

    def informe(self, informe_id: int) -> dict:
        """El informe con sus secciones.

        Un id desconocido devuelve la misma forma con `error` puesto y sin
        secciones: es un dato que falta, no una excepción que la pantalla tenga
        que atrapar.
        """
        try:
            return self._con(lambda conn: service.informe(conn, informe_id))
        except service.ErrorTrading as exc:
            return {
                "id": informe_id,
                "ticker": "",
                "fecha": "",
                "creado": "",
                "rating": "",
                "proveedor": "",
                "modelo": "",
                "tokens_entrada": 0,
                "tokens_salida": 0,
                "llamadas": 0,
                "error": str(exc),
                "cartera_incluida": False,
                "escalado": False,
                "secciones": {},
            }
        except Exception as exc:  # noqa: BLE001 - una query no tumba la pantalla
            return {
                "id": informe_id,
                "ticker": "",
                "fecha": "",
                "creado": "",
                "rating": "",
                "proveedor": "",
                "modelo": "",
                "tokens_entrada": 0,
                "tokens_salida": 0,
                "llamadas": 0,
                "error": f"no se pudo leer el informe {informe_id}: "
                         f"{type(exc).__name__}: {exc}",
                "cartera_incluida": False,
                "escalado": False,
                "secciones": {},
            }

    def informes(self) -> list[dict]:
        """Los informes guardados, el más nuevo primero. Sin secciones."""
        return self._con(service.informes)

    def consejo(self) -> dict:
        """La última corrida guardada del consejo, y qué decir de las redes.

        **Mirar no corre nada.** Devuelve lo que guardó T7, así que abrir la
        pantalla no llama a ningún modelo ni cuesta dinero: la corrida la escribe
        `correr_consejo()`, que es el único camino que le pide algo al proveedor.
        Sin corridas la forma vuelve con `id` en `None` y `error` en `""`: no hay
        nada que mostrar, y eso no es un problema.

        **`redes` se deriva acá y no en la pantalla.** S3 pide que la lectura de
        redes no se descarte, y la corrida guardada no la trae: guarda nueve
        campos por posición y el informe de sentimiento no es uno de ellos (L14).
        Lo que sí se puede decir es a qué posiciones se les pidió esa lectura
        —lo decide `evidencia_para()`, la misma función que corre el análisis— y
        a cuáles no. Si esa regla viviera también en la plantilla, el día que
        cambie una de las dos diría otra cosa que la otra.

        **`fecha_local` es la fecha de la foto, en palabras.** La corrida se
        guarda con su `creado` en UTC, y la pantalla tiene que decir «Esta foto
        es del 9 de noviembre» sin que la plantilla sepa de zonas horarias. Se
        deriva acá, junto al `creado` que la produce, y no se guarda: es una
        lectura del sello, no un dato nuevo de la corrida.

        **`en_cartera` es la cartera de hoy, en nombres.** La lista de «lo que
        tengo» (S2) sale de la corrida —es de donde sale el veredicto— y se
        recorta a lo que sigue en la cartera. Los nombres vienen de la **misma**
        lectura que la composición, así que la lista no pide una segunda foto de
        la cartera ni puede decir otra cosa que la barra que tiene al lado. Si la
        cartera no se pudo leer, `en_cartera` vuelve en `None`: la pantalla no
        recorta nada, porque la corrida es lo único que consta.

        **Los fondos y lo gestionado salen al leer (S4).** Una corrida guardada
        antes de S4 los tiene dentro y no se migra: se recortan acá, antes de
        `_redes`, porque esa lectura cuenta las mismas posiciones. Recortarlas
        después dejaría la tarjeta de redes diciendo trece fondos que la pantalla
        ya no pinta.
        """
        try:
            corrida = self._con(service.consejo_guardado)
        except Exception as exc:  # noqa: BLE001 - una query no tumba la pantalla
            return {
                "consejo": {
                    "id": None,
                    "error": "no se pudo leer la última corrida del consejo: "
                             f"{type(exc).__name__}: {exc}",
                    "fecha_local": "",
                },
                "redes": _redes([]),
                "composicion": [],
                "en_cartera": None,
            }
        # La composición se lee **en vivo**, no de la corrida: qué tiene la
        # cartera es un hecho sobre la cartera, no sobre el análisis, y tiene que
        # estar al día aunque el consejo sea de ayer. Es una lectura local: no
        # llama a ningún modelo ni sale a la red.
        try:
            viva = self._con(service.posiciones)
            vivas = list(viva.get("posiciones") or [])
            composicion = _composicion(vivas)
            en_cartera = [str(p.get("instrumento") or "") for p in vivas]
        except Exception:  # noqa: BLE001 - sin composición la pantalla sigue
            composicion = []
            en_cartera = None
        # S4: las referencias de mercado —BTC y Ethereum— no son posiciones. Se
        # separan antes de filtrar y de contar, para que el mapa, la cabecera, el
        # reparto y las redes salgan sólo de la cartera. La pantalla las pinta
        # aparte, con su veredicto y su motivo, sin contarlas como patrimonio.
        reales, referencias = service.separar_referencias(
            corrida.get("posiciones") or [], en_cartera
        )
        corrida = {**corrida, "posiciones": reales, "referencias": referencias}
        # S4: fuera del análisis, y fuera de lo que la pantalla cuenta. Se hace
        # acá —y no en la plantilla— para que el total del resumen, los cuadros
        # del mapa y la lectura de redes salgan todos de la misma lista.
        corrida = service.sin_fuera_de_analisis(corrida)
        # El resumen guardado no tiene la cuenta de referencias: se recalcula de
        # las que se acaban de separar, que es la verdad de esta corrida.
        resumen = dict(corrida.get("resumen") or {})
        resumen["referencias"] = len(referencias)
        corrida["resumen"] = resumen
        # La fecha de la foto, en las palabras del usuario. Se agrega acá y no en
        # la plantilla porque hay que convertir de UTC a la hora del equipo, y la
        # plantilla no sabe de zonas horarias.
        corrida["fecha_local"] = _fecha_local(corrida.get("creado"))
        return {
            "consejo": corrida,
            "redes": _redes(corrida.get("posiciones") or []),
            "composicion": composicion,
            "en_cartera": en_cartera,
        }

    def correr_consejo(self, *, rondas: int = 1, hasta: str | None = None,
                       incluir_cartera: bool = False, router=None) -> dict:
        """Corre el consejo de la cartera entera y lo guarda.

        **Dos actos y en este orden.** `consejo_posiciones()` calcula y
        `guardar_consejo()` escribe: el servicio no guarda por diseño —mirar no
        escribe—, así que guardar es el acto explícito de esta ruta. Los dos van
        sobre la misma conexión para que el escalado que registra el router y la
        corrida que se guarda caigan en la misma base (ADR 006 §1).

        **Una corrida sin posiciones no se guarda.** No es una corrida de la
        cartera: es una cartera que no se pudo leer, o una cartera vacía.
        Guardarla dejaría la última corrida en cero y taparía la anterior, que sí
        decía algo; se devuelve su `error` y la pantalla lo dice.

        `router` se inyecta sólo para probar sin red: en la app va `None` y el
        servicio construye el de verdad. Un fallo vuelve como `error`, nunca como
        excepción.
        """

        def correr(conn):
            corrida = service.consejo_posiciones(
                conn,
                router=router,
                rondas=rondas,
                hasta=hasta,
                incluir_cartera=incluir_cartera,
            )
            # S4: las referencias de mercado no son posiciones. Una cartera vacía
            # con BTC y ETH sigue sin ser una corrida de la cartera, y no se
            # guarda: taparía la última corrida que sí decía algo.
            if not any(
                not posicion.get("referencia")
                for posicion in corrida.get("posiciones") or []
            ):
                return None, corrida
            return service.guardar_consejo(conn, corrida), corrida

        try:
            guardado, corrida = self._con(correr)
        except Exception as exc:  # noqa: BLE001 - un command nunca lanza
            return {
                "ok": False,
                "error": "no se pudo correr el consejo de la cartera: "
                         f"{type(exc).__name__}: {exc}",
            }

        if guardado is None:
            return {
                "ok": False,
                "error": corrida.get("error")
                or "la cartera no tiene ninguna posición: no hay nada que aconsejar",
            }
        if guardado.get("id") is None:
            return {
                "ok": False,
                "error": guardado.get("error") or "no se guardó la corrida",
            }
        return {"ok": True, "id": guardado["id"]}

    def analizar(self, ticker: str, *, incluir_cartera: bool = False,
                 escalar: bool = False, hasta: str | None = None,
                 rondas: int = 1, router=None) -> dict:
        """Corre el análisis de un ticker y lo guarda.

        `incluir_cartera` agrega el consejo sobre la posición del usuario y
        `escalar` autoriza **un** reintento explícito de ese pedido al proveedor
        externo si el modelo local no está (L13). Los dos van apagados por
        defecto: sin ellos el módulo sigue siendo de sólo datos públicos y no lee
        la cartera. `escalar` sin `incluir_cartera` no hace nada, porque no hay
        pedido que escalar.

        `router` se inyecta sólo para probar sin red: en la app va `None` y el
        debate construye el router de verdad. Un fallo vuelve como `error`, nunca
        como excepción.
        """
        try:
            datos = self._con(
                lambda conn: service.analizar(
                    ticker, conn=conn, router=router, hasta=hasta, rondas=rondas,
                    incluir_cartera=incluir_cartera, escalar=escalar,
                )
            )
        except Exception as exc:  # noqa: BLE001 - un command nunca lanza
            return {
                "ok": False,
                "error": f"no se pudo analizar {ticker}: {type(exc).__name__}: {exc}",
            }

        if datos.get("id") is None:
            # Se corrió el análisis pero no se pudo guardar: no hay informe que
            # devolver, y presentar uno sin id sería mentir.
            return {"ok": False, "error": datos.get("error") or "no se guardó el informe"}
        return {"ok": True, **datos}
