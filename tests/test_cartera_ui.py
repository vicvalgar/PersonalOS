"""UI web de Cartera: qué explica la página al usuario.

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca.
"""

import os
import re
import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-cartera-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402
from modules.markets import service as mercados  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module", autouse=True)
def directorio_temporal():
    """El directorio temporal se borra al terminar el módulo."""
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    """Un cliente con una base recién creada: cada test arranca de cero."""
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()
    with TestClient(shell.app) as c:
        yield c


def _una_posicion_sin_ticker(cliente) -> None:
    r = cliente.post("/api/cartera", json={
        "fecha": "2026-01-10", "instrumento": "Fondo X", "clase": "fondo",
        "tipo": "compra", "cantidad": "10", "precio": "100",
    })
    assert r.json()["ok"], r.json()


def _posicion(cliente, instrumento: str, cantidad: str, precio: str,
              moneda: str = "EUR", clase: str = "fondo") -> None:
    r = cliente.post("/api/cartera", json={
        "fecha": "2026-01-10", "instrumento": instrumento, "clase": clase,
        "tipo": "compra", "cantidad": cantidad, "precio": precio,
        "moneda": moneda,
    })
    assert r.json()["ok"], r.json()


def _precio(instrumento: str, precio: str) -> None:
    """Deja un precio guardado: sin precio no hay valor, y sin valor no hay peso."""
    with shell.conexion() as conn:
        mercados.guardar_precio(conn, instrumento, mercados.a_decimal(precio))


def _nombre(instrumento: str, nombre: str, ticker: str = "",
            clase: str = "fondo", moneda: str = "EUR") -> None:
    """Deja el nombre legible de un instrumento, como lo deja la consulta de precios.

    Un fondo no tiene ticker: su código es el ISIN, que es con lo que se guarda
    la posición. El nombre va aparte, en `markets_instrumento.nombre`.
    """
    with shell.conexion() as conn:
        mercados.mapear(conn, instrumento, ticker, clase, moneda, nombre=nombre)


def test_la_pagina_explica_que_es_un_ticker(cliente):
    """Sin la explicación, «Asignar ticker» pide un dato que nadie sabe qué es."""
    _una_posicion_sin_ticker(cliente)

    html = cliente.get("/modulo/cartera").text

    assert "Asignar ticker" in html
    assert "El ticker es el código con el que Yahoo conoce ese instrumento" in html
    assert "IWDA.AS" in html


def test_la_composicion_ordena_las_barras_por_peso(cliente):
    """Dos posiciones de valor distinto: la de más peso arriba, con su porcentaje.

    Las barras comparten una sola escala: la mayor ocupa el ancho entero y el
    resto se mide contra ella, así que las longitudes se comparan de un vistazo.
    """
    _posicion(cliente, "Fondo Grande", "10", "100")
    _posicion(cliente, "Fondo Chico", "10", "100")
    _precio("Fondo Grande", "120")  # 10 × 120 = 1200
    _precio("Fondo Chico", "40")    # 10 × 40  =  400

    html = cliente.get("/modulo/cartera").text

    assert "Composición" in html
    grande, chico = html.index("Fondo Grande"), html.index("Fondo Chico")
    assert grande < chico, "el instrumento de más peso va primero"
    assert "75.0 %" in html[grande:chico]
    assert "25.0 %" in html
    assert "width: 100.0%" in html  # la mayor define la escala
    assert "width: 33.3%" in html   # 400 sobre 1200


def test_la_composicion_y_la_tabla_ensenan_el_nombre_de_la_clase(cliente):
    """La clase se guarda por código y se lee por nombre: «accion» es «Acción».

    El nombre lo pone el módulo, que es quien tiene el vocabulario; la plantilla
    pinta lo que recibe y no traduce por su cuenta. Los dos sitios donde la
    clase se imprime —la composición y la tabla de posiciones— dicen lo mismo.
    """
    _posicion(cliente, "Fondo Grande", "10", "100", clase="accion")
    _posicion(cliente, "Fondo Chico", "10", "100", clase="materia")
    _precio("Fondo Grande", "120")
    _precio("Fondo Chico", "40")

    html = cliente.get("/modulo/cartera").text

    assert "<small>Acción</small>" in html, "la composición sigue pintando el código"
    assert "<small>Materia prima</small>" in html
    assert '<span class="clase">Acción</span>' in html
    assert '<span class="clase">Materia prima</span>' in html
    for codigo in (">accion<", ">materia<"):
        assert codigo not in html, f"la pantalla sigue enseñando el código {codigo}"


# --- A9: el nombre del fondo, no su código -----------------------------------
#
# «En cartera falta nombres de los fondos, no sus códigos». El nombre vive en
# `markets_instrumento.nombre`; la fila lo pinta como etiqueta principal y el
# código —el ticker o, en un fondo, su ISIN— queda debajo como contexto, en el
# `<small>` que ya existía.

def test_la_composicion_pinta_el_nombre_del_fondo_y_el_isin_debajo(cliente):
    _posicion(cliente, "IE00BYX5MX67", "10", "100")
    _precio("IE00BYX5MX67", "100")
    _nombre("IE00BYX5MX67", "Vanguard Global Stock")

    html = cliente.get("/modulo/cartera").text
    fila = re.search(r'<div class="composicion-fila">(.*?)</div>', html, re.S).group(1)

    assert "Vanguard Global Stock" in fila, "la fila sigue pintando el código"
    assert "<small>IE00BYX5MX67 · Fondo</small>" in fila, (
        "el código va debajo del nombre, como contexto"
    )
    assert ">IE00BYX5MX67<" not in fila, "el ISIN es contexto, no la etiqueta"


def test_la_tabla_de_posiciones_pinta_el_nombre_y_el_codigo_debajo(cliente):
    _posicion(cliente, "IE00BYX5MX67", "10", "100")
    _precio("IE00BYX5MX67", "100")
    _nombre("IE00BYX5MX67", "Vanguard Global Stock")

    fila = _filas_de_posiciones(cliente.get("/modulo/cartera").text)[0]

    assert "Vanguard Global Stock" in fila
    assert '<span class="clase">IE00BYX5MX67 · Fondo</span>' in fila
    assert ">IE00BYX5MX67<br>" not in fila, "la posición sigue abriendo con el código"


def test_un_instrumento_sin_nombre_se_pinta_con_su_codigo_y_no_lo_repite(cliente):
    """Sin nombre guardado se pinta el código, que es lo único que se sabe.

    Y no se lee dos veces: la etiqueta ya es el código, así que el pie de la
    fila se queda con la clase. Un nombre inventado sería peor que ninguno.
    """
    _posicion(cliente, "NVDA", "10", "100", clase="accion")
    _precio("NVDA", "100")
    _nombre("NVDA", "", ticker="NVDA", clase="accion")

    html = cliente.get("/modulo/cartera").text
    fila = re.search(r'<div class="composicion-fila">(.*?)</div>', html, re.S).group(1)

    assert ">NVDA" in fila
    assert "<small>Acción</small>" in fila, "el código se lee dos veces en la misma fila"


def test_un_fondo_con_nombre_y_sin_ticker_sigue_pidiendo_su_ticker(cliente):
    """El nombre no es un ticker: el fondo sigue en la lista de asignar ticker.

    Y la tarjeta de precios no lo cuenta como instrumento con ticker: contar
    filas de `markets_instrumento` diría que sí y ofrecería pedir un precio que
    no se puede pedir.
    """
    _posicion(cliente, "IE00BYX5MX67", "10", "100")
    _precio("IE00BYX5MX67", "100")
    _nombre("IE00BYX5MX67", "Vanguard Global Stock")

    html = cliente.get("/modulo/cartera").text

    assert "Asignar ticker" in html
    assert "Vanguard Global Stock" in html[html.index("Asignar ticker"):]
    assert "ninguno con ticker todavía" in html


def test_el_codigo_de_la_clase_se_queda_en_la_base(cliente):
    """El nombre es de la pantalla: la base sigue guardando el código, sin migrar."""
    _posicion(cliente, "Fondo Grande", "10", "100", clase="materia")

    cliente.get("/modulo/cartera")

    with shell.conexion() as conn:
        guardadas = {
            fila["clase"]
            for fila in conn.execute("SELECT clase FROM markets_operacion")
        }
    assert guardadas == {"materia"}, "la pantalla escribió el nombre en la base"


def test_cada_clase_del_servicio_tiene_su_nombre():
    """Una clase sin nombre se pintaría por código, en silencio.

    El mapa y la tupla de clases viven juntos en el servicio: añadir una clase
    sin su nombre rompe este test y no una fila con «gestionado» a la vista.
    """
    assert set(mercados.NOMBRES_CLASE) == set(mercados.CLASES)
    assert mercados.nombre_clase("fondo") == "Fondo"
    assert mercados.nombre_clase("materia") == "Materia prima"
    assert mercados.nombre_clase("raro") == "raro", (
        "un código que el mapa no conoce se pinta tal cual: no se inventa un nombre"
    )


def test_sin_posiciones_no_se_dibuja_la_composicion(cliente):
    """Sin posiciones no hay nada que repartir: queda el estado vacío, sin cáscara."""
    html = cliente.get("/modulo/cartera").text

    assert "Composición" not in html
    assert "Sin posiciones" in html


def test_un_instrumento_sin_precio_queda_fuera_del_reparto(cliente):
    """Sin precio no hay valor: no se inventa un peso, se dice aparte."""
    _posicion(cliente, "Fondo Grande", "10", "100")
    _posicion(cliente, "Fondo Chico", "10", "100")
    _precio("Fondo Grande", "120")

    html = cliente.get("/modulo/cartera").text

    assert "100.0 %" in html
    assert "Fondo Chico: sin precio, fuera del reparto" in html


def test_la_composicion_separa_las_dos_razones_para_quedar_fuera(cliente, monkeypatch):
    """Sin precio y sin tipo de cambio son problemas distintos, y se dicen aparte.

    El instrumento en dólares no tiene tasa: no pesa, no vale cero y no aparece
    en una fila. Sólo se nombra en el pie, con su motivo.
    """
    monkeypatch.setattr("modules.markets.precios.tipos_ecb",
                        lambda transporte=None, timeout=20.0: {})
    _posicion(cliente, "Fondo Grande", "10", "100")
    _posicion(cliente, "Fondo Chico", "10", "100")
    _posicion(cliente, "Bitcoin", "1", "100", moneda="USD")
    _precio("Fondo Grande", "120")
    _precio("Bitcoin", "100")

    html = cliente.get("/modulo/cartera").text

    assert "100.0 %" in html
    assert "Fondo Chico: sin precio, fuera del reparto" in html
    assert "Bitcoin (USD): sin tipo de cambio, fuera del reparto" in html
    assert ">0.0 %" not in html, "lo que no se puede valorar no pesa cero"

    seccion = html[html.index("Composición"):html.index("Nueva operación")]
    assert seccion.index("Bitcoin") > seccion.index("composicion-pie"), \
        "el instrumento sin tasa sólo se nombra en el pie, nunca en una fila"


def test_la_tabla_pinta_los_importes_ya_redondeados(cliente):
    """El redondeo se decide en el módulo, con exponente explícito, no en la plantilla.

    La plantilla convertía el `Decimal` a `float` para redondear, que puede mover un
    céntimo y contradice la regla del proyecto. Ahora pinta texto ya redondeado.

    El caso deja fijada además una regla que sorprende: el coste se redondea **al
    céntimo al registrar** (3 x 10,125 = 30,375 -> 30,38), así que el coste medio es
    30,38 / 3 = 10,1267 y se pinta 10,13, no 10,12. El redondeo bancario del borde
    exacto se prueba aparte, en `test_redondeo_bancario_no_sesga`.
    """
    _posicion(cliente, "Fondo X", cantidad="3", precio="10.125")
    _precio("Fondo X", "10.125")

    html = cliente.get("/modulo/cartera").text

    assert "3.0000 a 10.13 EUR" in html
    assert "30.38 EUR" in html


# --- El peso por clase, el peso por acción y la variación --------------------
#
# El usuario pidió dos cortes más del reparto y saber si cada posición va arriba
# o abajo de su coste. El de esconder una clase se resuelve en el servidor: la
# clase viaja en la URL y la página se vuelve a dibujar, sin una línea de script.

def _reparto(html: str) -> str:
    """La tarjeta del peso por clase: del título a la tabla de posiciones."""
    assert "Peso por clase" in html, "no se dibujó el reparto por clase"
    return html[html.index("Peso por clase"):html.index('<div class="card tabla-posiciones">')]


def test_esconder_una_clase_la_quita_del_grafico_y_del_total(cliente):
    """El enlace del gráfico no necesita JavaScript: la clase oculta va en la URL.

    Se pide la misma página con `?sin=efectivo` y el efectivo no está en el
    gráfico ni en el total; el pie dice cuál se escondió y ofrece la vuelta, así
    que el estado se deshace con el teclado y sobrevive a recargar esa URL.
    """
    _posicion(cliente, "Fondo Grande", "10", "100", clase="fondo")
    _posicion(cliente, "Caja", "1000", "1", clase="efectivo")
    _precio("Fondo Grande", "100")  # 10 × 100 = 1000
    _precio("Caja", "1")           # 1000 × 1  = 1000

    completo = _reparto(cliente.get("/modulo/cartera").text)
    assert completo.count('<li class="reparto-fila">') == 2
    assert '<span class="reparto-nombre">Efectivo</span>' in completo
    assert "Total 2000.00 EUR" in completo
    assert 'href="?sin=efectivo"' in completo, "el enlace lleva la clase en la URL"

    oculto = _reparto(cliente.get("/modulo/cartera?sin=efectivo").text)
    assert oculto.count('<li class="reparto-fila">') == 1
    assert '<span class="reparto-nombre">Efectivo</span>' not in oculto, (
        "la clase escondida sigue en el gráfico"
    )
    assert "Total 1000.00 EUR" in oculto, "esconder la clase baja el total"
    assert "100.0 %" in oculto, "lo que queda se reparte sobre lo visible"
    assert "Sin Efectivo" in oculto, "el pie dice cuál se escondió"
    assert 'href="?"' in oculto, "el estado se puede deshacer"


# --- A12: sobran dos bloques ------------------------------------------------
#
# «el cuadro de peso de cada accion y el recuadro de abajo con los gráficos
# interactivos sobrarian». Se quedan Composición y Peso por clase: el peso de
# cada acción y el gráfico del valor de la cartera se van enteros.

def test_la_pantalla_ya_no_trae_el_peso_de_cada_accion(cliente):
    _posicion(cliente, "Inditex", "5", "30", clase="accion")
    _posicion(cliente, "Fondo Grande", "10", "100")
    _precio("Inditex", "30")
    _precio("Fondo Grande", "100")

    html = cliente.get("/modulo/cartera").text

    assert "Composición" in html, "el resumen de arriba se queda"
    assert "Peso por clase" in html, "el reparto por clase se queda"
    assert "Peso de cada acción" not in html
    assert "Peso dentro de las acciones" not in html


def test_la_pantalla_ya_no_trae_el_grafico_del_valor_de_la_cartera(cliente):
    """El recuadro de abajo con los gráficos se va entero.

    Se deja histórico de valoración guardado —dos días, que es lo que hace
    falta para que la línea se dibuje— porque sin serie el bloque tampoco
    aparecía y el test no probaría nada.
    """
    _posicion(cliente, "Fondo X", "10", "100")
    _precio("Fondo X", "120")
    with shell.conexion() as conn:
        mercados.guardar_valoracion(conn, "2026-01-09", Decimal("1000"), Decimal("1000"))
        mercados.guardar_valoracion(conn, "2026-01-10", Decimal("1200"), Decimal("1000"))

    html = cliente.get("/modulo/cartera").text

    assert "Valor de la cartera" not in html
    assert 'class="card grafico"' not in html
    assert "<polyline" not in html
    assert "Composición" in html, "el resumen de arriba se queda"


def test_cada_posicion_dice_si_va_arriba_o_abajo_de_su_coste(cliente):
    """Arriba y abajo en % sobre el coste medio, con la palabra, no sólo el color.

    El coste medio es 100: 120 va un +20 % arriba y 80 un -20 % abajo. La
    posición sin precio no lleva porcentaje —un 0 % afirmaría que está en
    tablas— y la palabra es la que dice el signo (WCAG 1.4.1).
    """
    _posicion(cliente, "Abajo", "10", "100")
    _posicion(cliente, "Arriba", "10", "100")
    _posicion(cliente, "Sin precio", "10", "100")
    _precio("Abajo", "80")
    _precio("Arriba", "120")

    abajo, arriba, sin_precio, _total = _filas_de_posiciones(
        cliente.get("/modulo/cartera").text
    )

    assert "abajo -20.0 %" in abajo
    assert 'class="posicion-variacion baja"' in abajo
    assert "arriba +20.0 %" in arriba
    assert 'class="posicion-variacion sube"' in arriba
    assert "sin precio" in sin_precio
    assert "%" not in sin_precio, "sin precio no hay porcentaje, ni un 0 %"


# --- S4: la densidad por debajo de 600 px ------------------------------------
#
# A 360 px el contenido tiene 328 px. La fila de tres columnas parte «10 a 250,00
# EUR» y deja el valor pegado al borde derecho; la composición esconde el valor en
# euros y la barra. Por debajo de 600 px las dos tablas se apilan y cada fila lleva
# escrita la etiqueta que en escritorio pone la cabecera: la cabecera desaparece,
# el dato no.

DENSIDAD = "/* --- Densidad por debajo de 600 px"


def _hoja() -> str:
    return (RAIZ / "ui" / "static" / "tokens.css").read_text(encoding="utf-8")


def _densidad() -> str:
    """El bloque de densidad: de su cabecera al final de la hoja."""
    css = _hoja()
    assert DENSIDAD in css, "tokens.css no tiene el bloque de densidad de 600 px"
    return css[css.index(DENSIDAD):]


def _media_estrecha() -> str:
    """El cuerpo del `@media (max-width: 599px)` del bloque de densidad."""
    encontrado = re.search(r"@media \(max-width: 599px\) \{(.*?)\n\}", _densidad(), re.S)
    assert encontrado, "el bloque de densidad no declara la media query de 599 px"
    return encontrado.group(1)


def _filas_de_posiciones(html: str) -> list[str]:
    """Las filas de la tabla de posiciones, sin la cabecera: una por posición y el total.

    Las filas no llevan `div` dentro, así que cortar por la marca de la fila
    siguiente es seguro.
    """
    assert '<div class="card tabla-posiciones">' in html, (
        "la tabla de posiciones no está marcada: la densidad no se puede acotar a ella"
    )
    trozos = html.split('<div class="card tabla-posiciones">')[1].split('<div class="fila')[1:]
    return [trozo for trozo in trozos if not trozo.startswith(' cabecera"')]


def test_por_debajo_de_600_la_tabla_de_posiciones_se_apila_con_su_etiqueta(cliente):
    _posicion(cliente, "Fondo X", "10", "100")

    html = cliente.get("/modulo/cartera").text
    filas = _filas_de_posiciones(html)
    estrecho = _media_estrecha()

    assert len(filas) == 2, "una fila por posición y la del total"
    posicion, total = filas
    assert '<span class="etiqueta-campo">Cantidad · coste medio</span>' in posicion
    assert '<span class="etiqueta-campo">Valor</span>' in posicion
    assert '<span class="etiqueta-campo">Valor</span>' in total, (
        "la fila del total también se apila: su valor necesita la etiqueta"
    )

    assert re.search(
        r"\.tabla-posiciones \.fila \{[^}]*grid-template-columns: minmax\(0, 1fr\);", estrecho
    ), "por debajo de 600 px la tabla de posiciones sigue en tres columnas"
    assert re.search(r"\.tabla-posiciones \.fila\.cabecera \{ display: none; \}", estrecho), (
        "la cabecera de la tabla apilada sobra: las etiquetas van en cada fila"
    )
    # En escritorio la etiqueta no se pinta: la pone la cabecera.
    assert re.search(r"\.etiqueta-campo \{ display: none; \}", _densidad())


def test_la_composicion_no_esconde_el_valor_ni_el_peso_en_estrecho(cliente):
    """La regla vieja de 640 px ocultaba el valor en euros y la barra: esconder
    un dato que decide. En estrecho se apila con su etiqueta."""
    _posicion(cliente, "Fondo X", "10", "100")
    _precio("Fondo X", "120")

    html = cliente.get("/modulo/cartera").text
    fila = re.search(r'<div class="composicion-fila">(.*?)</div>', html, re.S)
    assert fila, "la composición no tiene filas"
    assert '<span class="etiqueta-campo">Peso</span>' in fila.group(1)
    assert '<span class="etiqueta-campo">Valor</span>' in fila.group(1)

    for oculto in (".composicion-valor", ".composicion-pct", ".composicion-carril"):
        assert not re.search(rf"{re.escape(oculto)}\s*\{{[^}}]*display:\s*none", _hoja()), (
            f"{oculto} se esconde: es un dato que decide"
        )
    assert re.search(
        r"\.composicion-fila \{[^}]*grid-template-columns: minmax\(0, 1fr\);", _media_estrecha()
    ), "por debajo de 600 px la composición sigue en cuatro columnas"


def test_por_debajo_de_600_la_tipografia_del_contenido_baja_un_escalon_y_la_barra_no():
    """S4: un escalón menos en el contenido. Los tokens son heredables y se
    declaran sobre `main`, así que la barra lateral y el menú móvil conservan su
    tamaño: lo que se aprieta es el contenido, no la navegación."""
    raiz = re.search(r":root \{(.*?)\n\}", _hoja(), re.S).group(1)
    contenido = re.search(r"main \{(.*?)\}", _media_estrecha(), re.S).group(1)

    def tamanos(cuerpo: str) -> dict[str, int]:
        return {n: int(v) for n, v in re.findall(r"(--text-[a-z0-9]+):\s*(\d+)px", cuerpo)}

    sistema, estrecho = tamanos(raiz), tamanos(contenido)
    assert sistema, "la raíz no declara los tamaños de texto"
    assert set(estrecho) == set(sistema), (
        "el escalón del contenido no cubre todos los tamaños: quedaría texto a dos escalas"
    )
    for nombre, valor in estrecho.items():
        assert valor < sistema[nombre], (
            f"{nombre} no baja un escalón: {valor} px contra {sistema[nombre]} px"
        )
    assert "font-size: var(--text-base);" in contenido, (
        "sin `font-size` en `main`, el texto que no declara tamaño hereda el del `body`"
    )
    for fuera in ("aside", "nav", ".menu-movil", ".marca"):
        assert not re.search(rf"(^|\n)\s*{re.escape(fuera)}[ ,{{]", _media_estrecha()), (
            f"el escalón toca la barra ({fuera}): la navegación no se aprieta"
        )


def test_en_escritorio_la_tabla_y_la_medida_de_lectura_siguen_igual():
    """Lo que no cambia: la fila de tres columnas, la medida de lectura y el
    tamaño base del sistema.

    Lo que sí cambió: el tope de `main` pasa de 880 a 1200 y se centra. Con 880
    y sin centrar quedaba una banda muerta a la derecha en cuanto la ventana
    pasaba de 1164 px, y las tarjetas se apretaban contra ella.
    """
    css = _hoja()

    assert "grid-template-columns: 110px 1fr auto;" in css, "la fila de escritorio cambió"
    assert "max-width: 1200px;" in css, "el tope de main no es el nuevo"
    assert "margin-inline: auto;" in css, "sin centrar, el tope arrincona a la izquierda"
    assert "max-width: 880px" not in css, "el tope viejo dejaba banda muerta a la derecha"
    # La medida de lectura no la lleva `main`: la llevan sus bloques.
    assert "max-width: 62ch;" in css, "se perdió la medida de lectura"
    assert "--text-base: 15px;" in re.search(r":root \{(.*?)\n\}", css, re.S).group(1)


def test_los_graficos_nuevos_no_traen_javascript(cliente, monkeypatch):
    """La interacción del reparto la resuelve el servidor, no un script.

    La pantalla de la cartera **ya** traía un `<script>` antes de esta tarea, el
    que da vida a «Actualizar precios», «Asignar ticker» y «Nueva operación»
    contra los endpoints JSON. Así que lo que se fija no es «la página no tiene
    JavaScript» —sería falso y no es lo que se pidió—, sino que los gráficos
    nuevos no añaden ninguno: quitar una clase es un `<a href>` y una recarga.
    """
    _posicion(cliente, "Fondo Grande", "10", "100")
    _posicion(cliente, "Inditex", "5", "30", clase="accion")
    _precio("Fondo Grande", "100")
    _precio("Inditex", "30")
    html = cliente.get("/modulo/cartera").text
    assert "Peso por clase" in html

    desde = html.index("Peso por clase")
    # El reparto por clase termina donde empieza la tabla de posiciones: lo que
    # venga después (precios, alta de operación) ya traía su `<script>` de antes.
    hasta = html.index('<div class="card tabla-posiciones">')
    seccion = html[desde:hasta]
    assert "<script" not in seccion, (
        "los gráficos nuevos metieron JavaScript: quitar una clase tiene que ser "
        "un enlace y una recarga, no un script"
    )


# --- La edad de los precios --------------------------------------------------
#
# El usuario preguntó si la cartera se refresca sola cada día. La decisión fue
# que no: un refresco automático puede colgar la pantalla si la fuente de precios
# no contesta. En su lugar la pantalla dice cuánto tienen los precios, al lado
# del único camino a un precio nuevo, que sigue siendo «Actualizar precios».

def _precio_de_hace(instrumento: str, precio: str, dias: int) -> None:
    """Deja un precio guardado con el sello de hace `dias` días.

    Se reescribe `actualizado` con el mismo reloj que usa `guardar_precio`
    —`datetime('now')`, que en SQLite es UTC—, así el test no depende de la hora
    ni de la zona horaria del equipo que lo corre.
    """
    with shell.conexion() as conn:
        mercados.guardar_precio(conn, instrumento, mercados.a_decimal(precio))
        conn.execute(
            "UPDATE markets_precio SET actualizado = datetime('now', ?) "
            "WHERE instrumento = ?",
            (f"-{dias} days", instrumento),
        )


def _bloque_de_precios(html: str) -> str:
    """La tarjeta de precios: del título a la sección siguiente."""
    assert "<h2>Precios</h2>" in html, "no se dibujó la tarjeta de precios"
    return html[html.index("<h2>Precios</h2>"):html.index("<h2>Nueva operación</h2>")]


def _linea_de_edad(bloque: str) -> str:
    """El texto de la edad, sin la etiqueta que lo envuelve."""
    encontrado = re.search(
        r'<p class="edad-precios[^"]*" id="precios-edad">(.*?)</p>', bloque, re.S
    )
    assert encontrado, "la tarjeta de precios no dice la edad de los precios"
    return encontrado.group(1).strip()


def test_un_precio_de_hoy_se_lee_como_de_hoy_y_no_lleva_aviso(cliente):
    """Un precio buscado hoy no envejece nada: se dice y no se avisa de nada."""
    _posicion(cliente, "Fondo X", "10", "100")
    _precio_de_hace("Fondo X", "120", 0)

    bloque = _bloque_de_precios(cliente.get("/modulo/cartera").text)

    assert _linea_de_edad(bloque) == "Precios de hoy"
    assert '<p class="edad-precios meta" id="precios-edad">' in bloque, (
        "un precio de hoy no es un aviso: se pinta como nota al lado del botón"
    )


def test_un_precio_de_hace_cinco_dias_lleva_aviso_con_los_dias(cliente):
    """Pasado el umbral la edad no es una nota al pie: es un aviso con el número.

    El número es el que se lee —«hace 5 días»—, no un «desactualizado» que
    obligue a abrir otra pantalla para saber cuánto.
    """
    _posicion(cliente, "Fondo X", "10", "100")
    _precio_de_hace("Fondo X", "120", 5)

    bloque = _bloque_de_precios(cliente.get("/modulo/cartera").text)

    assert _linea_de_edad(bloque) == "Precios de hace 5 días"
    assert '<p class="edad-precios aviso" id="precios-edad">' in bloque, (
        "un precio de hace cinco días se pinta como aviso, no como nota al pie"
    )


def test_una_posicion_sin_precio_no_se_da_por_al_dia(cliente):
    """Con una posición sin precio el total está incompleto: no puede decir «hoy».

    La frase da la fecha del precio más viejo que sí existe y nombra el hueco.
    Un «Precios de hoy» con una posición fuera del total afirmaría que la
    cartera está al día cuando no lo está.
    """
    _posicion(cliente, "Fondo Grande", "10", "100")
    _posicion(cliente, "Fondo Chico", "10", "100")
    _precio_de_hace("Fondo Grande", "120", 0)

    bloque = _bloque_de_precios(cliente.get("/modulo/cartera").text)
    linea = _linea_de_edad(bloque)

    assert "hoy" not in linea, "una posición sin precio no puede darse por al día"
    assert "Fondo Chico" in linea, "el hueco se nombra, no se esconde"
    assert '<p class="edad-precios aviso" id="precios-edad">' in bloque


def test_la_tarjeta_de_precios_sigue_sin_javascript(cliente):
    """La edad la calcula el servidor: el bloque de precios no mete un `<script>`.

    La página ya traía uno —el de «Actualizar precios», «Asignar ticker» y «Nueva
    operación»—, así que lo que se fija es que la edad no añade otro: ni un
    temporizador que refresque solo, ni una llamada al abrir la pantalla.
    """
    _posicion(cliente, "Fondo X", "10", "100")
    _precio_de_hace("Fondo X", "120", 5)

    bloque = _bloque_de_precios(cliente.get("/modulo/cartera").text)

    assert "Precios de hace 5 días" in bloque
    assert "<script" not in bloque
