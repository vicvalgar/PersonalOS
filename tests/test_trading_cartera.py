"""El consejo sobre la cartera: por el router, con escalado explícito y honesto.

Lo que se fija acá son las reglas de L13, no el camino feliz:

  - **La clasificación es `private` y no se toca.** Ni `internal` ni `public` para
    que pase: el pedido declara lo que lleva, y si el router lo rechaza se dice.
  - **El camino preferido es el local.** Si el modelo local contesta, no se
    escala nada, ni siquiera con `escalar=True`: el escalado es un plan B, no un
    fallback automático.
  - **Sin `escalar`, un rechazo no se escala.** La sección lleva el rechazo y el
    texto dice que escalar es una decisión del usuario. Una llamada, no dos.
  - **Con `escalar`, se reintenta una vez** con
    `Escalado(modo="payload_completo", confirmar=True)` y la misma petición, y la
    sección se guarda marcada `escalado: True`.
  - **Sin `incluir_cartera` no se pide nada.** El módulo sigue siendo de sólo
    datos públicos y el número de peticiones no cambia.
  - **Una posición no es un cero.** Si el usuario no tiene el ticker, el prompt lo
    dice; no escribe cantidades en cero como si fuera una tenencia.
  - **Nunca lanza.** Un router que revienta vuelve como error en español.

Todo pasa por la interfaz pública (`service.analizar`, `service.consejo_cartera`,
`service.posicion`, `service.informe` y el `command` del módulo). El router es un
doble con guion y las tres fuentes de red son transportes falsos: ningún test
toca la red ni llama a un LLM.
"""

from __future__ import annotations

import json
import sqlite3
import urllib.error
from datetime import date, timedelta
from decimal import Decimal

import pytest

from core import db
from core.router import Resultado, Uso
from modules.markets.service import TABLAS as TABLAS_MARKETS
from modules.markets.service import Operacion, guardar_precio, mapear, registrar
from modules.trading import fundamentales, noticias, sentimiento
from modules.trading import service as s
from modules.trading.module import Analisis


# --- Base de datos -----------------------------------------------------------


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, s.TABLAS + TABLAS_MARKETS)
    return c


def sembrar_instrumento(conn, instrumento: str = "NVDA", ticker: str = "NVDA",
                        n: int = 30, precio: str = "10") -> None:
    """Un instrumento mapeado, con `n` cierres y un precio actual.

    Los cierres suben de 0,25 en 0,25 para que el último sea predecible y el
    técnico tenga algo que decir sin depender de la aritmética de indicadores.
    """
    mapear(conn, instrumento, ticker, "accion", "EUR")
    inicio = date(2026, 1, 1)
    for i in range(n):
        cierre = Decimal(precio) + Decimal(i) / Decimal(4)
        conn.execute(
            "INSERT INTO markets_precio_historial "
            "(instrumento, fecha, precio, maximo, minimo) VALUES (?,?,?,?,?)",
            (
                instrumento,
                (inicio + timedelta(days=i)).isoformat(),
                str(cierre),
                str(cierre + 1),
                str(cierre - 1),
            ),
        )
    conn.commit()


def sembrar_cartera(conn) -> None:
    """Dos posiciones en euros: NVDA vale 300 y MSFT 200, así que NVDA pesa 60 %.

    Se siembra con `registrar` y `guardar_precio` del módulo Cartera, no con SQL
    a mano: así el coste medio y el peso salen de las reglas de verdad, y lo que
    se afirma en el prompt es lo que la pantalla de Cartera mostraría.
    """
    sembrar_instrumento(conn, "NVDA", "NVDA")
    sembrar_instrumento(conn, "MSFT", "MSFT")
    registrar(conn, Operacion(
        fecha="2026-01-02", instrumento="NVDA", clase="accion", tipo="compra",
        cantidad=Decimal("2"), precio=Decimal("100"),
    ))
    registrar(conn, Operacion(
        fecha="2026-01-02", instrumento="MSFT", clase="accion", tipo="compra",
        cantidad=Decimal("2"), precio=Decimal("100"),
    ))
    guardar_precio(conn, "NVDA", Decimal("150"))
    guardar_precio(conn, "MSFT", Decimal("100"))
    conn.commit()


# --- Fakes de las fuentes externas -------------------------------------------

TICKERS_SEC = {"0": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA Corporation"}}

HECHOS_SEC = {
    "cik": 1045810,
    "entityName": "NVIDIA Corporation",
    "facts": {
        "us-gaap": {
            "Assets": {"units": {"USD": [
                {"end": "2026-09-27", "val": 320272000000, "filed": "2026-10-31"},
            ]}},
            "NetIncomeLoss": {"units": {"USD": [
                {"start": "2025-09-28", "end": "2026-09-27", "val": 95000000000,
                 "filed": "2026-10-31"},
            ]}},
        }
    },
}

NOTICIAS_YAHOO = {"news": [
    {"title": "Nvidia sube tras los resultados", "publisher": "Reuters",
     "link": "https://example.com/a", "providerPublishTime": 1794000000},
]}

FLUJO_STOCKTWITS = {"messages": [
    {"body": "$NVDA free cash flow", "created_at": "2026-11-08T20:59:38Z",
     "user": {"username": "oniv2k"},
     "entities": {"sentiment": {"basic": "Bullish"}}},
]}


class TransporteFalso:
    """Transporte inyectado: devuelve el cuerpo que corresponda a la URL."""

    def __init__(self, respuestas: dict[str, str]):
        self.respuestas = respuestas
        self.llamadas: list[str] = []

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        self.llamadas.append(url)
        for fragmento, cuerpo in self.respuestas.items():
            if fragmento in url:
                return cuerpo
        raise AssertionError(f"URL no prevista en el test: {url}")


def instalar(monkeypatch) -> tuple:
    """Sustituye el transporte HTTP de las tres fuentes de red.

    Devuelve los tres dobles para poder contar las peticiones que salieron: el
    `llamadas` del informe es la suma de las de red y las del router, y se afirma
    sobre lo que de verdad se llamó, no sobre una estimación.
    """
    sec = TransporteFalso({
        "company_tickers.json": json.dumps(TICKERS_SEC),
        "companyfacts": json.dumps(HECHOS_SEC),
    })
    yahoo = TransporteFalso({
        "v1/finance/search": json.dumps(NOTICIAS_YAHOO),
    })
    twits = TransporteFalso({
        "streams/symbol": json.dumps(FLUJO_STOCKTWITS),
    })
    monkeypatch.setattr(fundamentales, "TransporteHTTP", lambda: sec)
    monkeypatch.setattr(noticias, "TransporteHTTP", lambda: yahoo)
    monkeypatch.setattr(sentimiento, "TransporteHTTP", lambda: twits)
    return sec, yahoo, twits


def _de_red(red: tuple) -> int:
    """Las peticiones que salieron a las fuentes, contadas por los dobles."""
    return sum(len(transporte.llamadas) for transporte in red)


# --- Doble del router --------------------------------------------------------


def ok(texto: str, entrada: int = 10, salida: int = 20,
       clasificacion: str = "private") -> Resultado:
    """Un resultado bueno, con su uso medido."""
    return Resultado(
        ok=True,
        respuesta=texto,
        uso=Uso(prompt_tokens=entrada, completion_tokens=salida),
        proveedor="local-pc",
        modelo="Qwen3.6-35B-A3B",
        clasificacion=clasificacion,
    )


def rechazo(motivo: str = "no hay ningún proveedor local disponible para 'private'"
            ) -> Resultado:
    """Un rechazo del router: `ok=False`, sin uso y con su motivo."""
    return Resultado(ok=False, error=f"RECHAZADO: {motivo}", clasificacion="private")


CONSEJO = "Con los informes y tu posición: mantén la posición y no amplíes."


def debate_completo() -> list:
    return [
        ok("El cierre sostiene el argumento alcista.", clasificacion="public"),
        ok("El riesgo es real, aunque los informes no lo cuantifican.",
           clasificacion="public"),
        ok("Lo que puede salir mal es que el dato no se sostenga.",
           clasificacion="public"),
        ok("La postura es esperar.\n\nRating: Mantener", clasificacion="public"),
    ]


class RouterFalso:
    """Un router con guion: devuelve lo que se le dio, en orden, y se acuerda.

    Guarda cada `(Peticion, Escalado)` para poder afirmar sobre la clasificación
    declarada y sobre si se escaló. Si el guion se acaba, revienta: una llamada de
    más es un fallo del módulo, no algo que el doble deba tapar.
    """

    def __init__(self, guion: list):
        self.guion = list(guion)
        self.llamadas: list[tuple] = []

    def enviar(self, peticion, *, escalado=None):  # noqa: ANN001, ANN201
        self.llamadas.append((peticion, escalado))
        if not self.guion:
            raise AssertionError(
                f"llamada de más al router: van {len(self.llamadas)}"
            )
        siguiente = self.guion.pop(0)
        if isinstance(siguiente, BaseException):
            raise siguiente
        return siguiente

    @property
    def peticiones(self) -> list:
        return [peticion for peticion, _ in self.llamadas]

    @property
    def escalados(self) -> list:
        return [escalado for _, escalado in self.llamadas]

    @property
    def textos(self) -> list[str]:
        """Todo lo que se habría enviado: pregunta y contexto de cada pedido."""
        return [f"{p.pregunta}\n\n{p.contexto}" for p in self.peticiones]

    def del_consejo(self) -> list:
        """Las peticiones del consejo: las que declaran `private`."""
        return [p for p in self.peticiones if p.clasificacion == "private"]


def analizar(conn, monkeypatch, guion=None, **kw) -> tuple:
    """Un `analizar` con los fakes puestos y el router a mano."""
    red = instalar(monkeypatch)
    router = RouterFalso(debate_completo() if guion is None else guion)
    datos = s.analizar("NVDA", conn=conn, router=router, **kw)
    return datos, router, red


# --- El ayudante que lee la cartera ------------------------------------------


def test_la_posicion_sale_de_la_cartera_con_su_peso(conn):
    sembrar_cartera(conn)

    posicion = s.posicion(conn, "NVDA")

    assert posicion["tiene"] is True
    assert posicion["cantidad"] == Decimal("2")
    assert posicion["coste_medio"] == Decimal("100.0000")
    assert posicion["valor"] == Decimal("300.00")
    assert posicion["peso"] == Decimal("60.0")
    assert posicion["error"] == ""


def test_no_tener_el_ticker_no_es_tener_cero(conn):
    sembrar_cartera(conn)

    posicion = s.posicion(conn, "TSLA")

    assert posicion["tiene"] is False
    # Nada de ceros: no hay cantidad, ni coste, ni valor, ni peso que presentar.
    assert posicion["cantidad"] is None
    assert posicion["coste_medio"] is None
    assert posicion["valor"] is None
    assert posicion["peso"] is None


def test_una_cartera_ilegible_lo_dice_en_vez_de_fingir_una_posicion(conn):
    # Sin las tablas de Cartera (módulo desregistrado) no se puede leer nada.
    conn.execute("DROP TABLE markets_operacion")

    posicion = s.posicion(conn, "NVDA")

    assert posicion["tiene"] is False
    assert posicion["error"]
    assert "cartera" in posicion["error"].lower()


# --- El consejo, pedido directamente -----------------------------------------


def test_el_consejo_devuelve_siempre_la_misma_forma(conn):
    sembrar_cartera(conn)
    router = RouterFalso([ok(CONSEJO)])

    consejo = s.consejo_cartera(
        {"tecnico": "t", "fundamentales": "f", "noticias": "n", "sentimiento": "s"},
        s.posicion(conn, "NVDA"),
        router=router,
    )

    assert set(consejo) == {"texto", "escalado", "uso", "error"}
    assert consejo["texto"] == CONSEJO
    assert consejo["escalado"] is False
    assert consejo["error"] == ""
    assert consejo["uso"] == {"entrada": 10, "salida": 20, "llamadas": 1}


def test_el_prompt_lleva_la_posicion_y_los_cuatro_informes(conn):
    sembrar_cartera(conn)
    router = RouterFalso([ok(CONSEJO)])

    s.consejo_cartera(
        {
            "tecnico": "Último cierre: 17.2500.",
            "fundamentales": "NVIDIA Corporation: activos 320272000000.",
            "noticias": "Nvidia sube tras los resultados.",
            "sentimiento": "free cash flow",
        },
        s.posicion(conn, "NVDA"),
        router=router,
    )

    texto = router.textos[0]
    # La posición, con sus cuatro cifras.
    assert "NVDA" in texto
    assert "Cantidad: 2" in texto
    assert "Coste medio: 100.0000" in texto
    assert "Valor actual: 300.00" in texto
    assert "Peso en la cartera: 60.0" in texto
    # Y los cuatro informes, verbatim.
    assert "Último cierre: 17.2500." in texto
    assert "NVIDIA Corporation: activos 320272000000." in texto
    assert "Nvidia sube tras los resultados." in texto
    assert "free cash flow" in texto


def test_sin_posicion_el_prompt_lo_dice_y_no_inventa_ceros(conn):
    sembrar_cartera(conn)
    router = RouterFalso([ok(CONSEJO)])

    s.consejo_cartera(
        {"tecnico": "t", "fundamentales": "f", "noticias": "n", "sentimiento": "s"},
        s.posicion(conn, "TSLA"),
        router=router,
    )

    texto = router.textos[0]
    assert "TSLA" in texto
    assert "no tiene" in texto.lower()
    # Un cero presentado como tenencia sería mentir sobre la cartera.
    assert "Cantidad: 0" not in texto
    assert "Peso en la cartera: 0" not in texto


def test_el_consejo_no_lanza_si_el_router_revienta(conn):
    sembrar_cartera(conn)
    router = RouterFalso([RuntimeError("sin ruta al host")])

    consejo = s.consejo_cartera(
        {"tecnico": "t", "fundamentales": "f", "noticias": "n", "sentimiento": "s"},
        s.posicion(conn, "NVDA"),
        router=router,
    )

    assert consejo["escalado"] is False
    assert "sin ruta al host" in consejo["error"]
    assert consejo["texto"]


# --- Los interruptores de `analizar` ----------------------------------------


def test_sin_incluir_cartera_el_consejo_no_se_pide(conn, monkeypatch):
    sembrar_cartera(conn)

    datos, router, red = analizar(conn, monkeypatch)

    # Las cuatro del debate y nada más: el módulo sigue siendo de datos públicos.
    assert len(router.peticiones) == 4
    assert router.del_consejo() == []
    assert datos["secciones"]["consejo"] == ""
    assert datos["cartera_incluida"] is False
    assert datos["escalado"] is False
    # El coste medido tampoco cambió: las de red más las cuatro del debate.
    assert datos["llamadas"] == _de_red(red) + 4


def test_el_informe_sin_los_interruptores_es_el_de_antes(conn, monkeypatch):
    """Lo que ya hacía `analizar` sigue igual: mismas secciones, mismo coste."""
    sembrar_cartera(conn)

    datos, _, red = analizar(conn, monkeypatch)

    assert set(datos["secciones"]) == set(s.SECCIONES)
    assert datos["secciones"]["tecnico"].strip()
    assert datos["rating"] == "Mantener"
    assert datos["tokens_entrada"] == 40
    assert datos["tokens_salida"] == 80

    guardado = s.informe(conn, datos["id"])
    assert guardado["cartera_incluida"] is False
    assert guardado["escalado"] is False


def test_con_cartera_y_un_router_que_contesta_la_seccion_se_guarda(conn, monkeypatch):
    sembrar_cartera(conn)
    guion = debate_completo() + [ok(CONSEJO)]

    datos, router, red = analizar(conn, monkeypatch, guion=guion, incluir_cartera=True)

    assert len(router.peticiones) == 5
    assert datos["secciones"]["consejo"] == CONSEJO
    assert datos["cartera_incluida"] is True
    assert datos["escalado"] is False
    assert datos["error"] == ""
    # El consejo suma su uso y su llamada al coste medido del informe.
    assert datos["llamadas"] == _de_red(red) + 5
    assert datos["tokens_entrada"] == 50
    assert datos["tokens_salida"] == 100

    guardado = s.informe(conn, datos["id"])
    assert guardado["secciones"]["consejo"] == CONSEJO
    assert guardado["cartera_incluida"] is True
    assert guardado["escalado"] is False
    # El consejo nunca se escaló: el camino local contestó.
    assert router.escalados == [None] * 5


def test_con_escalar_pero_el_local_contesta_no_se_escala(conn, monkeypatch):
    """El camino preferido es el local: `escalar=True` no fuerza nada."""
    sembrar_cartera(conn)
    guion = debate_completo() + [ok(CONSEJO)]

    datos, router, red = analizar(conn, monkeypatch, guion=guion,
                             incluir_cartera=True, escalar=True)

    assert datos["secciones"]["consejo"] == CONSEJO
    assert datos["escalado"] is False
    assert len(router.peticiones) == 5
    assert router.escalados == [None] * 5


def test_sin_escalar_un_rechazo_de_private_se_guarda_y_no_se_escala(conn, monkeypatch):
    sembrar_cartera(conn)
    guion = debate_completo() + [rechazo()]

    datos, router, red = analizar(conn, monkeypatch, guion=guion, incluir_cartera=True)

    consejo = datos["secciones"]["consejo"]
    assert "RECHAZADO" in consejo
    assert "no hay ningún proveedor local disponible" in consejo
    # Escalar es una decisión del usuario, y el texto lo dice.
    assert "escalar" in consejo.lower()
    assert "decisión" in consejo.lower()
    assert datos["escalado"] is False
    assert datos["cartera_incluida"] is True
    # Una llamada, no dos: no se escaló por detrás.
    assert len(router.peticiones) == 5
    assert router.escalados == [None] * 5
    assert "consejo" in datos["error"]


def test_con_escalar_un_rechazo_se_reintenta_una_vez_y_se_guarda(conn, monkeypatch):
    sembrar_cartera(conn)
    guion = debate_completo() + [rechazo(), ok(CONSEJO, entrada=100, salida=200)]

    datos, router, red = analizar(conn, monkeypatch, guion=guion,
                             incluir_cartera=True, escalar=True)

    assert len(router.peticiones) == 6
    assert datos["secciones"]["consejo"] == CONSEJO
    assert datos["escalado"] is True
    assert datos["cartera_incluida"] is True
    assert datos["error"] == ""
    # El uso medido suma las dos llamadas: la rechazada no inventa tokens.
    assert datos["llamadas"] == _de_red(red) + 6
    assert datos["tokens_entrada"] == 140
    assert datos["tokens_salida"] == 280

    escalado = router.escalados[-1]
    assert escalado is not None
    assert escalado.modo == "payload_completo"
    assert escalado.confirmar is True
    # El reintento es el mismo pedido, con la misma clasificación declarada.
    assert router.peticiones[-1].clasificacion == "private"
    assert router.textos[-1] == router.textos[-2]

    guardado = s.informe(conn, datos["id"])
    assert guardado["escalado"] is True


def test_la_clasificacion_es_private_en_todas_las_llamadas_del_consejo(conn, monkeypatch):
    sembrar_cartera(conn)
    guion = debate_completo() + [rechazo(), ok(CONSEJO)]

    _, router, red = analizar(conn, monkeypatch, guion=guion,
                         incluir_cartera=True, escalar=True)

    # El debate sigue siendo `public` (S1); el consejo declara `private` en el
    # punto de origen y no se disfraza para pasar.
    assert [p.clasificacion for p in router.peticiones] == ["public"] * 4 + ["private"] * 2
    for peticion in router.del_consejo():
        assert peticion.clasificacion == "private"
        # Ni una pista de la posición en las clasificaciones: el guard no se toca.
        assert peticion.campos_clasificados == {}


def test_un_escalado_que_tambien_falla_lo_dice_y_no_marca_escalado(conn, monkeypatch):
    sembrar_cartera(conn)
    guion = debate_completo() + [rechazo(), rechazo("escalado imposible: sin clave")]

    datos, router, red = analizar(conn, monkeypatch, guion=guion,
                             incluir_cartera=True, escalar=True)

    consejo = datos["secciones"]["consejo"]
    assert "escalado imposible" in consejo
    assert datos["escalado"] is False
    assert len(router.peticiones) == 6


# --- La migración aditiva ----------------------------------------------------


def test_una_base_vieja_gana_las_dos_columnas_sin_perder_nada(conn, monkeypatch):
    """`trading_informe` sin `cartera_incluida` ni `escalado`: se añaden nulas.

    Es el mismo camino que usó Cartera para el máximo y el mínimo: `CREATE TABLE
    IF NOT EXISTS` no toca una tabla que ya existe, así que una base anterior se
    quedaría sin las columnas y el guardado fallaría.
    """
    conn.execute("DROP TABLE trading_seccion")
    conn.execute("DROP TABLE trading_informe")
    conn.execute(
        "CREATE TABLE trading_informe ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ticker TEXT NOT NULL, "
        "fecha TEXT NOT NULL, creado TEXT NOT NULL, "
        "rating TEXT NOT NULL DEFAULT '', proveedor TEXT NOT NULL DEFAULT '', "
        "modelo TEXT NOT NULL DEFAULT '', "
        "tokens_entrada INTEGER NOT NULL DEFAULT 0, "
        "tokens_salida INTEGER NOT NULL DEFAULT 0, "
        "llamadas INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '')"
    )
    conn.execute(
        "CREATE TABLE trading_seccion (informe_id INTEGER NOT NULL, "
        "seccion TEXT NOT NULL, texto TEXT NOT NULL, "
        "PRIMARY KEY (informe_id, seccion))"
    )
    sembrar_cartera(conn)

    datos, _, red = analizar(conn, monkeypatch, guion=debate_completo() + [ok(CONSEJO)],
                        incluir_cartera=True)
    guardado = s.informe(conn, datos["id"])

    assert guardado["ticker"] == "NVDA"
    assert guardado["cartera_incluida"] is True
    assert guardado["escalado"] is False
    assert guardado["secciones"]["consejo"] == CONSEJO
    assert s.informes(conn)[0]["cartera_incluida"] is True


# --- El módulo ---------------------------------------------------------------


def test_el_command_del_modulo_pasa_los_dos_interruptores(conn, monkeypatch):
    sembrar_cartera(conn)
    instalar(monkeypatch)
    router = RouterFalso(debate_completo() + [rechazo(), ok(CONSEJO)])
    modulo = Analisis(lambda: _Contexto(conn))

    resultado = modulo.analizar("NVDA", incluir_cartera=True, escalar=True,
                                router=router)

    assert resultado["ok"] is True
    assert resultado["secciones"]["consejo"] == CONSEJO
    assert resultado["escalado"] is True
    assert resultado["cartera_incluida"] is True
    # Y por defecto sigue siendo de sólo datos públicos.
    assert modulo.analizar("NVDA", router=RouterFalso(debate_completo()))["escalado"] is False


def test_el_command_devuelve_la_forma_con_las_dos_claves_cuando_falla(conn):
    modulo = Analisis(lambda: _Contexto(conn))

    datos = modulo.informe(999)

    assert datos["error"]
    assert datos["cartera_incluida"] is False
    assert datos["escalado"] is False


class _Contexto:
    """El gestor de contexto que el módulo espera de su proveedor."""

    def __init__(self, conn):
        self._conn = conn

    def __enter__(self):
        return self._conn

    def __exit__(self, *exc):  # noqa: ANN002, ANN003
        return False


def test_el_escalado_deja_fila_en_el_registro(conn):
    """ADR 006 §1 pide registro obligatorio: sin fila no hay nada que auditar.

    El router del consejo se construía sin `conn`, así que el escalado salía sin
    dejar rastro: el informe decía `escalado=1` y el registro no tenía una sola
    fila. Con `conn`, la fila queda con su modo y la clasificación anulada.
    """
    from core import config, db as _db
    from core import router as _rt
    from core.router import Escalado, Peticion, Router

    _db.inicializar(conn, _rt.TABLAS)

    class TransporteFalso:
        def salud(self, url, timeout, clave):
            return True

        def completar(self, solicitud):
            return {"choices": [{"message": {"content": "consejo"}}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 3}}

    router = Router.desde_config(
        config.cargar(), conn=conn, transporte=TransporteFalso(),
        entorno={"GEMINI_API_KEY_PAID": "clave-de-prueba"},
    )
    antes = conn.execute("SELECT COUNT(*) FROM router_tool_call_log").fetchone()[0]

    r = router.enviar(
        Peticion(pregunta="¿qué hago con mi posición?", clasificacion="private",
                 contexto="cantidad 10, coste medio 222.27"),
        escalado=Escalado(modo="payload_completo", confirmar=True),
    )

    despues = conn.execute("SELECT COUNT(*) FROM router_tool_call_log").fetchone()[0]
    assert r.ok, r.error
    assert despues == antes + 1, "el escalado no dejó fila en el registro"

    fila = conn.execute(
        "SELECT clasificacion, clasificacion_anulada, modo_escalado, hash_payload "
        "FROM router_tool_call_log ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert fila["clasificacion"] == "private"
    assert fila["clasificacion_anulada"] == "public"
    assert fila["modo_escalado"] == "payload_completo"
    assert fila["hash_payload"], "el hash es lo único que se guarda del payload"
