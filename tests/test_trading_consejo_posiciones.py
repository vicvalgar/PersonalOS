"""El consejo de la cartera entera: un veredicto por posición y el resumen.

Lo que se fija acá son las reglas de T6 (S1, S5), no el camino feliz:

  - **Un veredicto por posición**, con las tres palabras de S1 y su motivo. Una
    posición no puede recibir el veredicto de otra: la clave del lote es la suya
    y los informes de cada una van en su bloque.
  - **Una posición que no se puede analizar no se tira ni se le inventa un
    veredicto.** Vuelve con su motivo —«serie insuficiente: 1 de 20 cierres» para
    los fondos, «es una posición declarada» para el efectivo y lo gestionado— y
    el resumen la cuenta.
  - **El resumen es aritmética**, no otra llamada al modelo: la concentración, la
    moneda y cuántas posiciones cayeron en cada palabra salen de los pesos
    reales, y la suma de las tres categorías cierra con el total.
  - **Dos monedas no se suman sin tipo de cambio.** Cada una suma sólo las suyas
    y la que no se pudo convertir no recibe peso, ni un 0 %.
  - **Nunca lanza.** Una cartera ilegible, un debate que falla o un router que
    revienta vuelven con su `error` en español y el resto del resultado.

Todo pasa por la interfaz pública (`service.consejo_posiciones`). El router es un
doble con guion y las tres fuentes de red son transportes falsos: ningún test
toca la red ni llama a un LLM. Las posiciones se siembran con `registrar`,
`mapear` y `guardar_cierres` del módulo Cartera, no con SQL a mano: así el valor
y el peso salen de las reglas de verdad y lo que se afirma en el resumen es lo
que la pantalla de Cartera mostraría.
"""

from __future__ import annotations

import json
import sqlite3
from collections import namedtuple
from datetime import date, timedelta
from decimal import Decimal

import pytest

from core import db
from core.router import Resultado, Uso
from modules.markets.service import TABLAS as TABLAS_MARKETS
from modules.markets.service import (
    Operacion,
    guardar_cierres,
    guardar_precio,
    mapear,
    registrar,
)
from modules.trading import fundamentales, noticias, sentimiento
from modules.trading import service as s

# Lo que `guardar_cierres` sabe guardar: fecha, precio y, si la fuente los trajo,
# el máximo y el mínimo. Acá no hacen falta, pero la forma es la del módulo.
Cierre = namedtuple("Cierre", "fecha precio maximo minimo")


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, s.TABLAS + TABLAS_MARKETS)
    return c


def sembrar(conn, instrumento: str, clase: str, ticker: str = "",
            clase_mapeo: str | None = None, cierres: int = 30,
            precio: str = "10", cantidad: str = "2", precio_compra: str = "5",
            moneda: str = "EUR") -> None:
    """Una posición real de la cartera, con su mapeo, sus cierres y su precio.

    `ticker` vacío es el caso de un fondo: su NAV se guarda bajo el ISIN y no
    está mapeado a nada (L9). `clase_mapeo` existe porque `mapear` valida contra
    el vocabulario de Cartera, que no tiene `indice`.
    """
    registrar(conn, Operacion(
        fecha="2026-01-02", instrumento=instrumento, clase=clase,
        tipo="compra", cantidad=Decimal(cantidad), precio=Decimal(precio_compra),
        moneda=moneda,
    ))
    if ticker:
        mapear(conn, instrumento, ticker, clase_mapeo or clase, moneda)
    if cierres:
        inicio = date(2026, 1, 1)
        guardar_cierres(conn, instrumento, [
            Cierre(
                (inicio + timedelta(days=i)).isoformat(),
                Decimal(precio) + Decimal(i) / Decimal(4),
                None, None,
            )
            for i in range(cierres)
        ])
    guardar_precio(conn, instrumento, Decimal(precio), moneda)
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

    Devuelve los tres dobles para poder afirmar sobre las peticiones que
    salieron de verdad: el consejo de la cartera no puede esconder cuántas hizo.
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


# --- Doble del router --------------------------------------------------------


def ok(texto: str, entrada: int = 10, salida: int = 20) -> Resultado:
    """Un resultado bueno, con su uso medido."""
    return Resultado(
        ok=True,
        respuesta=texto,
        uso=Uso(prompt_tokens=entrada, completion_tokens=salida),
        proveedor="mistral",
        modelo="mistral-large-latest",
        clasificacion="public",
    )


class RouterFalso:
    """Un router con guion: devuelve lo que se le dio, en orden, y se acuerda.

    Guarda cada `Peticion` para poder afirmar sobre el texto que se habría
    enviado. Si el guion se acaba, revienta: una llamada de más es un fallo del
    módulo, no algo que el doble deba tapar.
    """

    def __init__(self, guion: list) -> None:
        self.guion = list(guion)
        self.peticiones: list = []

    def enviar(self, peticion, *, escalado=None):  # noqa: ANN001, ANN201
        self.peticiones.append(peticion)
        if not self.guion:
            raise AssertionError(
                f"llamada de más al router: van {len(self.peticiones)}"
            )
        siguiente = self.guion.pop(0)
        if isinstance(siguiente, BaseException):
            raise siguiente
        return siguiente


def guion(respuesta: str, entrada: int = 10, salida: int = 20) -> list:
    """Las cuatro etapas del debate de un lote: toro, oso, riesgo y gestor."""
    return [
        ok("El argumento alcista sale de los informes del lote.", entrada, salida),
        ok("El argumento bajista también, y rebate al alcista.", entrada, salida),
        ok("El riesgo está en lo que los informes no dicen.", entrada, salida),
        ok(respuesta, entrada, salida),
    ]


def bloques(contexto: str) -> dict[str, str]:
    """El contexto partido por rótulo: clave -> el cuerpo de su bloque.

    Es la única forma de probar que los informes de una posición no se
    escribieron bajo el rótulo de otra.
    """
    salida: dict[str, str] = {}
    for parte in contexto.split("=== INSTRUMENTO ")[1:]:
        clave, _, cuerpo = parte.partition(" ===")
        salida[clave.strip()] = cuerpo
    return salida


# --- Una posición ------------------------------------------------------------


def test_una_sola_posicion_analizable_da_un_veredicto_con_su_motivo_y_su_clase(
    conn, monkeypatch
):
    """S1: la posición sale con su palabra, su porqué y la clase que la sostiene."""
    sembrar(conn, "NVDA", "accion", "NVDA")
    instalar(monkeypatch)
    router = RouterFalso(guion("NVDA: vender — el cierre y la tendencia acompañan."))

    salida = s.consejo_posiciones(conn, router=router)

    assert salida["error"] == ""
    assert len(salida["posiciones"]) == 1
    entrada = salida["posiciones"][0]
    assert entrada["instrumento"] == "NVDA"
    assert entrada["ticker"] == "NVDA"
    # La clase es la de la evidencia que se pidió, no el estado de la serie.
    assert entrada["clase"] == "accion"
    assert entrada["clase_analisis"] == "accion"
    assert entrada["veredicto"] == "vender"
    assert entrada["motivo"] == "el cierre y la tendencia acompañan"
    assert entrada["auditado"] is True
    assert entrada["respaldado"] is True
    assert entrada["error"] == ""
    # Una llamada por etapa para el lote entero (S4), no una por posición.
    assert len(router.peticiones) == 4
    assert salida["uso"] == {"entrada": 40, "salida": 80, "llamadas": 4}
    assert salida["proveedor"] == "mistral"
    assert salida["modelo"] == "mistral-large-latest"
    # Lo que se debate son datos públicos: no hay posición en el prompt (S1).
    assert [p.clasificacion for p in router.peticiones] == ["public"] * 4


def test_un_fondo_con_serie_suficiente_recibe_su_veredicto_bajo_su_isin(conn):
    """El NAV de un fondo se guarda bajo el ISIN y no está mapeado a un ticker.

    Si el técnico buscara el mapeo, este fondo diría «no está mapeado» sobre una
    serie que sí existe (L9). La clave del lote es el ISIN, y su clase sólo pide
    técnico: un fondo no presenta cuentas ante la SEC ni tiene redes (T3).
    """
    sembrar(conn, "IE00BYX5MX67", "fondo", cierres=30)
    router = RouterFalso(guion(
        "IE00BYX5MX67: comprar — la tendencia de su serie acompaña."
    ))

    salida = s.consejo_posiciones(conn, router=router)

    entrada = salida["posiciones"][0]
    assert entrada["clase"] == "fondo"
    assert entrada["veredicto"] == "comprar"
    assert entrada["motivo"] == "la tendencia de su serie acompaña"
    assert entrada["respaldado"] is True
    # El técnico leyó la serie del ISIN: su bloque lo dice con las 30 cierres.
    assert "IE00BYX5MX67 (IE00BYX5MX67): 30 cierres" in router.peticiones[0].contexto
    # Y las tres etapas que un fondo no pide lo dicen, en vez de quedar vacías.
    assert "No se pidió" in router.peticiones[0].contexto


# --- Varias posiciones -------------------------------------------------------


def test_varias_posiciones_dan_un_veredicto_cada_una_y_ninguno_cruzado(
    conn, monkeypatch
):
    """Cada veredicto es del ticker que lo pidió, y su bloque trae sus informes."""
    sembrar(conn, "NVDA", "accion", "NVDA")
    sembrar(conn, "MSFT", "accion", "MSFT")
    sembrar(conn, "PLTR", "accion", "PLTR")
    instalar(monkeypatch)
    router = RouterFalso(guion(
        "NVDA: vender — el margen se comprime.\n"
        "MSFT: comprar — el flujo de caja libre sostiene el múltiplo.\n"
        "PLTR: mantener — el crecimiento ya está en el precio."
    ))

    salida = s.consejo_posiciones(conn, router=router)

    assert salida["error"] == ""
    por = {entrada["instrumento"]: entrada for entrada in salida["posiciones"]}
    # El orden es el de la cartera, que ordena por instrumento.
    assert list(por) == ["MSFT", "NVDA", "PLTR"]
    assert por["NVDA"]["veredicto"] == "vender"
    assert por["NVDA"]["motivo"] == "el margen se comprime"
    assert por["MSFT"]["veredicto"] == "comprar"
    assert por["MSFT"]["motivo"] == "el flujo de caja libre sostiene el múltiplo"
    assert por["PLTR"]["veredicto"] == "mantener"
    assert por["PLTR"]["motivo"] == "el crecimiento ya está en el precio"

    # Ninguno de los tres motivos aparece bajo otro ticker.
    for ticker, entrada in por.items():
        for otro, ajena in por.items():
            if otro != ticker:
                assert ajena["motivo"] not in entrada["motivo"]

    # Tres posiciones, una llamada por etapa: el ahorro de S4 sigue en pie.
    assert len(router.peticiones) == 4
    assert salida["uso"]["llamadas"] == 4

    # Cada instrumento va en su bloque, con su propio informe técnico adentro.
    partido = bloques(router.peticiones[0].contexto)
    assert set(partido) == {"MSFT", "NVDA", "PLTR"}
    for ticker in partido:
        assert f"{ticker} ({ticker}): 30 cierres" in partido[ticker]
        for otro in partido:
            if otro != ticker:
                assert f"{otro} ({otro}): 30 cierres" not in partido[ticker]


def test_dos_posiciones_con_la_misma_clave_no_se_pisan(conn, monkeypatch):
    """Un veredicto por clave no se puede atribuir a dos instrumentos.

    `AAA` está mapeado al ticker `ZZZ` y hay un fondo sin mapeo llamado `ZZZ`:
    los dos caen en la misma clave del lote. La segunda no entra al debate y lo
    dice, en vez de recibir el consejo de la otra.
    """
    sembrar(conn, "AAA", "accion", "ZZZ")
    sembrar(conn, "ZZZ", "fondo", cierres=30)
    instalar(monkeypatch)
    router = RouterFalso(guion("ZZZ: mantener — el cierre no cambió de tendencia."))

    salida = s.consejo_posiciones(conn, router=router)

    por = {entrada["instrumento"]: entrada for entrada in salida["posiciones"]}
    assert por["AAA"]["veredicto"] == "mantener"
    assert por["ZZZ"]["veredicto"] == ""
    assert "no se debatió" in por["ZZZ"]["motivo"]
    assert "«ZZZ»" in por["ZZZ"]["motivo"]
    assert "AAA" in por["ZZZ"]["motivo"]
    assert salida["resumen"]["total"] == 2
    assert salida["resumen"]["con_veredicto"] == 1
    assert salida["resumen"]["sin_veredicto"] == 1


# --- Lo que no se puede analizar ---------------------------------------------


def test_un_fondo_con_serie_insuficiente_vuelve_sin_analizar_y_se_cuenta(
    conn, monkeypatch
):
    """Trece fondos con un cierre cada uno: «no analizado, serie insuficiente»."""
    sembrar(conn, "NVDA", "accion", "NVDA")
    sembrar(conn, "IE00BYX5MX67", "fondo", cierres=1)
    instalar(monkeypatch)
    router = RouterFalso(guion("NVDA: mantener — el cierre no cambió de tendencia."))

    salida = s.consejo_posiciones(conn, router=router)

    por = {entrada["instrumento"]: entrada for entrada in salida["posiciones"]}
    fondo = por["IE00BYX5MX67"]
    # La clase dice lo que la posición es; el estado, por qué no hay veredicto.
    assert fondo["clase"] == "fondo"
    assert fondo["clase_analisis"] == "sin_serie"
    assert fondo["analizable"] is False
    assert fondo["veredicto"] == ""
    assert "serie insuficiente: 1 de 20 cierres" in fondo["motivo"]
    assert fondo["auditado"] is False
    assert fondo["respaldado"] is False
    # Y está contado: la cartera tiene dos posiciones, no una.
    assert salida["resumen"]["total"] == 2
    assert salida["resumen"]["sin_analizar"] == 1
    assert salida["resumen"]["analizables"] == 1
    # No se le pidió nada al modelo por él: el lote fue sólo de NVDA.
    assert len(router.peticiones) == 4
    assert "IE00BYX5MX67" not in router.peticiones[0].contexto


def test_el_efectivo_y_lo_gestionado_vuelven_sin_analizar_con_su_propio_motivo(
    conn, monkeypatch
):
    """Una posición declarada no cotiza: no hay serie que analizar, y se dice."""
    sembrar(conn, "NVDA", "accion", "NVDA")
    sembrar(conn, "Efectivo", "efectivo", cierres=0)
    sembrar(conn, "Revolut Robo-advisor", "gestionado", cierres=0)
    instalar(monkeypatch)
    router = RouterFalso(guion("NVDA: comprar — el cierre acompaña."))

    salida = s.consejo_posiciones(conn, router=router)

    por = {entrada["instrumento"]: entrada for entrada in salida["posiciones"]}
    for declarada in ("Efectivo", "Revolut Robo-advisor"):
        assert por[declarada]["veredicto"] == ""
        assert por[declarada]["analizable"] is False
        assert por[declarada]["clase_analisis"] == "sin_serie"
        assert "declarada" in por[declarada]["motivo"]
    assert "efectivo" in por["Efectivo"]["motivo"]
    assert "gestionado" in por["Revolut Robo-advisor"]["motivo"]
    # El motivo es el de cada una: no es el mismo cartel para todo.
    assert por["Efectivo"]["motivo"] != por["Revolut Robo-advisor"]["motivo"]
    assert salida["resumen"]["sin_analizar"] == 2
    assert salida["resumen"]["total"] == 3


def test_una_posicion_cuyas_etapas_fallaron_todas_no_se_manda_al_modelo(
    conn, monkeypatch
):
    """Cuatro «sin datos» no son un informe: el modelo sólo podría rellenarlos.

    Es el guard de L10, y acá se fuerza el fallo de la única etapa que un fondo
    pide, que es el caso real: un fondo cuyo técnico no pudo leer su serie.
    """
    sembrar(conn, "IE00BYX5MX67", "fondo", cierres=30)
    router = RouterFalso([])

    def revienta(*args, **kwargs):  # noqa: ANN002, ANN003
        raise RuntimeError("la base no contestó")

    monkeypatch.setattr(s, "_etapa_tecnico", revienta)

    salida = s.consejo_posiciones(conn, router=router)

    entrada = salida["posiciones"][0]
    assert entrada["analizable"] is True
    assert entrada["veredicto"] == ""
    assert "no se debatió" in entrada["motivo"]
    assert "la base no contestó" in entrada["motivo"]
    assert salida["resumen"]["sin_veredicto"] == 1
    # Ni una llamada al modelo: no hay nada que debatir.
    assert router.peticiones == []


# --- La auditoría ------------------------------------------------------------


def test_un_veredicto_que_su_auditoria_no_respalda_se_marca_y_se_cuenta(
    conn, monkeypatch
):
    """El veredicto se conserva, pero no se da por respaldado: la cifra no está.

    `9999,99` no aparece en ninguno de los cuatro informes de NVDA, así que la
    auditoría de cifras lo marca. El veredicto se queda —es lo que se pidió— y
    `respaldado` dice la verdad.
    """
    sembrar(conn, "NVDA", "accion", "NVDA")
    instalar(monkeypatch)
    router = RouterFalso(guion("NVDA: comprar — el objetivo de 9999,99 queda cerca."))

    salida = s.consejo_posiciones(conn, router=router)

    entrada = salida["posiciones"][0]
    assert entrada["veredicto"] == "comprar"
    assert entrada["auditado"] is True
    assert entrada["respaldado"] is False
    # La cifra inventada está dicha con su nombre, no escondida en un contador.
    assert "9999,99" in entrada["auditoria_cifras"]
    assert "1 sin respaldo" in entrada["auditoria_cifras"]
    assert salida["resumen"]["sin_respaldo"] == 1
    assert salida["resumen"]["respaldados"] == 0
    assert salida["resumen"]["con_veredicto"] == 1


# --- El resumen --------------------------------------------------------------


def test_el_resumen_cuenta_las_palabras_las_no_analizadas_y_las_sin_respaldo(
    conn, monkeypatch
):
    """Las cuentas del resumen salen de las posiciones y cierran con el total."""
    sembrar(conn, "NVDA", "accion", "NVDA")
    sembrar(conn, "MSFT", "accion", "MSFT")
    sembrar(conn, "IE00BYX5MX67", "fondo", cierres=1)
    sembrar(conn, "Efectivo", "efectivo", cierres=0)
    instalar(monkeypatch)
    router = RouterFalso(guion(
        "NVDA: vender — el margen se comprime.\n"
        "MSFT: comprar — el objetivo de 4321,00 queda cerca."
    ))

    salida = s.consejo_posiciones(conn, router=router)
    resumen = salida["resumen"]

    assert resumen["total"] == 4
    assert resumen["analizables"] == 2
    assert resumen["sin_analizar"] == 2
    assert resumen["por_veredicto"] == {"comprar": 1, "mantener": 0, "vender": 1}
    assert resumen["con_veredicto"] == 2
    assert resumen["sin_veredicto"] == 0
    assert resumen["respaldados"] == 1
    assert resumen["sin_respaldo"] == 1
    assert resumen["sin_auditar"] == 0
    # La aritmética cierra: una posición está en una y sólo una de las tres.
    assert resumen["total"] == (
        resumen["sin_analizar"] + resumen["sin_veredicto"] + resumen["con_veredicto"]
    )
    assert sum(resumen["por_veredicto"].values()) == resumen["con_veredicto"]
    assert resumen["respaldados"] + resumen["sin_respaldo"] + resumen["sin_auditar"] == (
        resumen["con_veredicto"]
    )


def test_la_concentracion_y_la_moneda_salen_de_los_pesos_reales(conn, monkeypatch):
    """NVDA vale 3 × 100 = 300 y MSFT 4 × 50 = 200: NVDA pesa 60 %."""
    sembrar(conn, "NVDA", "accion", "NVDA", precio="100", cantidad="3")
    sembrar(conn, "MSFT", "accion", "MSFT", precio="50", cantidad="4")
    instalar(monkeypatch)
    router = RouterFalso(guion(
        "NVDA: vender — el cierre ya lo descuenta.\n"
        "MSFT: mantener — el cierre no cambió de tendencia."
    ))

    salida = s.consejo_posiciones(conn, router=router)
    resumen = salida["resumen"]

    assert resumen["concentracion"] == {
        "instrumento": "NVDA", "ticker": "NVDA", "peso": Decimal("60.0"),
    }
    assert resumen["monedas"] == [{
        "moneda": "EUR",
        "posiciones": 2,
        "valor": Decimal("500.00"),
        "peso": Decimal("100.0"),
    }]


def test_dos_monedas_no_se_suman_sin_tipo_de_cambio(conn, monkeypatch):
    """Cada moneda suma sólo las suyas, y la que no se convierte no recibe peso.

    Sumar 300 EUR y 200 USD daría 500, que es un número plausible y falso. Sin
    tipo de cambio guardado, el dólar no tiene peso —ni un 0 %— y la
    concentración sale del único peso real.
    """
    sembrar(conn, "NVDA", "accion", "NVDA", precio="100", cantidad="3")
    sembrar(conn, "AAPL", "accion", "AAPL", precio="50", cantidad="4", moneda="USD")
    instalar(monkeypatch)
    router = RouterFalso(guion(
        "NVDA: vender — el cierre ya lo descuenta.\n"
        "AAPL: comprar — el flujo de caja libre sostiene el múltiplo."
    ))

    salida = s.consejo_posiciones(conn, router=router)
    monedas = {m["moneda"]: m for m in salida["resumen"]["monedas"]}

    assert set(monedas) == {"EUR", "USD"}
    assert monedas["EUR"]["valor"] == Decimal("300.00")
    assert monedas["USD"]["valor"] == Decimal("200.00")
    # Ni una suma de las dos: el total no existe porque no hay tasa.
    assert all(m["valor"] != Decimal("500.00") for m in monedas.values())
    assert monedas["EUR"]["peso"] == Decimal("100.0")
    assert monedas["USD"]["peso"] is None
    assert monedas["EUR"]["posiciones"] == 1
    assert monedas["USD"]["posiciones"] == 1
    assert salida["resumen"]["concentracion"]["instrumento"] == "NVDA"


# --- Lo que falla ------------------------------------------------------------


def test_una_cartera_ilegible_vuelve_con_su_error_y_no_lanza(conn):
    """Sin las tablas de Cartera no hay cartera: se dice, no se inventa vacía."""
    conn.execute("DROP TABLE markets_operacion")
    router = RouterFalso([])

    salida = s.consejo_posiciones(conn, router=router)

    assert salida["posiciones"] == []
    assert "no se pudo leer la cartera" in salida["error"]
    assert salida["resumen"]["total"] == 0
    assert salida["resumen"]["por_veredicto"] == {
        "comprar": 0, "mantener": 0, "vender": 0,
    }
    # Sin cartera no se le pidió nada al modelo.
    assert router.peticiones == []


def test_un_router_que_revienta_no_lanza_y_deja_las_posiciones_sin_veredicto(
    conn, monkeypatch
):
    """El fallo del debate se dice y el resto del resultado vuelve igual."""
    sembrar(conn, "NVDA", "accion", "NVDA")
    instalar(monkeypatch)
    router = RouterFalso([RuntimeError("sin ruta al host")])

    salida = s.consejo_posiciones(conn, router=router)

    assert "debate" in salida["error"]
    assert "sin ruta al host" in salida["error"]
    entrada = salida["posiciones"][0]
    assert entrada["veredicto"] == ""
    assert entrada["auditado"] is False
    assert entrada["respaldado"] is False
    assert "no hay veredicto que auditar" in entrada["motivo"]
    assert salida["resumen"]["con_veredicto"] == 0
    assert salida["resumen"]["sin_veredicto"] == 1
    assert salida["resumen"]["total"] == 1


def test_el_router_por_defecto_se_construye_con_la_conexion(conn, monkeypatch):
    """ADR 006 §1: un router sin `conn` no deja fila en `router_tool_call_log`.

    El debate de la cartera no escala hoy —lo que se debate es `public`—, pero el
    router se construye igual con la conexión: el día que algo escale, la fila
    del escalado está escrita y el pedido se puede auditar después.
    """
    sembrar(conn, "NVDA", "accion", "NVDA")
    instalar(monkeypatch)
    visto: dict = {}
    router = RouterFalso(guion("NVDA: mantener — el cierre no cambió de tendencia."))

    def fabrica(conexion=None):
        visto["conn"] = conexion
        return router

    monkeypatch.setattr(s, "_router_por_defecto", fabrica)

    salida = s.consejo_posiciones(conn)

    assert visto["conn"] is conn
    assert salida["posiciones"][0]["veredicto"] == "mantener"


def test_un_hasta_ilegible_se_dice_y_el_consejo_sale_igual(conn, monkeypatch):
    """Una fecha mal escrita no se ignora en silencio: se dice y se sigue."""
    sembrar(conn, "NVDA", "accion", "NVDA")
    instalar(monkeypatch)
    router = RouterFalso(guion("NVDA: mantener — el cierre no cambió de tendencia."))

    salida = s.consejo_posiciones(conn, router=router, hasta="9 de noviembre")

    assert "'hasta' no es una fecha ISO" in salida["error"]
    assert salida["posiciones"][0]["veredicto"] == "mantener"
