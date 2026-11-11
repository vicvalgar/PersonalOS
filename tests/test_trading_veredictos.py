"""Los veredictos por posición, guardados para que la pantalla no los recalcule.

Lo que se fija acá son las reglas de T7 (S1), no el camino feliz:

  - **Una corrida es una corrida.** Dos corridas son dos corridas, igual que dos
    análisis son dos informes: la segunda no pisa a la primera, y leer devuelve
    la última entera.
  - **Leer devuelve la última, no una mezcla.** Un veredicto de una corrida vieja
    no puede aparecer al lado del resumen de una nueva.
  - **Cada veredicto guarda lo que la pantalla necesita**: instrumento, ticker
    (vacío en un fondo), clase, clase de análisis, la palabra, el motivo, si se
    auditó, si se respaldó y su error. Y el resumen de esa corrida, entero.
  - **El dinero se guarda como texto y vuelve como `Decimal`**, nunca como
    `float`.
  - **Nunca lanza.** Una base que no se puede escribir vuelve con su `error` en
    español y sin nada a medio guardar; una base con el esquema al día y ninguna
    corrida vuelve vacía y **sin** error.

Todo pasa por la interfaz pública (`service.guardar_consejo` y
`service.consejo_guardado`): ningún test consulta las tablas a mano. La primera
prueba corre el consejo de verdad —con un router de guion y un transporte que no
contesta nada— y guarda lo que devolvió, para que la forma guardada sea la que
`consejo_posiciones()` produce y no una que el test se inventó.
"""

from __future__ import annotations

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
            cierres: int = 30, precio: str = "10", cantidad: str = "2",
            precio_compra: str = "5", moneda: str = "EUR") -> None:
    """Una posición real de la cartera, con su mapeo, sus cierres y su precio.

    `ticker` vacío es el caso de un fondo: su NAV se guarda bajo el ISIN y no
    está mapeado a nada (L9). Se siembra con las funciones de Cartera y no con
    SQL a mano, así el valor y el peso salen de las reglas de verdad.
    """
    registrar(conn, Operacion(
        fecha="2026-01-02", instrumento=instrumento, clase=clase,
        tipo="compra", cantidad=Decimal(cantidad), precio=Decimal(precio_compra),
        moneda=moneda,
    ))
    if ticker:
        mapear(conn, instrumento, ticker, clase, moneda)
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


# --- Fakes de la red y del router --------------------------------------------


class TransporteVacio:
    """Un transporte que contesta `{}`: la etapa no trae datos y lo dice.

    Así la corrida de verdad no toca la red. Las tres fuentes que una acción pide
    y un fondo no fallan sin excepción, que es lo que el módulo hace con una
    fuente vacía: la sección cuenta qué pasó y el debate corre con lo que hay.
    """

    def obtener(self, url: str, timeout: float = 8.0) -> str:  # noqa: ARG002
        return "{}"


class RouterFalso:
    """Un router con guion: devuelve lo que se le dio, en orden.

    Si el guion se acaba, revienta: una llamada de más es un fallo del módulo, no
    algo que el doble deba tapar.
    """

    def __init__(self, guion: list) -> None:
        self.guion = list(guion)
        self.peticiones: list = []

    def enviar(self, peticion, *, escalado=None):  # noqa: ANN001, ANN201, ARG002
        self.peticiones.append(peticion)
        if not self.guion:
            raise AssertionError(
                f"llamada de más al router: van {len(self.peticiones)}"
            )
        return self.guion.pop(0)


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


def guion(respuesta: str, entrada: int = 10, salida: int = 20) -> list:
    """Las cuatro etapas del debate de un lote: toro, oso, riesgo y gestor."""
    return [
        ok("El argumento alcista sale de los informes del lote.", entrada, salida),
        ok("El argumento bajista también, y rebate al alcista.", entrada, salida),
        ok("El riesgo está en lo que los informes no dicen.", entrada, salida),
        ok(respuesta, entrada, salida),
    ]


# --- La forma que devuelve `consejo_posiciones()`, armada a mano -------------


def veredicto(instrumento: str, *, ticker: str = "", clase: str = "accion",
              clase_analisis: str = "", palabra: str = "mantener",
              motivo: str = "el cierre no cambió de tendencia",
              auditado: bool = True, respaldado: bool = True,
              error: str = "") -> dict:
    """Una posición con su veredicto, con los campos que T7 guarda.

    `clase_analisis` vacío toma el valor de `clase`: el estado `sin_serie` es la
    excepción y se pasa a mano. Los importes de la posición no están porque no se
    guardan —salen de las reglas del dinero de Cartera, no de una copia— y así el
    test no afirma sobre lo que la tabla no tiene.
    """
    return {
        "instrumento": instrumento,
        "ticker": ticker,
        "clase": clase,
        "clase_analisis": clase_analisis or clase,
        "veredicto": palabra,
        "motivo": motivo,
        "auditado": auditado,
        "respaldado": respaldado,
        "error": error,
    }


def un_resumen(total: int = 0, analizables: int = 0, sin_analizar: int = 0,
               con_veredicto: int = 0, sin_veredicto: int = 0,
               por_veredicto: dict | None = None, respaldados: int = 0,
               sin_respaldo: int = 0, sin_auditar: int = 0,
               concentracion: dict | None = None,
               monedas: list | None = None) -> dict:
    """El resumen de una corrida, con las tres palabras de S1 siempre presentes."""
    return {
        "total": total,
        "analizables": analizables,
        "sin_analizar": sin_analizar,
        "con_veredicto": con_veredicto,
        "sin_veredicto": sin_veredicto,
        "por_veredicto": por_veredicto or {
            "comprar": 0, "mantener": 0, "vender": 0,
        },
        "respaldados": respaldados,
        "sin_respaldo": sin_respaldo,
        "sin_auditar": sin_auditar,
        "concentracion": concentracion or {
            "instrumento": "", "ticker": "", "peso": None,
        },
        "monedas": monedas or [],
    }


def corrida(posiciones: list, *, resumen: dict | None = None,
            proveedor: str = "mistral", modelo: str = "mistral-large-latest",
            uso: dict | None = None, llamadas_red: int = 0,
            error: str = "") -> dict:
    """Lo que devuelve `consejo_posiciones()`, con lo que el caso necesite."""
    return {
        "posiciones": posiciones,
        "resumen": resumen if resumen is not None else un_resumen(),
        "proveedor": proveedor,
        "modelo": modelo,
        "uso": uso or {"entrada": 10, "salida": 20, "llamadas": 4},
        "llamadas_red": llamadas_red,
        "error": error,
    }


# --- Una corrida de verdad ---------------------------------------------------


def test_una_corrida_de_verdad_se_guarda_y_se_lee_campo_por_campo(conn, monkeypatch):
    """S1: lo que el consejo produjo es lo que se guarda y lo que se lee.

    Se corre el consejo de verdad —una acción, un fondo sin ticker y una posición
    declarada— y se guarda lo que devolvió. Así la forma guardada es la que
    `consejo_posiciones()` produce, no una que el test se inventó.
    """
    sembrar(conn, "NVDA", "accion", "NVDA")
    sembrar(conn, "IE00BYX5MX67", "fondo")
    sembrar(conn, "Efectivo", "efectivo", cierres=0)
    monkeypatch.setattr(fundamentales, "TransporteHTTP", lambda: TransporteVacio())
    monkeypatch.setattr(noticias, "TransporteHTTP", lambda: TransporteVacio())
    monkeypatch.setattr(sentimiento, "TransporteHTTP", lambda: TransporteVacio())
    router = RouterFalso(guion(
        "NVDA: vender — el margen se comprime.\n"
        "IE00BYX5MX67: comprar — la tendencia de su serie acompaña."
    ))

    corrida_ = s.consejo_posiciones(conn, router=router)
    guardada = s.guardar_consejo(conn, corrida_)

    assert corrida_["error"] == ""
    assert guardada["error"] == ""
    assert guardada["id"] is not None
    # El `creado` es el de la corrida guardada, con hora y zona.
    assert guardada["creado"].startswith("20")
    assert "+" in guardada["creado"] or guardada["creado"].endswith("Z")

    # Un veredicto por posición, en el orden de la cartera y con sus campos.
    assert [p["instrumento"] for p in guardada["posiciones"]] == [
        p["instrumento"] for p in corrida_["posiciones"]
    ]
    for original, leida in zip(corrida_["posiciones"], guardada["posiciones"]):
        for campo in ("instrumento", "ticker", "clase", "clase_analisis",
                      "veredicto", "motivo", "auditado", "respaldado", "error"):
            assert leida[campo] == original[campo], campo

    # Las tres posiciones están: dos con veredicto y el efectivo sin analizar.
    por = {p["instrumento"]: p for p in guardada["posiciones"]}
    assert por["NVDA"]["veredicto"] == "vender"
    assert por["IE00BYX5MX67"]["veredicto"] == "comprar"
    assert por["IE00BYX5MX67"]["ticker"] == ""
    assert por["Efectivo"]["veredicto"] == ""
    assert "declarada" in por["Efectivo"]["motivo"]

    # El resumen de esa corrida, entero: no se recalcula al leer.
    assert guardada["resumen"] == corrida_["resumen"]
    assert guardada["resumen"]["total"] == 3
    assert guardada["resumen"]["sin_analizar"] == 1
    assert guardada["resumen"]["por_veredicto"] == {
        "comprar": 1, "mantener": 0, "vender": 1,
    }
    assert guardada["proveedor"] == corrida_["proveedor"] == "mistral"
    assert guardada["modelo"] == corrida_["modelo"] == "mistral-large-latest"
    assert guardada["uso"] == corrida_["uso"]
    assert guardada["llamadas_red"] == corrida_["llamadas_red"]

    # Leer la última es lo mismo que acababa de guardarse: una sola verdad.
    assert s.consejo_guardado(conn) == guardada


# --- Dos corridas ------------------------------------------------------------


def test_dos_corridas_son_dos_corridas_y_leer_devuelve_la_ultima_entera(conn):
    """Una corrida es una corrida: la segunda no pisa a la primera.

    Y leer devuelve la última **entera**: un instrumento que existía sólo en la
    corrida vieja no puede aparecer al lado del resumen de la nueva.
    """
    primera = s.guardar_consejo(conn, corrida(
        [
            veredicto("NVDA", ticker="NVDA", palabra="vender",
                      motivo="el margen se comprime"),
            veredicto("AAPL", ticker="AAPL", palabra="comprar",
                      motivo="el flujo de caja libre sostiene el múltiplo"),
        ],
        resumen=un_resumen(
            total=2, analizables=2, con_veredicto=2, respaldados=2,
            por_veredicto={"comprar": 1, "mantener": 0, "vender": 1},
        ),
    ))
    segunda = s.guardar_consejo(conn, corrida(
        [
            veredicto("NVDA", ticker="NVDA", palabra="mantener",
                      motivo="el cierre no cambió de tendencia"),
        ],
        resumen=un_resumen(
            total=1, analizables=1, con_veredicto=1, respaldados=1,
            por_veredicto={"comprar": 0, "mantener": 1, "vender": 0},
        ),
    ))

    # Dos corridas, dos identidades: la segunda no pisa a la primera.
    assert primera["id"] is not None
    assert segunda["id"] is not None
    assert primera["id"] != segunda["id"]

    ultima = s.consejo_guardado(conn)
    assert ultima["id"] == segunda["id"]
    assert [p["instrumento"] for p in ultima["posiciones"]] == ["NVDA"]
    assert ultima["posiciones"][0]["veredicto"] == "mantener"
    # AAPL existía sólo en la corrida vieja: no aparece junto al resumen nuevo.
    assert "AAPL" not in [p["instrumento"] for p in ultima["posiciones"]]
    assert ultima["resumen"]["total"] == 1
    assert ultima["resumen"]["por_veredicto"] == {
        "comprar": 0, "mantener": 1, "vender": 0,
    }

    # Y la primera sigue entera, con su propio resumen: son dos corridas.
    vieja = s.consejo_guardado(conn, primera["id"])
    assert vieja["id"] == primera["id"]
    assert [p["instrumento"] for p in vieja["posiciones"]] == ["NVDA", "AAPL"]
    assert vieja["posiciones"][0]["veredicto"] == "vender"
    assert vieja["posiciones"][1]["veredicto"] == "comprar"
    assert vieja["resumen"]["total"] == 2
    assert vieja["resumen"]["por_veredicto"] == {
        "comprar": 1, "mantener": 0, "vender": 1,
    }


# --- Un fondo sin ticker -----------------------------------------------------


def test_un_fondo_sin_ticker_se_guarda_con_su_ticker_vacio_y_su_clase(conn):
    """El ticker de un fondo es vacío, y su clase no se pierde al guardarlo.

    La clase dice lo que la posición **es** (`fondo`) y la clase de análisis dice
    por qué no hay veredicto (`sin_serie`). Guardar la una por la otra dejaría la
    insignia de T8 mintiendo.
    """
    con_serie = veredicto(
        "IE00BYX5MX67", ticker="", clase="fondo", palabra="comprar",
        motivo="la tendencia de su serie acompaña",
    )
    sin_serie = veredicto(
        "IE00B4L5Y983", ticker="", clase="fondo", clase_analisis="sin_serie",
        palabra="", motivo="serie insuficiente: 1 de 20 cierres",
        auditado=False, respaldado=False,
    )

    s.guardar_consejo(conn, corrida([con_serie, sin_serie]))

    leidas = s.consejo_guardado(conn)["posiciones"]
    assert leidas[0]["ticker"] == ""
    assert isinstance(leidas[0]["ticker"], str)
    assert leidas[0]["clase"] == "fondo"
    assert leidas[0]["clase_analisis"] == "fondo"
    assert leidas[0]["veredicto"] == "comprar"
    assert leidas[0]["auditado"] is True
    assert leidas[0]["respaldado"] is True

    assert leidas[1]["ticker"] == ""
    assert leidas[1]["clase"] == "fondo"
    assert leidas[1]["clase_analisis"] == "sin_serie"
    assert leidas[1]["veredicto"] == ""
    assert "serie insuficiente" in leidas[1]["motivo"]
    assert leidas[1]["auditado"] is False
    assert leidas[1]["respaldado"] is False


# --- El dinero ---------------------------------------------------------------


def test_el_dinero_se_guarda_como_texto_y_vuelve_como_decimal(conn):
    """Un `Decimal` vuelve `Decimal` con su valor y su exponente, no un `float`."""
    s.guardar_consejo(conn, corrida(
        [veredicto("NVDA", ticker="NVDA")],
        resumen=un_resumen(
            total=1, analizables=1, con_veredicto=1, respaldados=1,
            por_veredicto={"comprar": 0, "mantener": 1, "vender": 0},
            concentracion={
                "instrumento": "NVDA", "ticker": "NVDA",
                "peso": Decimal("60.0"),
            },
            monedas=[
                {
                    "moneda": "EUR", "posiciones": 1,
                    "valor": Decimal("300.00"), "peso": Decimal("100.0"),
                },
                {
                    "moneda": "USD", "posiciones": 1,
                    "valor": Decimal("200.00"), "peso": None,
                },
            ],
        ),
    ))

    resumen = s.consejo_guardado(conn)["resumen"]
    peso = resumen["concentracion"]["peso"]
    assert isinstance(peso, Decimal)
    assert peso == Decimal("60.0")
    # El mismo exponente: 60.0 no se lee igual que 60.
    assert str(peso) == "60.0"

    monedas = {m["moneda"]: m for m in resumen["monedas"]}
    assert isinstance(monedas["EUR"]["valor"], Decimal)
    assert monedas["EUR"]["valor"] == Decimal("300.00")
    assert str(monedas["EUR"]["valor"]) == "300.00"
    assert isinstance(monedas["EUR"]["peso"], Decimal)
    assert str(monedas["EUR"]["peso"]) == "100.0"
    assert monedas["EUR"]["posiciones"] == 1
    # Sin tipo de cambio el peso no es 0: es que no se sabe.
    assert monedas["USD"]["peso"] is None
    assert monedas["USD"]["valor"] == Decimal("200.00")
    # Ninguno pasó por coma flotante.
    assert not any(isinstance(valor, float) for valor in (
        peso, monedas["EUR"]["valor"], monedas["EUR"]["peso"],
        monedas["USD"]["valor"],
    ))


# --- Una base vieja ----------------------------------------------------------


# El esquema que tenía el módulo antes de T7: las dos tablas del informe. Es una
# copia literal a propósito —describe una base que ya existe en el portátil— y no
# se importa del servicio, que ya trae las tablas nuevas.
TABLAS_VIEJAS = [
    """
    CREATE TABLE IF NOT EXISTS trading_informe (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        ticker         TEXT NOT NULL,
        fecha          TEXT NOT NULL,
        creado         TEXT NOT NULL,
        rating         TEXT NOT NULL DEFAULT '',
        proveedor      TEXT NOT NULL DEFAULT '',
        modelo         TEXT NOT NULL DEFAULT '',
        tokens_entrada INTEGER NOT NULL DEFAULT 0,
        tokens_salida  INTEGER NOT NULL DEFAULT 0,
        llamadas       INTEGER NOT NULL DEFAULT 0,
        error          TEXT NOT NULL DEFAULT '',
        cartera_incluida INTEGER NOT NULL DEFAULT 0,
        escalado         INTEGER NOT NULL DEFAULT 0
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS trading_seccion (
        informe_id INTEGER NOT NULL,
        seccion    TEXT NOT NULL,
        texto      TEXT NOT NULL,
        PRIMARY KEY (informe_id, seccion)
    );
    """,
]


def test_una_base_creada_antes_de_la_tabla_la_gana_y_puede_guardar_una_corrida():
    """Una base vieja no necesita migración a mano: el DDL la completa.

    Es el camino de arranque de la app —`db.inicializar` con las `TABLAS` del
    módulo en cada inicio—, así que el `CREATE TABLE IF NOT EXISTS` de las tablas
    nuevas las agrega y no toca las viejas ni lo que ya estaba guardado.
    """
    vieja = sqlite3.connect(":memory:")
    vieja.row_factory = sqlite3.Row
    db.inicializar(vieja, TABLAS_VIEJAS)
    # La base vieja ya tenía un informe guardado.
    informe_id = s.guardar(vieja, {
        "ticker": "AAPL",
        "fecha": "2026-11-09",
        "creado": "2026-11-09T10:00:00+00:00",
        "secciones": {"tecnico": "30 cierres, del 2026-01-01 al 2026-01-30."},
    })

    db.inicializar(vieja, s.TABLAS)  # lo que hace `app.py` en cada arranque

    guardada = s.guardar_consejo(vieja, corrida([veredicto("NVDA", ticker="NVDA")]))

    assert guardada["error"] == ""
    assert guardada["id"] is not None
    assert s.consejo_guardado(vieja)["posiciones"][0]["instrumento"] == "NVDA"
    # Y el informe que ya estaba se lee igual que antes.
    assert s.informe(vieja, informe_id)["secciones"]["tecnico"] == (
        "30 cierres, del 2026-01-01 al 2026-01-30."
    )


# --- Lo que falla ------------------------------------------------------------


def test_una_base_que_no_se_puede_escribir_devuelve_el_error_y_no_lanza(conn):
    """Una base de sólo lectura vuelve con su error en español y sin nada escrito.

    `PRAGMA query_only` deja la conexión sin permiso de escritura, que es el mismo
    fallo que un archivo de sólo lectura o un disco lleno. Lo que se afirma es
    doble: no lanza, y la corrida rechazada no dejó una a medio guardar.
    """
    conn.execute("PRAGMA query_only = ON")

    guardada = s.guardar_consejo(conn, corrida([
        veredicto("NVDA", ticker="NVDA"),
        veredicto("MSFT", ticker="MSFT"),
    ]))

    assert guardada["id"] is None
    assert guardada["posiciones"] == []
    assert guardada["resumen"]["total"] == 0
    assert guardada["resumen"]["por_veredicto"] == {
        "comprar": 0, "mantener": 0, "vender": 0,
    }
    assert "no se pudo guardar el consejo" in guardada["error"]
    assert "readonly" in guardada["error"] or "read-only" in guardada["error"]

    conn.execute("PRAGMA query_only = OFF")
    # Nada quedó escrito: ni la corrida ni sus veredictos.
    assert s.consejo_guardado(conn)["posiciones"] == []
    assert s.consejo_guardado(conn)["id"] is None
    assert s.consejo_guardado(conn)["error"] == ""


def test_leer_una_base_sin_corridas_devuelve_la_forma_vacia_y_no_un_error(conn):
    """Sin corridas no hay nada que mostrar, y eso no es un problema."""
    leida = s.consejo_guardado(conn)

    assert leida["error"] == ""
    assert leida["id"] is None
    assert leida["creado"] == ""
    assert leida["posiciones"] == []
    assert leida["resumen"]["total"] == 0
    assert leida["resumen"]["analizables"] == 0
    assert leida["resumen"]["sin_analizar"] == 0
    assert leida["resumen"]["con_veredicto"] == 0
    assert leida["resumen"]["sin_veredicto"] == 0
    # Las tres palabras de S1 están, en cero: una que falta se lee como «no se contó».
    assert leida["resumen"]["por_veredicto"] == {
        "comprar": 0, "mantener": 0, "vender": 0,
    }
    assert leida["resumen"]["respaldados"] == 0
    assert leida["resumen"]["sin_respaldo"] == 0
    assert leida["resumen"]["sin_auditar"] == 0
    assert leida["resumen"]["concentracion"] == {
        "instrumento": "", "ticker": "", "peso": None,
    }
    assert leida["resumen"]["monedas"] == []
    assert leida["proveedor"] == ""
    assert leida["modelo"] == ""
    assert leida["uso"] == {"entrada": 0, "salida": 0, "llamadas": 0}
    assert leida["llamadas_red"] == 0


def test_una_base_sin_la_tabla_lo_dice_en_vez_de_fingir_que_no_hay_corridas(conn):
    """«No hay corridas» y «falta el esquema» son dos cosas distintas.

    Callar la tabla que falta sería tapar un problema real con la forma vacía.
    """
    conn.execute("DROP TABLE trading_consejo")

    leida = s.consejo_guardado(conn)

    assert leida["posiciones"] == []
    assert leida["id"] is None
    assert "no se pudo leer" in leida["error"]
    assert "trading_consejo" in leida["error"]


def test_un_consejo_que_no_tiene_la_forma_no_lanza_y_lo_dice(conn):
    """Lo que no es un consejo se rechaza con su motivo, y no se guarda nada."""
    no_es_diccionario = s.guardar_consejo(conn, ["NVDA", "vender"])
    assert no_es_diccionario["id"] is None
    assert "tiene que ser un diccionario" in no_es_diccionario["error"]

    posiciones_malas = s.guardar_consejo(conn, {"posiciones": "NVDA"})
    assert posiciones_malas["id"] is None
    assert "lista de diccionarios" in posiciones_malas["error"]

    # Ninguno de los dos dejó una corrida a medio guardar.
    assert s.consejo_guardado(conn)["posiciones"] == []
    assert s.consejo_guardado(conn)["id"] is None


# --- Lo que no cambia --------------------------------------------------------


def test_el_consejo_no_guarda_nada_por_su_cuenta(conn):
    """Correr el consejo no escribe: guardar es un acto aparte (T7).

    Si `consejo_posiciones()` guardara sola, cada corrida dejaría una fila y el
    camino de T6 cambiaría de comportamiento. La forma que devuelve tampoco gana
    `id` ni `creado`: es la misma de antes de que existiera la persistencia.
    """
    sembrar(conn, "IE00BYX5MX67", "fondo")
    router = RouterFalso(guion(
        "IE00BYX5MX67: mantener — el cierre no cambió de tendencia."
    ))

    corrida_ = s.consejo_posiciones(conn, router=router)

    assert corrida_["posiciones"][0]["veredicto"] == "mantener"
    assert "id" not in corrida_
    assert "creado" not in corrida_
    # Nada guardado: la pantalla tendría que pedir la corrida, no leerla.
    assert s.consejo_guardado(conn)["posiciones"] == []
    assert s.consejo_guardado(conn)["id"] is None
