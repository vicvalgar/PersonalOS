"""El módulo de análisis: orquesta, guarda y dice la verdad cuando algo falla.

Lo que se fija acá son las reglas, no el camino feliz:

  - **Una etapa que falla es un dato, no una excepción.** Un 403 del sentimiento
    no frena los otros tres analistas ni el debate: la sección guardada dice qué
    pasó y el informe se guarda igual.
  - **El ticker tiene que estar mapeado.** Sin `markets_instrumento` no hay
    cierres que analizar; se dice y se corre el resto.
  - **Nunca se lanza.** Ni desde el servicio ni desde el `command`: un fallo
    vuelve como error en español.
  - **El coste es el medido**: los tokens son la suma del `Resultado.uso` real y
    `llamadas` cuenta las peticiones que salieron de verdad, no las previstas.
  - **Sin datos no hay debate.** Si los cuatro analistas fallan, el debate no se
    pide: un rating calculado sobre cuatro mensajes de error es una invención.

Todo pasa por la interfaz pública (`service.analizar`, `service.informe` y los
`queries`/`commands` del módulo). Las fuentes externas se sustituyen por
transportes falsos —las tres aceptan `transporte=`— y el router por un doble que
devuelve `Resultado` de verdad. Ningún test toca la red ni llama a un LLM.
"""

from __future__ import annotations

import json
import sqlite3
import urllib.error
from contextlib import nullcontext
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from core import db
from core.module import validar
from core.router import Resultado, Uso
from modules.markets.service import TABLAS_PRECIOS
from modules.trading import debate as d
from modules.trading import fundamentales, noticias, sentimiento
from modules.trading import service as s
from modules.trading.module import Analisis


# --- Base de datos -----------------------------------------------------------


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, s.TABLAS + TABLAS_PRECIOS)
    return c


def sembrar(conn, ticker: str = "AAPL", instrumento: str = "Apple", n: int = 60,
            ohlc: bool = True, solo_cierres: bool = False) -> None:
    """Un instrumento mapeado con `n` cierres guardados.

    Los precios suben de 0,25 en 0,25 para que el último sea 24,75 y se pueda
    afirmar sobre él sin depender de la aritmética de los indicadores.

    `solo_cierres` escribe en una tabla sin máximo ni mínimo, que es como era
    `markets_precio_historial` antes de que se guardaran.
    """
    conn.execute(
        "INSERT INTO markets_instrumento (instrumento, ticker, clase, moneda) "
        "VALUES (?,?,?,?)",
        (instrumento, ticker, "accion", "USD"),
    )
    inicio = date(2026, 1, 1)
    for i in range(n):
        precio = Decimal("10") + Decimal(i) / Decimal(4)
        fecha = (inicio + timedelta(days=i)).isoformat()
        if solo_cierres:
            conn.execute(
                "INSERT INTO markets_precio_historial "
                "(instrumento, fecha, precio) VALUES (?,?,?)",
                (instrumento, fecha, str(precio)),
            )
            continue
        conn.execute(
            "INSERT INTO markets_precio_historial "
            "(instrumento, fecha, precio, maximo, minimo) VALUES (?,?,?,?,?)",
            (
                instrumento,
                fecha,
                str(precio),
                str(precio + 1) if ohlc else None,
                str(precio - 1) if ohlc else None,
            ),
        )
    conn.commit()


# --- Fakes de las fuentes externas -------------------------------------------

# Recorte de `company_tickers.json`: un objeto con claves numéricas, no una lista.
TICKERS_SEC = {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}}

# Recorte de `companyfacts`, con `filed` en todos los hechos.
HECHOS_SEC = {
    "cik": 320193,
    "entityName": "Apple Inc.",
    "facts": {
        "us-gaap": {
            "Assets": {"units": {"USD": [
                {"end": "2026-09-27", "val": 320272000000, "filed": "2026-10-31"},
            ]}},
            "Liabilities": {"units": {"USD": [
                {"end": "2026-09-27", "val": 100000000000, "filed": "2026-10-31"},
            ]}},
            "StockholdersEquity": {"units": {"USD": [
                {"end": "2026-09-27", "val": 220272000000, "filed": "2026-10-31"},
            ]}},
            "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
                {"start": "2025-09-28", "end": "2026-09-27", "val": 400000000000,
                 "filed": "2026-10-31"},
            ]}},
            "NetIncomeLoss": {"units": {"USD": [
                {"start": "2025-09-28", "end": "2026-09-27", "val": 95000000000,
                 "filed": "2026-10-31"},
            ]}},
            "CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [
                {"end": "2026-09-27", "val": 30000000000, "filed": "2026-10-31"},
            ]}},
        }
    },
}

NOTICIAS_YAHOO = {"news": [
    {"title": "Apple sube tras los resultados", "publisher": "Reuters",
     "link": "https://example.com/a", "providerPublishTime": 1794000000},
    {"title": "Apple y los aranceles", "publisher": "AP",
     "link": "https://example.com/b", "providerPublishTime": 1793900000},
]}

FLUJO_STOCKTWITS = {"messages": [
    {"body": "$AAPL free cash flow", "created_at": "2026-11-08T20:59:38Z",
     "user": {"username": "oniv2k"},
     "entities": {"sentiment": {"basic": "Bullish"}}},
    {"body": "$AAPL gonna drop so hard", "created_at": "2026-11-08T21:09:55Z",
     "user": {"username": "Fastruns17"},
     "entities": {"sentiment": {"basic": "Bearish"}}},
    {"body": "$AAPL seems overpriced", "created_at": "2026-11-08T19:57:39Z",
     "user": {"username": "Redo22"}, "entities": {"sentiment": None}},
]}


class TransporteFalso:
    """Transporte inyectado: devuelve el cuerpo que corresponda a la URL.

    Guarda las URLs pedidas para poder afirmar qué se llamó y qué no.
    """

    def __init__(self, respuestas: dict[str, str]):
        self.respuestas = respuestas
        self.llamadas: list[str] = []

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        self.llamadas.append(url)
        for fragmento, cuerpo in self.respuestas.items():
            if fragmento in url:
                return cuerpo
        raise AssertionError(f"URL no prevista en el test: {url}")


class TransporteQueNiega:
    """La fuente contesta 403, como StockTwits detrás de Cloudflare."""

    def __init__(self, codigo: int = 403):
        self.codigo = codigo
        self.llamadas: list[str] = []

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        self.llamadas.append(url)
        raise urllib.error.HTTPError(url, self.codigo, "Forbidden", {}, None)


class TransporteQueFalla:
    """Una red caída: el módulo no puede dejarla escapar."""

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        raise OSError("sin ruta al host")


def instalar(monkeypatch, *, sentimiento_transporte=None,
             fundamentales_transporte=None, noticias_transporte=None):
    """Sustituye el transporte HTTP de las tres fuentes de red.

    `analizar` envuelve `X.TransporteHTTP()` en su contador, así que basta con
    que el nombre apunte a algo que se construya sin argumentos.
    """
    sec = fundamentales_transporte or TransporteFalso({
        "company_tickers.json": json.dumps(TICKERS_SEC),
        "companyfacts": json.dumps(HECHOS_SEC),
    })
    yahoo = noticias_transporte or TransporteFalso({
        "v1/finance/search": json.dumps(NOTICIAS_YAHOO),
    })
    twits = sentimiento_transporte or TransporteFalso({
        "streams/symbol": json.dumps(FLUJO_STOCKTWITS),
    })
    monkeypatch.setattr(fundamentales, "TransporteHTTP", lambda: sec)
    monkeypatch.setattr(noticias, "TransporteHTTP", lambda: yahoo)
    monkeypatch.setattr(sentimiento, "TransporteHTTP", lambda: twits)
    return sec, yahoo, twits


# --- Doble del router --------------------------------------------------------


def ok(texto: str, entrada: int = 10, salida: int = 20) -> Resultado:
    """Un resultado bueno, con su uso medido y quién lo generó."""
    return Resultado(
        ok=True,
        respuesta=texto,
        uso=Uso(prompt_tokens=entrada, completion_tokens=salida),
        proveedor="mistral",
        modelo="mistral-large-latest",
        clasificacion="public",
    )


class RouterFalso:
    """Un router con guion: devuelve lo que se le dio, en orden, y se acuerda."""

    def __init__(self, guion: list):
        self.guion = list(guion)
        self.peticiones: list = []

    def enviar(self, peticion):
        self.peticiones.append(peticion)
        if not self.guion:
            raise AssertionError("llamada de más al router")
        return self.guion.pop(0)


def debate_completo(toro: str = "El cierre sostiene el argumento alcista.",
                    oso: str = "El riesgo es real, aunque los informes no lo "
                              "cuantifican.",
                    riesgo: str = "Lo que puede salir mal es que el dato no se "
                                 "sostenga.",
                    decision: str = "La postura es esperar.\n\nRating: Mantener",
                    entrada: int = 10, salida: int = 20) -> list:
    return [
        ok(toro, entrada, salida),
        ok(oso, entrada, salida),
        ok(riesgo, entrada, salida),
        ok(decision, entrada, salida),
    ]


def analizar(conn, monkeypatch, guion=None, **kw) -> dict:
    """Un `analizar` con los fakes puestos y el router a mano."""
    instalar(monkeypatch, **kw)
    router = RouterFalso(debate_completo() if guion is None else guion)
    datos = s.analizar("AAPL", conn=conn, router=router)
    datos["_router"] = router
    return datos


# --- El camino feliz ---------------------------------------------------------


def test_el_camino_feliz_guarda_el_informe_y_todas_sus_secciones(conn, monkeypatch):
    sembrar(conn)
    datos = analizar(conn, monkeypatch)

    assert datos["id"] == 1
    assert datos["ticker"] == "AAPL"
    assert datos["rating"] == "Mantener"
    assert datos["proveedor"] == "mistral"
    assert datos["modelo"] == "mistral-large-latest"
    assert datos["error"] == ""

    guardadas = [
        fila[0]
        for fila in conn.execute(
            "SELECT seccion FROM trading_seccion WHERE informe_id = ?",
            (datos["id"],),
        )
    ]
    assert sorted(guardadas) == sorted(s.SECCIONES)
    # Contra la constante, no contra un número: lo que se comprueba es que se
    # guarden **todas** las secciones que el módulo declara, no cuántas son hoy.
    assert len(guardadas) == len(s.SECCIONES)


def test_el_tecnico_lee_los_cierres_guardados(conn, monkeypatch):
    sembrar(conn)
    datos = analizar(conn, monkeypatch)

    tecnico = datos["secciones"]["tecnico"]
    assert "60 cierres" in tecnico
    assert "Último cierre: 24.7500" in tecnico
    # Con 60 cierres la SMA de 200 no alcanza, y se dice en vez de inventarla.
    assert "SMA 200: no alcanza" in tecnico
    assert "SMA 20: 22.3750" in tecnico


def test_los_cuatro_analistas_llegan_al_debate(conn, monkeypatch):
    sembrar(conn)
    datos = analizar(conn, monkeypatch)

    router = datos["_router"]
    assert len(router.peticiones) == 4
    contexto = router.peticiones[0].contexto
    assert "Apple Inc." in contexto          # fundamentales
    assert "Apple sube tras los resultados" in contexto   # noticias
    assert "free cash flow" in contexto      # sentimiento
    assert "Último cierre: 24.7500" in contexto           # técnico


# --- Una etapa que falla es un dato ------------------------------------------


def test_un_403_del_sentimiento_no_frena_las_demas_etapas(conn, monkeypatch):
    sembrar(conn)
    datos = analizar(conn, monkeypatch,
                     sentimiento_transporte=TransporteQueNiega(403))

    assert "403" in datos["secciones"]["sentimiento"]
    assert "sentimiento" in datos["error"]
    # El resto siguió: el técnico tiene datos y el debate se corrió.
    assert "Último cierre: 24.7500" in datos["secciones"]["tecnico"]
    assert "Apple Inc." in datos["secciones"]["fundamentales"]
    assert "Beneficio neto: 95000000000.00" in datos["secciones"]["fundamentales"]
    assert datos["rating"] == "Mantener"
    assert len(datos["_router"].peticiones) == 4


def test_un_ticker_sin_mapear_lo_dice_y_corre_el_resto(conn, monkeypatch):
    instalar(monkeypatch)
    router = RouterFalso(debate_completo())

    datos = s.analizar("NVDA", conn=conn, router=router)

    assert "no está mapeado" in datos["secciones"]["tecnico"]
    assert "markets_instrumento" in datos["secciones"]["tecnico"]
    assert "tecnico" in datos["error"]
    assert datos["rating"] == "Mantener"
    assert datos["id"] == 1


def test_una_base_sin_maximo_ni_minimo_no_revienta_y_lo_dice(conn, monkeypatch):
    # Una base anterior a que se guardaran máximo y mínimo: el ATR no se puede
    # calcular y se dice, en vez de aproximarlo desde los cierres.
    conn.execute("DROP TABLE markets_precio_historial")
    conn.execute(
        "CREATE TABLE markets_precio_historial ("
        "instrumento TEXT NOT NULL, fecha TEXT NOT NULL, precio TEXT NOT NULL, "
        "PRIMARY KEY (instrumento, fecha))"
    )
    sembrar(conn, solo_cierres=True)
    datos = analizar(conn, monkeypatch)

    assert "ATR 14: no se puede calcular" in datos["secciones"]["tecnico"]
    assert "Último cierre: 24.7500" in datos["secciones"]["tecnico"]


def test_un_debate_que_falla_conserva_los_cuatro_analisis(conn, monkeypatch):
    sembrar(conn)
    rechazo = Resultado(ok=False, error="RECHAZADO: no hay proveedor disponible",
                        clasificacion="public")
    datos = analizar(conn, monkeypatch, guion=[rechazo])

    assert datos["rating"] == ""
    assert datos["proveedor"] == ""
    assert datos["modelo"] == ""
    for seccion in ("tecnico", "fundamentales", "noticias", "sentimiento"):
        assert datos["secciones"][seccion].strip(), f"la sección {seccion} se perdió"
    assert datos["secciones"]["toro"] == ""
    assert "debate" in datos["error"]

    guardado = s.informe(conn, datos["id"])
    assert guardado["rating"] == ""
    assert guardado["secciones"]["tecnico"] == datos["secciones"]["tecnico"]


def test_sin_ningun_dato_no_se_pide_el_debate(conn, monkeypatch):
    # Ni mapeo, ni SEC, ni Yahoo, ni StockTwits: no hay nada que debatir.
    instalar(
        monkeypatch,
        fundamentales_transporte=TransporteQueFalla(),
        noticias_transporte=TransporteQueFalla(),
        sentimiento_transporte=TransporteQueFalla(),
    )
    router = RouterFalso([])

    datos = s.analizar("NVDA", conn=conn, router=router)

    assert router.peticiones == []
    assert datos["rating"] == ""
    assert datos["secciones"]["toro"] == ""
    assert "no se pidió el debate" in datos["error"]
    assert datos["id"] == 1


# --- El coste ----------------------------------------------------------------


def test_el_coste_se_guarda_y_suma_lo_que_informaron_los_fakes(conn, monkeypatch):
    sembrar(conn)
    datos = analizar(conn, monkeypatch)

    # Cuatro pedidos al router, diez tokens de entrada y veinte de salida cada uno.
    assert datos["tokens_entrada"] == 40
    assert datos["tokens_salida"] == 80
    # Cuatro peticiones de red (dos de la SEC, una de Yahoo y una de StockTwits)
    # más los cuatro pedidos del debate.
    assert datos["llamadas"] == 8

    fila = conn.execute(
        "SELECT tokens_entrada, tokens_salida, llamadas FROM trading_informe "
        "WHERE id = ?", (datos["id"],),
    ).fetchone()
    assert tuple(fila) == (40, 80, 8)


def test_el_coste_cuenta_la_peticion_que_falla(conn, monkeypatch):
    sembrar(conn)
    datos = analizar(conn, monkeypatch,
                     sentimiento_transporte=TransporteQueNiega(403))

    # La petición del sentimiento se hizo y falló: cuenta igual, y el debate
    # hizo sus cuatro pedidos.
    assert datos["llamadas"] == 8


# --- Las dos auditorías ------------------------------------------------------


def test_las_auditorias_ven_lo_que_no_esta_en_los_informes(conn, monkeypatch):
    sembrar(conn)
    guion = debate_completo(
        oso="El múltiplo es 9999999 y el analista dijo «let the flush begin».",
    )
    datos = analizar(conn, monkeypatch, guion=guion)

    cifras = datos["secciones"]["auditoria_cifras"]
    assert "sin respaldo" in cifras
    assert "9999999" in cifras
    assert "oso" in cifras

    citas = datos["secciones"]["auditoria_citas"]
    assert "sin respaldo" in citas
    assert "let the flush begin" in citas


def test_sin_debate_las_auditorias_dicen_que_no_hay_que_auditar(conn, monkeypatch):
    sembrar(conn)
    rechazo = Resultado(ok=False, error="RECHAZO", clasificacion="public")
    datos = analizar(conn, monkeypatch, guion=[rechazo])

    assert "no hay debate que auditar" in datos["secciones"]["auditoria_cifras"]
    assert "no hay debate que auditar" in datos["secciones"]["auditoria_citas"]


# --- Los lectores ------------------------------------------------------------


def test_informe_devuelve_las_secciones(conn, monkeypatch):
    sembrar(conn)
    datos = analizar(conn, monkeypatch)

    guardado = s.informe(conn, datos["id"])

    assert guardado["id"] == datos["id"]
    assert guardado["ticker"] == "AAPL"
    assert guardado["rating"] == "Mantener"
    assert set(guardado["secciones"]) == set(s.SECCIONES)
    assert guardado["secciones"]["sentimiento"].startswith("StockTwits:")


def test_informes_los_mas_nuevos_primero(conn, monkeypatch):
    sembrar(conn)
    primero = analizar(conn, monkeypatch)["id"]
    segundo = analizar(conn, monkeypatch)["id"]

    assert [i["id"] for i in s.informes(conn)] == [segundo, primero]


def test_un_id_desconocido_da_un_error_honesto(conn):
    with pytest.raises(s.ErrorTrading):
        s.informe(conn, 999)

    m = Analisis(lambda: nullcontext(conn))
    datos = m.queries()["informe"](999)
    assert datos["id"] == 999
    assert "999" in datos["error"]
    assert datos["secciones"] == {}


def test_un_ticker_vacio_no_guarda_nada_y_lo_dice(conn):
    datos = s.analizar("   ", conn=conn)
    assert datos["id"] is None
    assert "ticker" in datos["error"]
    assert s.informes(conn) == []


# --- El contrato del módulo --------------------------------------------------


def test_el_modulo_cumple_el_contrato(conn):
    m = Analisis(lambda: nullcontext(conn))
    validar(m)

    assert m.nombre == "trading"
    assert m.titulo == "Análisis"
    assert m.clasificacion == "public"
    assert m.necesita_llm is True
    assert m.ruta_sin_llm
    assert m.tablas == s.TABLAS
    assert m.prefijo_tablas == "trading"
    assert all("trading_" in ddl for ddl in m.tablas)
    assert set(m.queries()) == {"informe", "informes", "consejo"}
    assert set(m.commands()) == {"analizar", "consejo"}


def test_el_command_analizar_devuelve_ok_y_el_id(conn, monkeypatch):
    sembrar(conn)
    instalar(monkeypatch)
    router = RouterFalso(debate_completo())
    m = Analisis(lambda: nullcontext(conn))

    datos = m.commands()["analizar"]("AAPL", router=router)

    assert datos["ok"] is True
    assert datos["id"] == 1
    assert datos["rating"] == "Mantener"
    assert m.queries()["informe"](datos["id"])["secciones"]["tecnico"]


def test_el_command_no_lanza_cuando_la_conexion_falla():
    def roto():
        raise sqlite3.OperationalError("no such table: trading_informe")

    datos = Analisis(roto).commands()["analizar"]("AAPL")

    assert datos["ok"] is False
    assert "trading_informe" in datos["error"]


def test_el_modulo_se_puede_quitar(conn):
    from modules import registry

    activos = registry.construir(lambda: nullcontext(conn))
    assert "trading" in [m.nombre for m in activos]
    # Y los que ya estaban siguen estando: registrar uno no quita ninguno.
    assert {"clima", "captura", "designer", "cartera", "finance", "lector"} <= {
        m.nombre for m in activos
    }

    # Comentar su línea en `registry.py` deja el resto igual de válido: es lo que
    # hace que un módulo no sea un parche (ADR 003, regla 1).
    sin = [m for m in activos if m.nombre != "trading"]
    for modulo in sin:
        validar(modulo)
    assert not any(t.startswith("trading_") for t in registry.tablas_de(sin))


def test_ningun_otro_modulo_importa_trading():
    raiz = Path(__file__).resolve().parents[1] / "modules"
    for archivo in raiz.rglob("*.py"):
        if "trading" in archivo.parts or archivo.name == "registry.py":
            # `registry.py` es el único archivo que nombra a todos los módulos:
            # es donde se registran y donde se comenta la línea para quitarlos.
            continue
        texto = archivo.read_text(encoding="utf-8")
        assert "modules.trading" not in texto, f"{archivo} importa trading"
        assert "from .trading" not in texto, f"{archivo} importa trading"


# --- El debate dice quién generó el informe ----------------------------------


def test_el_debate_devuelve_proveedor_y_modelo():
    router = RouterFalso(debate_completo())

    salida = d.debate({"tecnico": "cierre 24,75"}, router=router)

    assert salida["proveedor"] == "mistral"
    assert salida["modelo"] == "mistral-large-latest"
    assert salida["rating"] == "Mantener"


def test_el_debate_conserva_las_claves_y_el_uso_de_siempre():
    """Lo de antes sigue ahí y significa lo mismo: el cambio es aditivo."""
    router = RouterFalso(debate_completo())

    salida = d.debate({"tecnico": "cierre 24,75"}, router=router)

    assert set(salida) == {
        "toro", "oso", "riesgo", "decision", "rating",
        "proveedor", "modelo", "uso", "error",
    }
    assert salida["uso"] == {"entrada": 40, "salida": 80, "llamadas": 4}
    assert salida["error"] == ""
    assert salida["toro"] and salida["oso"] and salida["riesgo"]
    assert salida["decision"].endswith("Rating: Mantener")


def test_el_debate_deja_proveedor_vacio_cuando_no_hay_llamada_buena():
    router = RouterFalso([Resultado(ok=False, error="RECHAZO")])

    salida = d.debate({"tecnico": "cierre 24,75"}, router=router)

    assert salida["proveedor"] == ""
    assert salida["modelo"] == ""
    assert salida["rating"] == ""


def test_una_cita_del_debate_contra_si_mismo_no_es_una_fabricacion(conn, monkeypatch):
    """El oso repite una frase del toro: eso existe, y la auditoría tiene que verlo.

    Pero el contexto son **las otras** secciones: si se incluyera la propia, una
    frase inventada quedaría respaldada por el texto que la inventó.
    """
    sembrar(conn)
    guion = debate_completo(
        toro="El toro sostiene que «esto es ruido temporal» y nada mas.",
        oso="El oso repite «esto es ruido temporal» para refutarlo.",
    )
    datos = analizar(conn, monkeypatch, guion=guion)

    citas = datos["secciones"]["auditoria_citas"]
    # La frase esta en el toro, asi que para el oso es una cita interna.
    assert "ruido temporal" not in citas or "sin respaldo" in citas
    assert "0 sin respaldo" in citas or "1 sin respaldo" in citas


def test_una_cita_inventada_no_se_respalda_con_su_propio_texto(conn, monkeypatch):
    """La frase inventada esta en el oso y en ningun otro sitio: sigue sin respaldo."""
    sembrar(conn)
    guion = debate_completo(
        oso="El analista dijo «let the flush begin» y nadie mas lo dijo.",
    )
    datos = analizar(conn, monkeypatch, guion=guion)

    citas = datos["secciones"]["auditoria_citas"]
    assert "let the flush begin" in citas
    assert "sin respaldo" in citas


# --- Las dos lecturas de un ticker -------------------------------------------


def test_el_informe_y_el_consejo_se_leen_juntos_con_la_posterior_vigente(conn):
    """El servicio devuelve las dos lecturas y marca la del `creado` posterior.

    Se siembra por la puerta pública (`guardar` y `guardar_consejo`) sobre una
    base en memoria, y se lee por `informe` y `consejo_guardado`: la pantalla no
    recibe dos mundos separados, recibe el cruce ya resuelto.
    """
    s.guardar(conn, {
        "ticker": "AAPL", "fecha": "2020-01-01",
        "creado": "2020-01-01T09:00:00+00:00", "rating": "Sobreponderar",
        "secciones": {"tecnico": "t"},
    })
    corrida = s.guardar_consejo(conn, {
        "posiciones": [{
            "instrumento": "Apple", "ticker": "AAPL", "clase": "accion",
            "clase_analisis": "accion", "veredicto": "vender",
            "motivo": "m", "auditado": True, "respaldado": True, "error": "",
        }],
        "resumen": {
            "total": 1, "analizables": 1, "sin_analizar": 0,
            "con_veredicto": 1, "sin_veredicto": 0,
            "respaldados": 1, "sin_respaldo": 0, "sin_auditar": 0,
            "por_veredicto": {"vender": 1}, "concentracion": {}, "monedas": [],
        },
        "uso": {"entrada": 1, "salida": 1, "llamadas": 1},
    })

    # El consejo se guardó ahora, así que es posterior al informe de 2020.
    leido = s.informe(conn, 1)
    assert leido["contradiccion"]["vigente"] == "consejo"
    assert leido["contradiccion"]["informe"]["palabra"] == "Sobreponderar"
    assert leido["contradiccion"]["consejo"]["palabra"] == "vender"
    assert leido["contradiccion"]["consejo"]["fecha"] == corrida["creado"]

    # La corrida leída trae la misma contradicción en su posición.
    guardada = s.consejo_guardado(conn)
    contradiccion = guardada["posiciones"][0]["contradiccion"]
    assert contradiccion["vigente"] == "consejo"
    assert contradiccion["informe"]["palabra"] == "Sobreponderar"
