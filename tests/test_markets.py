"""Tests de cartera.

El dinero es donde un bug **miente en silencio**, así que estos tests van a las
reglas, no al camino feliz: float prohibido, redondeo explícito, venta
proporcional, y que no se pueda vender lo que no se tiene sin avisar.
"""

from __future__ import annotations

import json
import sqlite3
import urllib.parse
from contextlib import nullcontext
from decimal import Decimal

import pytest

from core import db
from core.module import validar
from modules.markets import precios as p
from modules.markets import service as s
from modules.markets.module import Cartera


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, s.TABLAS)
    return c


def op(tipo="compra", cant="10", precio="100", **kw) -> s.Operacion:
    base = dict(
        fecha=kw.pop("fecha", "2026-01-10"),
        instrumento=kw.pop("instrumento", "Fondo X"),
        clase=kw.pop("clase", "fondo"),
        tipo=tipo,
        cantidad=s.a_decimal(cant),
        precio=s.a_decimal(precio),
    )
    base.update(kw)
    for campo in ("cantidad", "precio", "comisiones"):
        if campo in base and not isinstance(base[campo], Decimal):
            base[campo] = s.a_decimal(base[campo])
    return s.Operacion(**base)


# --- Reglas monetarias -------------------------------------------------------

def test_float_esta_prohibido():
    with pytest.raises(s.ErrorMonetario, match="float prohibido"):
        s.a_decimal(0.1)


def test_str_con_coma_se_acepta():
    assert s.a_decimal("1.234,56".replace(".", "").replace(",", ".")) == Decimal("1234.56")


def test_decimal_e_int_se_aceptan():
    assert s.a_decimal(Decimal("2.5")) == Decimal("2.5")
    assert s.a_decimal(3) == Decimal("3")


def test_un_booleano_no_es_un_importe():
    with pytest.raises(s.ErrorMonetario):
        s.a_decimal(True)


def test_redondear_exige_exponente():
    with pytest.raises(s.ErrorMonetario, match="exponente"):
        s.redondear(Decimal("1.5"), "")


def test_redondeo_bancario_no_sesga():
    # 0.125 y 0.135 al par más cercano: 0.12 y 0.14, no 0.13 y 0.14.
    assert s.redondear(Decimal("0.125"), "0.01") == Decimal("0.12")
    assert s.redondear(Decimal("0.135"), "0.01") == Decimal("0.14")


def test_la_suma_no_redondea():
    total = Decimal("0.1") + Decimal("0.2")
    assert total == Decimal("0.3"), "con Decimal la suma es exacta"


# --- Derivación de posiciones ------------------------------------------------

def test_una_compra_crea_la_posicion():
    c = s.derivar([op()])
    assert len(c.posiciones) == 1
    p = c.posiciones[0]
    assert p.cantidad == Decimal("10")
    assert p.coste == Decimal("1000.00")


def test_las_comisiones_entran_en_el_coste():
    c = s.derivar([op(comisiones=Decimal("5"))])
    assert c.posiciones[0].coste == Decimal("1005.00")


def test_dos_compras_dan_coste_medio_ponderado():
    c = s.derivar([op(cant="10", precio="100"), op(cant="10", precio="200", fecha="2026-02-01")])
    p = c.posiciones[0]
    assert p.cantidad == Decimal("20")
    assert p.coste == Decimal("3000.00")
    assert p.coste_medio == Decimal("150.0000")


def test_una_venta_reduce_cantidad_y_coste_en_proporcion():
    c = s.derivar([
        op(cant="10", precio="100"),
        op(tipo="venta", cant="4", precio="150", fecha="2026-03-01"),
    ])
    p = c.posiciones[0]
    assert p.cantidad == Decimal("6")
    assert p.coste == Decimal("600.00"), "sale el 40% del coste"
    assert p.coste_medio == Decimal("100.0000"), "el coste medio no cambia al vender"


def test_vender_todo_deja_la_posicion_fuera():
    c = s.derivar([op(cant="10"), op(tipo="venta", cant="10", fecha="2026-03-01")])
    assert c.posiciones == []


def test_vender_mas_de_lo_que_hay_avisa():
    c = s.derivar([op(cant="5"), op(tipo="venta", cant="10", fecha="2026-03-01")])
    assert c.avisos
    assert "venta de 10 con sólo 5" in c.avisos[0]


def test_las_posiciones_salen_ordenadas():
    c = s.derivar([
        op(instrumento="Zeta", cant="1"),
        op(instrumento="Alfa", cant="1"),
    ])
    assert [p.instrumento for p in c.posiciones] == ["Alfa", "Zeta"]


# --- Valoración --------------------------------------------------------------

def test_sin_precio_no_hay_valor():
    c = s.derivar([op()])
    assert c.posiciones[0].valor(None) is None
    assert c.valor_total({}) is None


def test_con_precio_el_valor_es_cantidad_por_precio():
    c = s.derivar([op(cant="10", precio="100")])
    assert c.posiciones[0].valor(Decimal("120")) == Decimal("1200.00")


def test_el_valor_total_suma_las_posiciones():
    c = s.derivar([op(cant="10", precio="100"), op(instrumento="Otro", cant="2", precio="50")])
    assert c.valor_total({"Fondo X": Decimal("120"), "Otro": Decimal("60")}) == Decimal("1320.00")


# --- Composición por peso ----------------------------------------------------

def composicion_de(ops, precios, tipos=None, mapeos=None):
    return s.composicion(s.derivar(ops), precios, tipos, mapeos)


def test_los_pesos_suman_cien_aunque_no_den_exacto():
    """Tres tercios: redondear cada peso por separado da 99.9, no 100."""
    c = composicion_de(
        [op(instrumento=n, cant="1", precio="1") for n in ("Alfa", "Beta", "Gamma")],
        {"Alfa": Decimal("1"), "Beta": Decimal("1"), "Gamma": Decimal("1")},
    )
    assert [f.peso for f in c.filas] == [
        Decimal("33.4"), Decimal("33.3"), Decimal("33.3"),
    ]
    assert sum((f.peso for f in c.filas), Decimal("0")) == Decimal("100.0")
    assert c.total_eur == Decimal("3.00")


def test_una_divisa_con_tipo_se_convierte_antes_de_pesar():
    """El peso se calcula sobre euros, no sobre la moneda de la posición."""
    c = composicion_de(
        [
            op(instrumento="Bitcoin", cant="10", precio="100", moneda="USD"),
            op(instrumento="Fondo X", cant="2", precio="100"),
        ],
        {"Bitcoin": Decimal("100"), "Fondo X": Decimal("100")},
        {"EUR": Decimal("1"), "USD": Decimal("1.25")},
    )
    por_nombre = {f.instrumento: f for f in c.filas}
    assert por_nombre["Bitcoin"].valor_eur == Decimal("800.00")  # 1000 USD / 1.25
    assert por_nombre["Bitcoin"].peso == Decimal("80.0")
    assert por_nombre["Fondo X"].peso == Decimal("20.0")
    assert c.total_eur == Decimal("1000.00")


def test_sin_tipo_de_cambio_queda_fuera_y_se_nombra():
    """Sin tasa no hay euro: fuera del reparto, y dicho como «sin tipo de cambio»."""
    c = composicion_de(
        [
            op(instrumento="Bitcoin", cant="10", precio="100", moneda="USD"),
            op(instrumento="Fondo X", cant="2", precio="100"),
        ],
        {"Bitcoin": Decimal("100"), "Fondo X": Decimal("100")},
        {"EUR": Decimal("1")},
    )
    assert [f.instrumento for f in c.filas] == ["Fondo X"]
    assert c.total_eur == Decimal("200.00")
    assert c.sin_divisa == [{"instrumento": "Bitcoin", "moneda": "USD"}]
    assert c.sin_precio == []


def test_sin_precio_queda_fuera_y_se_nombra():
    """Sin precio y sin tipo de cambio no son lo mismo: van en listas distintas."""
    c = composicion_de(
        [op(instrumento="Fondo X"), op(instrumento="Fondo Y")],
        {"Fondo X": Decimal("120")},
    )
    assert [f.instrumento for f in c.filas] == ["Fondo X"]
    assert c.sin_precio == ["Fondo Y"]
    assert c.sin_divisa == []


def test_las_filas_van_de_mayor_a_menor_valor():
    c = composicion_de(
        [
            op(instrumento="Chico", cant="1", precio="1"),
            op(instrumento="Grande", cant="1", precio="9"),
            op(instrumento="Medio", cant="1", precio="5"),
        ],
        {"Chico": Decimal("1"), "Grande": Decimal("9"), "Medio": Decimal("5")},
    )
    assert [f.instrumento for f in c.filas] == ["Grande", "Medio", "Chico"]
    assert [f.valor_eur for f in c.filas] == [
        Decimal("9.00"), Decimal("5.00"), Decimal("1.00"),
    ]


def test_el_ancho_de_la_barra_se_mide_contra_el_mayor():
    """Una sola escala: la mayor ocupa el ancho entero y el resto se mide contra ella."""
    c = composicion_de(
        [
            op(instrumento="Grande", cant="10", precio="120"),
            op(instrumento="Chico", cant="10", precio="40"),
        ],
        {"Grande": Decimal("120"), "Chico": Decimal("40")},
    )
    assert [f.ancho for f in c.filas] == [Decimal("100.0"), Decimal("33.3")]


def test_la_composicion_es_decimal_y_lleva_el_ticker():
    c = composicion_de(
        [op(instrumento="Fondo X", cant="10", precio="100")],
        {"Fondo X": Decimal("120")},
        mapeos={"Fondo X": {"ticker": "VWCE.DE", "clase": "fondo", "moneda": "EUR"}},
    )
    f = c.filas[0]
    assert f.ticker == "VWCE.DE"
    assert f.clase == "fondo"
    assert isinstance(f.valor_eur, Decimal) and isinstance(f.peso, Decimal)
    assert f.peso == Decimal("100.0")


# --- La tarta de la composición (A10) ----------------------------------------
#
# «en composicion variedad de gráficos como pie chart etc y que sean
# interactivos». La tarta no calcula nada por su cuenta: cada trozo empieza donde
# acaba el anterior, y ese «dónde empieza» sale de los mismos pesos que ya
# sumaban 100. La plantilla pinta el número, no lo resta.

def test_cada_trozo_empieza_donde_acaba_el_anterior_y_el_ultimo_cierra_el_anillo():
    """Tres tercios: 0 → 33.4 → 66.7, y el último trozo acaba en 100.

    El arranque de cada porción es la suma de los pesos anteriores, con la misma
    décima que ya repartió `_repartir_pesos`: si se recalculara aparte, el anillo
    podría no cerrar por una décima y la tarta mentiría en el borde.
    """
    c = composicion_de(
        [op(instrumento=n, cant="1", precio="1") for n in ("Alfa", "Beta", "Gamma")],
        {"Alfa": Decimal("1"), "Beta": Decimal("1"), "Gamma": Decimal("1")},
    )

    assert [f.desde for f in c.filas] == [
        Decimal("0.0"), Decimal("33.4"), Decimal("66.7"),
    ]
    ultimo = c.filas[-1]
    assert ultimo.desde + ultimo.peso == Decimal("100.0"), (
        "el anillo no cierra: el último trozo se queda corto o se pasa"
    )


def test_la_rampa_de_los_trozos_se_repite_pasados_seis_y_empieza_en_uno():
    """La rampa tiene seis pasos; una cartera puede tener más posiciones.

    Repetir el color no pierde dato —el nombre y el importe van escritos en cada
    porción—, así que no se inventa un séptimo color: se sigue el orden.
    """
    nombres = [f"Fondo {i}" for i in range(7)]
    c = composicion_de(
        [op(instrumento=n, cant="1", precio=str(100 - i))
         for i, n in enumerate(nombres)],
        {n: Decimal(str(100 - i)) for i, n in enumerate(nombres)},
    )

    assert [f.serie for f in c.filas] == [1, 2, 3, 4, 5, 6, 1]
    assert s.SERIES_RAMPA == 6, (
        "la rampa de tokens.css tiene seis pasos: si cambia, cambia este ciclo"
    )


# --- Reparto por clase y por acción ------------------------------------------
#
# El usuario pidió dos cortes más del mismo reparto: por clase y, dentro de las
# acciones, cuánto pesa cada una. Los dos se calculan sobre la `Composicion` que
# ya existe, así que la regla de no sumar monedas sin tasa es exactamente la
# misma: lo que no se puede valorar en euros no entra, y se nombra aparte.

def test_el_reparto_por_clase_agrupa_y_suma_en_euros():
    """Dos fondos y una acción: dos clases, y el fondo sin tasa queda fuera.

    El corte por clase no vuelve a convertir a euros: parte de la `Composicion`,
    así que el instrumento en dólares sigue fuera del total y se nombra en
    `sin_divisa` en vez de sumarse como si fuera un euro.
    """
    comp = composicion_de(
        [
            op(instrumento="Fondo A", cant="1", precio="100"),
            op(instrumento="Fondo B", cant="1", precio="50"),
            op(instrumento="Acción C", cant="1", precio="50", clase="accion"),
            op(instrumento="Fondo USD", cant="1", precio="100", moneda="USD"),
        ],
        {"Fondo A": Decimal("100"), "Fondo B": Decimal("50"),
         "Acción C": Decimal("50"), "Fondo USD": Decimal("100")},
        {"EUR": Decimal("1")},
    )
    r = s.reparto_por_clase(comp)

    assert [(f.clase, f.valor_eur) for f in r.clases] == [
        ("fondo", Decimal("150.00")),
        ("accion", Decimal("50.00")),
    ]
    assert [f.nombre for f in r.clases] == ["Fondo", "Acción"], (
        "se pinta el nombre de la clase, no el código"
    )
    assert [f.peso for f in r.clases] == [Decimal("75.0"), Decimal("25.0")]
    assert [f.serie for f in r.clases] == [1, 2], (
        "la serie es de la clase, no del puesto que ocupa en el gráfico"
    )
    assert r.total_eur == Decimal("200.00")
    assert r.sin_divisa == [{"instrumento": "Fondo USD", "moneda": "USD"}]
    assert r.sin_precio == []


# --- Validación --------------------------------------------------------------

@pytest.mark.parametrize("kw,error", [
    ({"tipo": "traspaso"}, "tipo no válido"),
    ({"clase": "inmueble"}, "clase no válida"),
    ({"cantidad": "0"}, "mayor que cero"),
    ({"precio": "-1"}, "no puede ser negativo"),
    ({"fecha": "ayer"}, "fecha no válida"),
])
def test_operaciones_invalidas(kw, error):
    with pytest.raises(s.ErrorMonetario, match=error):
        op(**kw).validar()


def test_efectivo_y_gestionado_son_clases_validas():
    """No cotizan, pero son posiciones: su valor es el declarado."""
    op(clase="efectivo").validar()
    op(clase="gestionado").validar()


# --- Persistencia e idempotencia ---------------------------------------------

def test_registrar_y_leer(conn):
    assert s.registrar(conn, op())
    assert len(s.operaciones(conn)) == 1


def test_la_misma_operacion_no_se_registra_dos_veces(conn):
    assert s.registrar(conn, op()) is True
    assert s.registrar(conn, op()) is False
    assert len(s.operaciones(conn)) == 1


def test_precios_se_guardan_y_actualizan(conn):
    s.guardar_precio(conn, "Fondo X", Decimal("110"))
    s.guardar_precio(conn, "Fondo X", Decimal("115"))
    assert s.precios(conn)["Fondo X"] == Decimal("115")


# --- Contrato de módulo ------------------------------------------------------

def test_el_modulo_cumple_el_contrato(conn):
    m = Cartera(lambda: nullcontext(conn))
    validar(m)
    assert m.clasificacion == "private"
    assert m.necesita_llm is False
    assert "registrar" in m.commands()
    assert "cartera" in m.queries()


def test_el_modulo_rechaza_un_float_con_motivo(conn):
    m = Cartera(lambda: nullcontext(conn))
    r = m.commands()["registrar"]({
        "fecha": "2026-01-10", "instrumento": "X", "clase": "fondo",
        "tipo": "compra", "cantidad": 1.5, "precio": "100",
    })
    assert not r["ok"]
    assert "float prohibido" in r["error"]


# --- Tickers que no existen: el error tiene que sugerir ----------------------

def test_sugerencias_ticker_encuentra_el_parecido():
    conocidos = ["VWCE.DE", "IWDA.AS", "AAPL"]
    assert s.sugerencias_ticker("VWCE", conocidos) == ["VWCE.DE"]
    assert s.sugerencias_ticker("ZZZZ", conocidos) == []


def test_actualizar_sugiere_un_ticker_parecido(conn, monkeypatch):
    from modules.markets import module as mod

    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=20.0: {})
    s.mapear(conn, "Fondo X", "VWCE.DE")
    s.mapear(conn, "Fondo Y", "VWCE")
    m = Cartera(lambda: nullcontext(conn))

    class TransporteQueFalla:
        def obtener(self, url, timeout=20.0):
            if "VWCE.DE" in url:
                return ('{"chart":{"result":[{"meta":{"regularMarketPrice":100.0,'
                        '"currency":"EUR"},"timestamp":[],"indicators":{"quote":[{}]}}]}}')
            raise RuntimeError("No data found, symbol may be delisted")

    r = m.actualizar(transporte=TransporteQueFalla())
    assert r["fallos"], r
    assert "¿quisiste decir VWCE.DE?" in r["fallos"][0]


# --- A9: el nombre legible del instrumento ----------------------------------
#
# «En cartera falta nombres de los fondos, no sus códigos». El nombre vive en
# `markets_instrumento.nombre`. La base no trae nombres de fondos, así que la
# migración copia lo que ya es un nombre y deja en NULL lo que es un código: un
# nombre inventado sería peor que ninguno.

def test_una_base_vieja_gana_la_columna_del_nombre_sin_inventar_nombres():
    """Una base anterior a la columna se abre, se migra una vez y no adivina."""
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(
        "CREATE TABLE markets_instrumento ("
        "instrumento TEXT PRIMARY KEY, ticker TEXT NOT NULL, "
        "clase TEXT NOT NULL DEFAULT 'accion', moneda TEXT NOT NULL DEFAULT 'EUR')"
    )
    c.executemany(
        "INSERT INTO markets_instrumento (instrumento, ticker, clase, moneda) "
        "VALUES (?,?,?,?)",
        [
            ("Index Robo-Advisor", "", "gestionado", "EUR"),
            ("IE00BYX5MX67", "", "fondo", "EUR"),
            ("NVDA", "NVDA", "accion", "USD"),
            ("OCI1", "OCI1.DE", "accion", "EUR"),
        ],
    )

    mapa = s.mapeos(c)
    s.mapeos(c)  # idempotente: la segunda lectura no vuelve a migrar

    assert mapa["Index Robo-Advisor"]["nombre"] == "Index Robo-Advisor"
    assert mapa["IE00BYX5MX67"]["nombre"] == "", "un ISIN no es un nombre"
    assert mapa["NVDA"]["nombre"] == "", "un ticker no es un nombre"
    assert mapa["OCI1"]["nombre"] == "", "el sufijo del mercado no lo vuelve un nombre"
    assert mapa["NVDA"]["ticker"] == "NVDA", "el ticker sigue donde estaba"


def test_mapear_guarda_el_nombre_y_no_lo_borra_al_reasignar(conn):
    """Reasignar el ticker no puede perder el nombre que ya estaba guardado."""
    s.mapear(conn, "IE00BYX5MX67", "", "fondo", "EUR", nombre="Vanguard Global Stock")
    assert s.mapeos(conn)["IE00BYX5MX67"]["nombre"] == "Vanguard Global Stock"

    s.mapear(conn, "IE00BYX5MX67", "VWCE.DE", "fondo", "EUR")

    guardado = s.mapeos(conn)["IE00BYX5MX67"]
    assert guardado["ticker"] == "VWCE.DE"
    assert guardado["nombre"] == "Vanguard Global Stock"


def test_mapear_no_convierte_un_codigo_en_nombre(conn):
    s.mapear(conn, "IE00BYX5MX67", "", "fondo", "EUR")
    s.mapear(conn, "NVDA", "NVDA", "accion", "USD")

    assert s.mapeos(conn)["IE00BYX5MX67"]["nombre"] == ""
    assert s.mapeos(conn)["NVDA"]["nombre"] == ""


def test_mapear_copia_el_instrumento_cuando_ya_es_un_nombre(conn):
    """Si el usuario ya lo registró con su nombre, ese nombre se guarda."""
    s.mapear(conn, "Global Index Portfolio", "", "gestionado", "EUR")

    assert s.mapeos(conn)["Global Index Portfolio"]["nombre"] == (
        "Global Index Portfolio"
    )


def test_el_modulo_resuelve_el_nombre_y_el_codigo_de_cada_posicion(conn, monkeypatch):
    """La plantilla recibe las dos etiquetas resueltas: nombre y código.

    La posición es una acción porque Cartera es la del mercado: los fondos, el
    efectivo y lo gestionado salieron de la vista (`ajustes-20-11.md`, S4).
    """
    from modules.markets import module as mod

    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=4.0: {"EUR": Decimal("1")})
    m = Cartera(lambda: nullcontext(conn))
    m.commands()["registrar"]({
        "fecha": "2026-01-10", "instrumento": "NVDA", "clase": "accion",
        "tipo": "compra", "cantidad": "10", "precio": "100",
    })
    s.mapear(conn, "NVDA", "NVDA", "accion", "EUR",
             nombre="NVIDIA Corporation")

    posicion = m.queries()["cartera"]()["posiciones"][0]

    assert posicion["nombre"] == "NVIDIA Corporation"
    assert posicion["codigo"] == "NVDA", "el ticker queda como contexto"


def test_el_modulo_expone_la_composicion(conn, monkeypatch):
    """La plantilla recibe la composición ya calculada, en texto y sin aritmética."""
    from modules.markets import module as mod

    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=20.0: {"EUR": Decimal("1")})
    m = Cartera(lambda: nullcontext(conn))
    m.commands()["registrar"]({
        "fecha": "2026-01-10", "instrumento": "NVDA", "clase": "accion",
        "tipo": "compra", "cantidad": "10", "precio": "100",
    })
    s.guardar_precio(conn, "NVDA", Decimal("120"))

    comp = m.queries()["cartera"]()["composicion"]

    assert comp["total_eur"] == "1200.00"
    assert comp["filas"] == [{
        "instrumento": "NVDA", "ticker": "", "clase": "accion",
        # El código se queda para la base y para comparar; el nombre es lo que
        # se pinta, y lo pone el módulo, no la plantilla. Sin nombre guardado la
        # etiqueta es el instrumento y el código no se repite.
        "nombre": "NVDA", "codigo": "",
        "clase_nombre": "Acción",
        "valor_eur": "1200.00", "peso": "100.0", "ancho": "100.0",
        # La tarta: dónde empieza el trozo y qué paso de la rampa le toca. Los
        # dos se resuelven acá para que la plantilla no reste ni numere.
        "desde": "0.0", "serie": 1,
    }]
    assert comp["sin_precio"] == []
    assert comp["sin_divisa"] == []


def test_el_modulo_devuelve_la_cartera(conn):
    m = Cartera(lambda: nullcontext(conn))
    m.commands()["registrar"]({
        "fecha": "2026-01-10", "instrumento": "NVDA", "clase": "accion",
        "tipo": "compra", "cantidad": "10", "precio": "100",
    })
    c = m.queries()["cartera"]()
    assert len(c["posiciones"]) == 1
    assert c["posiciones"][0]["coste"] == "1000.00"
    assert c["coste_total"] == "1000.00"


# --- Tipos del BCE: guardados, para no depender de la red --------------------

def test_los_tipos_del_bce_se_guardan_al_consultarlos(conn, monkeypatch):
    """Una consulta con red deja los tipos guardados para la próxima vez."""
    from modules.markets import module as mod

    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=4.0: {
                            "EUR": Decimal("1"), "USD": Decimal("1.10")})
    Cartera(lambda: nullcontext(conn)).queries()["cartera"]()

    tipos, obtenido = s.leer_tipos(conn)
    assert tipos == {"EUR": Decimal("1"), "USD": Decimal("1.10")}
    assert obtenido is not None


def test_sin_red_la_cartera_se_valora_con_los_tipos_guardados(conn, monkeypatch):
    """Guardados los tipos, el total no depende de que el BCE conteste."""
    from modules.markets import module as mod

    s.guardar_tipos(conn, {"EUR": Decimal("1"), "USD": Decimal("1.10")})
    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=4.0: {})
    m = Cartera(lambda: nullcontext(conn))
    m.commands()["registrar"]({
        "fecha": "2026-01-10", "instrumento": "Acción USA", "clase": "accion",
        "tipo": "compra", "cantidad": "1", "precio": "100", "moneda": "USD",
    })
    s.mapear(conn, "Acción USA", "AAPL", moneda="USD")
    s.guardar_precio(conn, "Acción USA", Decimal("110"))

    datos = m.queries()["cartera"]()
    assert datos["valor_total_texto"] == "100.00", "110 USD a 1,10 por euro"
    assert datos["tipos_el"], "la pantalla tiene que poder decir de cuándo son"


def test_unos_tipos_viejos_se_usan_y_se_fechán(conn, monkeypatch):
    """Sin red y con tipos de enero, se convierte y se dice la fecha."""
    from modules.markets import module as mod

    s.guardar_tipos(conn, {"EUR": Decimal("1"), "USD": Decimal("1.10")})
    conn.execute("UPDATE markets_tipo_cambio SET obtenido_en = ?",
                 ("2026-01-01T00:00:00+00:00",))
    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=4.0: {})

    datos = Cartera(lambda: nullcontext(conn)).queries()["cartera"]()
    assert datos["tipos_el"] == "2026-01-01"
    assert datos["tipos_viejos"] is True


def test_la_portada_no_refresca_los_tipos(conn, monkeypatch):
    """`refrescar=False` no sale a la red aunque no haya nada guardado."""
    from modules.markets import module as mod

    salidas = []
    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=4.0: salidas.append(1) or {})
    Cartera(lambda: nullcontext(conn)).queries()["cartera"](refrescar=False)
    assert salidas == []


# --- Histórico OHLC: máximo y mínimo son opcionales --------------------------
#
# El histórico guardaba `(instrumento, fecha, precio)`. Ahora puede guardar
# además el máximo y el mínimo de la sesión, y las filas anteriores quedan en
# NULL: no se rellenan ni se inventan.

def test_un_cierre_sin_maximo_ni_minimo_se_guarda_y_se_lee(conn):
    """El histórico de antes sigue leyéndose igual: precio y dos huecos."""
    s.guardar_cierres(conn, "Fondo X", [p.Cierre(fecha="2026-01-10", precio=Decimal("100"))])
    assert s.historial_precios(conn, "Fondo X") == [{
        "fecha": "2026-01-10", "precio": Decimal("100"),
        "maximo": None, "minimo": None,
    }]


def test_un_cierre_con_maximo_y_minimo_los_guarda(conn):
    s.guardar_cierres(conn, "Fondo X", [p.Cierre(
        fecha="2026-01-10", precio=Decimal("100"),
        maximo=Decimal("105"), minimo=Decimal("98"),
    )])
    fila = s.historial_precios(conn, "Fondo X")[0]
    assert fila["precio"] == Decimal("100")
    assert fila["maximo"] == Decimal("105")
    assert fila["minimo"] == Decimal("98")


def test_volver_a_guardar_sin_ohlc_no_borra_el_que_ya_estaba(conn):
    """Un refresco sin máximo ni mínimo actualiza el precio y no pierde el OHLC."""
    s.guardar_cierres(conn, "Fondo X", [p.Cierre(
        fecha="2026-01-10", precio=Decimal("100"),
        maximo=Decimal("105"), minimo=Decimal("98"),
    )])
    s.guardar_cierres(conn, "Fondo X", [p.Cierre(fecha="2026-01-10", precio=Decimal("101"))])
    fila = s.historial_precios(conn, "Fondo X")[0]
    assert fila["precio"] == Decimal("101")
    assert fila["maximo"] == Decimal("105")
    assert fila["minimo"] == Decimal("98")


def test_el_historial_sigue_siendo_idempotente(conn):
    """El mismo día no se duplica: es la regla que ya tenía."""
    cierre = p.Cierre(fecha="2026-01-10", precio=Decimal("100"))
    s.guardar_cierres(conn, "Fondo X", [cierre])
    s.guardar_cierres(conn, "Fondo X", [cierre])
    assert len(s.historial_precios(conn, "Fondo X")) == 1


def test_una_base_vieja_gana_las_columnas_y_conserva_sus_filas():
    """Una base creada antes del cambio se abre y se sigue escribiendo.

    `CREATE TABLE IF NOT EXISTS` no toca una tabla que ya existe, así que sin
    añadir las columnas el guardado fallaría en el portátil. Las filas que ya
    estaban quedan con máximo y mínimo en NULL.
    """
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(
        "CREATE TABLE markets_precio_historial ("
        "instrumento TEXT NOT NULL, fecha TEXT NOT NULL, precio TEXT NOT NULL, "
        "PRIMARY KEY (instrumento, fecha))"
    )
    c.execute("INSERT INTO markets_precio_historial VALUES ('Fondo X','2026-01-09','99')")

    assert s.historial_precios(c, "Fondo X") == [{
        "fecha": "2026-01-09", "precio": Decimal("99"),
        "maximo": None, "minimo": None,
    }]

    s.guardar_cierres(c, "Fondo X", [p.Cierre(
        fecha="2026-01-10", precio=Decimal("100"),
        maximo=Decimal("101"), minimo=Decimal("99"),
    )])
    filas = s.historial_precios(c, "Fondo X")
    assert [f["fecha"] for f in filas] == ["2026-01-09", "2026-01-10"]
    assert filas[1]["maximo"] == Decimal("101")


def test_la_valoracion_por_fecha_sigue_leyendo_solo_el_cierre(conn):
    """`valor_por_fecha` no cambia: usa el precio, tenga o no máximo y mínimo."""
    s.registrar(conn, op(fecha="2026-01-01", cant="10", precio="100"))
    s.guardar_cierres(conn, "Fondo X", [p.Cierre(
        fecha="2026-01-10", precio=Decimal("120"),
        maximo=Decimal("130"), minimo=Decimal("110"),
    )])
    assert s.valor_por_fecha(conn, "2026-01-10") == Decimal("1200.00")


# --- El parser de Yahoo: máximo y mínimo viajan en `Cierre` ------------------

def _crudo_yahoo(quote: dict, meta: dict | None = None) -> str:
    return json.dumps({"chart": {"result": [{
        "meta": {"regularMarketPrice": 11.0, "currency": "USD", **(meta or {})},
        "timestamp": [1767225600, 1767312000],
        "indicators": {"quote": [quote]},
    }]}})


def test_el_parser_trae_maximo_y_minimo_de_yahoo():
    cot = p.interpretar("AAPL", _crudo_yahoo({
        "close": [10.0, 11.0],
        "high": [10.5, 11.5],
        "low": [9.5, 10.5],
    }))
    assert [c.fecha for c in cot.cierres] == ["2026-01-01", "2026-01-02"]
    assert cot.cierres[0].precio == Decimal("10.0")
    assert cot.cierres[0].maximo == Decimal("10.5")
    assert cot.cierres[0].minimo == Decimal("9.5")


def test_un_cierre_sin_maximo_ni_minimo_es_valido():
    """Una respuesta que sólo trae cierres sigue funcionando, con huecos."""
    cot = p.interpretar("AAPL", _crudo_yahoo({"close": [10.0, 11.0]}))
    assert [c.precio for c in cot.cierres] == [Decimal("10.0"), Decimal("11.0")]
    assert cot.cierres[0].maximo is None
    assert cot.cierres[0].minimo is None


def test_un_dia_sin_maximo_no_arrastra_el_de_al_lado():
    """El hueco de un día es de ese día: no se rellena con el vecino."""
    cot = p.interpretar("AAPL", _crudo_yahoo({
        "close": [10.0, 11.0],
        "high": [10.5, None],
        "low": [9.5, 10.5],
    }))
    assert cot.cierres[1].precio == Decimal("11.0")
    assert cot.cierres[1].maximo is None
    assert cot.cierres[1].minimo == Decimal("10.5")


# --- El nombre del instrumento viaja en la misma respuesta de Yahoo ----------
#
# No se pide nada más: `meta` ya trae el nombre largo del valor. Se guarda en
# `markets_instrumento.nombre`, que es lo que la pantalla pinta en vez del
# ticker. Si la respuesta no lo trae, el nombre queda vacío: no se inventa.

def test_el_parser_de_yahoo_trae_el_nombre_del_instrumento():
    cot = p.interpretar("AAPL", _crudo_yahoo(
        {"close": [10.0, 11.0]}, meta={"longName": "Apple Inc."}))

    assert cot.nombre == "Apple Inc."


def test_el_parser_usa_el_nombre_corto_si_no_hay_largo():
    cot = p.interpretar("AAPL", _crudo_yahoo(
        {"close": [10.0]}, meta={"shortName": "Apple"}))

    assert cot.nombre == "Apple"


def test_sin_nombre_en_la_respuesta_el_nombre_queda_vacio():
    cot = p.interpretar("AAPL", _crudo_yahoo({"close": [10.0]}))

    assert cot.nombre == "", "un nombre inventado sería peor que ninguno"


class TransporteDeSeries:
    """Transporte falso: una serie por ticker, un fallo por ticker y memoria.

    Guarda cada ticker que se le pidió para poder afirmar que una referencia que
    ya es posición no se descarga dos veces. Ningún test sale a la red.
    """

    def __init__(self, series: dict, fallan: tuple = ()):
        self.series = series
        self.fallan = set(fallan)
        self.pedidos: list[str] = []

    def obtener(self, url: str, timeout=20.0) -> str:
        ticker = urllib.parse.unquote(url.rsplit("/", 1)[-1].split("?")[0])
        self.pedidos.append(ticker)
        if ticker in self.fallan:
            raise RuntimeError("sin datos")
        precios = self.series.get(ticker)
        if precios is None:
            raise RuntimeError(f"sin serie para {ticker}")
        marcas = [1767225600 + 86400 * i for i in range(len(precios))]
        return json.dumps({"chart": {"result": [{
            "meta": {"regularMarketPrice": precios[-1], "currency": "USD"},
            "timestamp": marcas,
            "indicators": {"quote": [{"close": precios}]},
        }]}})


# --- S4: BTC y ETH se descargan aunque no sean posiciones --------------------
#
# El análisis incluye dos referencias fijas de mercado. Sin serie no hay lectura
# técnica y la referencia vuelve «sin analizar», así que la serie la trae el
# mismo refresco que trae los precios de la cartera. Se guarda bajo el ticker y
# **no** se escribe `markets_precio`: una referencia no es una posición.


def test_actualizar_guarda_la_serie_de_las_referencias_bajo_su_ticker(
    conn, monkeypatch
):
    """S4: BTC-USD y ETH-USD quedan en el histórico con su ticker como nombre."""
    from modules.markets import module as mod

    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=20.0: {})
    s.mapear(conn, "AAPL", "AAPL", "accion", "USD")
    transporte = TransporteDeSeries({
        "AAPL": [100.0, 101.0],
        "BTC-USD": [60000.0 + i for i in range(25)],
        "ETH-USD": [3000.0 + i for i in range(25)],
    })
    m = Cartera(lambda: nullcontext(conn))

    r = m.actualizar(transporte=transporte)

    assert r["ok"] is True, r
    assert r["fallos"] == []
    # El nombre con el que se guarda es el que la referencia usa y el que
    # `historial_precios()` busca.
    assert len(s.historial_precios(conn, "BTC-USD")) == 25
    assert len(s.historial_precios(conn, "ETH-USD")) == 25
    assert s.historial_precios(conn, "BTC-USD")[0]["precio"] == Decimal("60000.0")


def test_una_referencia_que_ya_es_posicion_no_se_descarga_dos_veces(
    conn, monkeypatch
):
    """S4: si BTC-USD ya es una posición, el ticker se pide una sola vez."""
    from modules.markets import module as mod

    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=20.0: {})
    s.mapear(conn, "Bitcoin", "BTC-USD", "cripto", "USD")
    transporte = TransporteDeSeries({
        "BTC-USD": [60000.0 + i for i in range(25)],
        "ETH-USD": [3000.0 + i for i in range(25)],
    })
    m = Cartera(lambda: nullcontext(conn))

    r = m.actualizar(transporte=transporte)

    assert r["ok"] is True, r
    assert transporte.pedidos.count("BTC-USD") == 1
    # La posición se guarda con su nombre de Cartera, no con el ticker.
    assert s.historial_precios(conn, "Bitcoin")
    # La otra referencia sí se pide, y una sola vez.
    assert transporte.pedidos.count("ETH-USD") == 1
    assert s.historial_precios(conn, "ETH-USD")


def test_una_referencia_que_falla_no_rompe_el_refresco_y_se_dice(
    conn, monkeypatch
):
    """S4: una referencia caída es un fallo más, no un refresco roto."""
    from modules.markets import module as mod

    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=20.0: {})
    s.mapear(conn, "AAPL", "AAPL", "accion", "USD")
    transporte = TransporteDeSeries(
        {"AAPL": [100.0, 101.0],
         "ETH-USD": [3000.0 + i for i in range(25)]},
        fallan=("BTC-USD",),
    )
    m = Cartera(lambda: nullcontext(conn))

    r = m.actualizar(transporte=transporte)

    assert r["ok"] is True, r
    assert len(r["fallos"]) == 1, r["fallos"]
    assert "BTC-USD" in r["fallos"][0]
    assert "sin datos" in r["fallos"][0]
    # El fallo de una no se lleva por delante la serie de la otra.
    assert len(s.historial_precios(conn, "ETH-USD")) == 25


def test_actualizar_no_escribe_un_precio_de_cartera_para_una_referencia(
    conn, monkeypatch
):
    """S4: una referencia no es una posición: no tiene fila en `markets_precio`."""
    from modules.markets import module as mod

    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=20.0: {})
    s.mapear(conn, "AAPL", "AAPL", "accion", "USD")
    transporte = TransporteDeSeries({
        "AAPL": [100.0, 101.0],
        "BTC-USD": [60000.0 + i for i in range(25)],
        "ETH-USD": [3000.0 + i for i in range(25)],
    })
    m = Cartera(lambda: nullcontext(conn))

    m.actualizar(transporte=transporte)

    precios = s.precios(conn)
    assert "AAPL" in precios
    assert "BTC-USD" not in precios
    assert "ETH-USD" not in precios


def test_actualizar_guarda_el_nombre_que_publica_yahoo(conn, monkeypatch):
    """El nombre entra por donde ya entra el precio: la misma consulta."""
    from modules.markets import module as mod

    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=20.0: {})
    s.mapear(conn, "AAPL", "AAPL", "accion", "USD")
    m = Cartera(lambda: nullcontext(conn))

    class Transporte:
        def obtener(self, url, timeout=20.0):
            return json.dumps({"chart": {"result": [{
                "meta": {"regularMarketPrice": 100.0, "currency": "USD",
                         "longName": "Apple Inc."},
                "timestamp": [], "indicators": {"quote": [{}]},
            }]}})

    r = m.actualizar(transporte=Transporte())

    assert r["ok"] is True, r
    assert s.mapeos(conn)["AAPL"]["nombre"] == "Apple Inc."


def test_un_dia_sin_cierre_se_sigue_saltando():
    """La regla de antes no cambia: sin cierre no hay fila, aunque haya máximo."""
    cot = p.interpretar("AAPL", _crudo_yahoo({
        "close": [10.0, None],
        "high": [10.5, 11.5],
        "low": [9.5, 10.5],
    }))
    assert [c.fecha for c in cot.cierres] == ["2026-01-01"]
