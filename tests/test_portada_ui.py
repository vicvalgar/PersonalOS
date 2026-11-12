"""UI de la portada: la raíz de la app, con sus cuatro bloques.

Dirección 01, «Columna diaria» (`design/dashboard/01-columna-diaria.html`): una
columna estrecha con la fecha y el clima, y otra ancha con la cartera, las notas
y lo que espera una decisión. Cada bloque pinta lo que su módulo ya devuelve: la
portada no añade consultas ni inventa la cifra que falta.

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca. La previsión se
siembra en la caché del módulo —el camino real de lectura— y el buscador de
pruebas falla, así que ningún test toca la red. El vault de Notas se apunta a un
directorio temporal: la bandeja se lee de verdad, pero nunca del vault real.
"""

import os
import re
import shutil
import tempfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-portada-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402
from modules.finance import service as fin  # noqa: E402
from modules.markets import service as mercados  # noqa: E402
from modules.weather import service as clima  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
CSS = (RAIZ / "ui" / "static" / "tokens.css").read_text(encoding="utf-8")

# Previsión de mentira con fechas fijas: el viernes 6 de noviembre es «hoy» y los
# cuatro días siguientes son los que enseña la portada. El lunes 9 no trae
# probabilidad: es el día que demuestra que sin dato hay una raya, nunca un 0 %.
PAYLOAD = {
    "daily": {
        "time": ["2026-11-06", "2026-11-07", "2026-11-08", "2026-11-09", "2026-11-10"],
        "weather_code": [0, 3, 63, 51, 2],
        "temperature_2m_max": [24.4, 25.1, 19.8, 18.2, 17.0],
        "temperature_2m_min": [12.1, 13.0, 11.4, 10.9, 9.8],
        "precipitation_sum": [0.0, 0.0, 4.2, 11.6, 0.0],
        "precipitation_probability_max": [5, 10, 80, None, 0],
        "wind_speed_10m_max": [12.0, 15.5, 28.3, 31.0, 8.0],
    },
}


def _sin_red(*_args, **_kwargs):
    """El buscador de pruebas: sin caché, el módulo devuelve su estado vacío."""
    raise RuntimeError("sin red en las pruebas")


def _modulo(nombre: str):
    return next(m for m in shell.modulos if m.nombre == nombre)


@pytest.fixture(scope="module", autouse=True)
def directorio_temporal():
    """El directorio temporal se borra al terminar el módulo."""
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    """Un cliente con una base recién creada y sin red: cada test arranca de cero.

    Los tipos del BCE se resuelven con el euro a 1, y el buscador de la previsión
    falla: sin caché sembrada, el módulo devuelve `dias` vacío. La bandeja de
    Notas se apunta a un vault vacío del propio test, así que la portada no lee
    el vault de verdad. Ningún test sale a internet ni toca datos del usuario.
    """
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    monkeypatch.setattr("modules.markets.precios.tipos_ecb",
                        lambda transporte=None, timeout=20.0: {"EUR": Decimal("1")})
    monkeypatch.setattr(_modulo("clima").prevision.__func__, "__defaults__", (_sin_red,))
    _vault_temporal(monkeypatch, tmp_path / "vault")
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()
    with TestClient(shell.app) as c:
        yield c


def _pagina(cliente) -> str:
    r = cliente.get("/")
    assert r.status_code == 200, r.text
    return r.text


def _bloques(html: str) -> list[str]:
    """Los bloques de la rejilla, en el orden en que se pintan.

    Los seis son tarjetas de la rejilla: el del tiempo también, desde que dejó de
    ser una minisla con forma de móvil fuera de las columnas (S2).
    """
    rejilla = re.search(r'<div class="portada(?:\s+portada-una)?">', html)
    assert rejilla, "la portada no tiene rejilla"
    return re.findall(
        r'<section class="[^"]*widget[^"]*" id="(portada-[a-z]+)"',
        html[rejilla.start():],
    )


def _seccion(html: str, ident: str) -> str:
    """El trozo de HTML de un bloque de la portada, de su apertura a su cierre."""
    encontrado = re.search(
        rf'<section class="[^"]*widget[^"]*" id="{ident}".*?</section>', html, re.S
    )
    assert encontrado, f"la portada no tiene el bloque {ident}"
    return encontrado.group(0)


def _sembrar_clima(hoy: int | None = None) -> None:
    """Deja la previsión en la caché del módulo: el camino real, sin red.

    `hoy` cambia el código WMO del primer día, que es el que dibuja la tarjeta
    del tiempo y decide el cielo del fondo.
    """
    payload = PAYLOAD
    if hoy is not None:
        payload = {**PAYLOAD, "daily": {
            **PAYLOAD["daily"],
            "weather_code": [hoy] + PAYLOAD["daily"]["weather_code"][1:],
        }}
    with shell.conexion() as conn:
        clima.guardar_cache(conn, clima.celda(), payload)


def _posicion(cliente, instrumento: str, cantidad: str, precio: str) -> None:
    r = cliente.post("/api/cartera", json={
        "fecha": "2026-01-10", "instrumento": instrumento, "clase": "fondo",
        "tipo": "compra", "cantidad": cantidad, "precio": precio,
    })
    assert r.json()["ok"], r.json()


def _precio(instrumento: str, precio: str) -> None:
    with shell.conexion() as conn:
        mercados.guardar_precio(conn, instrumento, mercados.a_decimal(precio))


def _valoracion(fecha: str, valor: str, coste: str) -> None:
    """Una valoración guardada: lo que el módulo escribe al actualizar precios."""
    with shell.conexion() as conn:
        mercados.guardar_valoracion(conn, fecha,
                                    Decimal(valor), Decimal(coste))


def _vault_temporal(monkeypatch, raiz: Path) -> None:
    """Apunta la bandeja de Notas a un vault de mentira, nunca al de verdad."""
    monkeypatch.setattr(_modulo("captura"), "_vaults", (
        SimpleNamespace(nombre="general", presente=True, ruta=raiz),
    ))


# --- La raíz de la app -------------------------------------------------------

def test_la_raiz_sirve_la_portada_y_no_redirige_al_modulo_de_notas(cliente):
    """S4: quien entra a la raíz ve la portada, no un módulo."""
    r = cliente.get("/", follow_redirects=False)

    assert r.status_code == 200, "la raíz responde con la portada, no con un 307"
    assert not r.history, "la raíz ya no redirige"
    assert "<h1>Portada</h1>" in r.text
    assert "Lo que anotaste y todavía no organizaste" not in r.text, \
        "la raíz ya no es la bandeja de Notas"


def test_los_cuatro_bloques_tienen_su_titulo(cliente):
    """S2, S3, S5: el tiempo, la cartera, las notas y lo que espera decisión."""
    html = _pagina(cliente)

    for ident, titulo in (
        ("portada-clima", "El tiempo"),
        ("portada-cartera", "Cartera"),
        ("portada-notas", "Notas sin organizar"),
        ("portada-pendientes", "Pendiente de decidir"),
    ):
        seccion = _seccion(html, ident)
        assert "<h2" in seccion, f"el bloque {ident} no tiene título"
        assert titulo in seccion, f"el bloque {ident} no dice «{titulo}»"


def test_sin_preferencia_guardada_la_portada_es_la_de_hoy(cliente):
    """Sin orden guardado, los mismos bloques en el mismo orden y en dos columnas.

    Es la garantía de que la preferencia del orden (S6) no cambia nada por su
    cuenta: la portada de quien no la tocó es exactamente la de antes.
    """
    _sembrar_clima()

    html = _pagina(cliente)

    # El tiempo es un bloque más: entra en la rejilla en el orden guardado, que
    # por defecto lo pone justo después de «Ahora».
    assert _bloques(html) == [
        "portada-ahora", "portada-clima", "portada-dias",
        "portada-cartera", "portada-notas", "portada-pendientes",
    ]
    assert html.count('class="portada-columna"') == 2, "la rejilla perdió una columna"
    assert "portada-una" not in html


def test_la_portada_da_acceso_a_los_modulos(cliente):
    """S5: la portada es un todo; cada bloque abre su módulo y la barra los lista."""
    html = _pagina(cliente)

    assert 'href="/modulo/clima"' in _seccion(html, "portada-clima")
    assert 'href="/modulo/cartera"' in _seccion(html, "portada-cartera")
    assert 'href="/modulo/captura"' in _seccion(html, "portada-notas")
    assert 'href="/modulo/finance"' in _seccion(html, "portada-pendientes")
    for modulo in ("clima", "cartera", "captura", "finance"):
        assert f'href="/modulo/{modulo}"' in html


# --- Los estados vacíos ------------------------------------------------------

def test_cada_bloque_sin_datos_ensena_su_estado_vacio(cliente):
    """Sin datos no hay cáscara: cada bloque dice qué falta y qué hacer."""
    html = _pagina(cliente)

    assert "Sin previsión" in _seccion(html, "portada-clima")
    assert "Sin posiciones valoradas" in _seccion(html, "portada-cartera")
    assert "La bandeja está vacía" in _seccion(html, "portada-notas")
    assert "Nada espera una decisión" in _seccion(html, "portada-pendientes")


def test_una_posicion_sin_precio_espera_y_no_vale_cero(cliente):
    """Sin precio no hay valor ni peso: se dice cuántas esperan, no un 0 %."""
    _posicion(cliente, "Fondo Sin Precio", "10", "100")

    cartera = _seccion(_pagina(cliente), "portada-cartera")

    assert "Sin posiciones valoradas" in cartera
    assert "1 posición espera un precio" in cartera
    assert "0.00 EUR" not in cartera


def test_ningun_bloque_pinta_el_texto_none(cliente):
    """Un dato ausente se omite: la página nunca escribe «None»."""
    assert "None" not in _pagina(cliente)


def test_ningun_bloque_pinta_el_texto_none_con_datos(cliente, monkeypatch, tmp_path):
    """Con los cuatro bloques llenos tampoco: los datos que faltan se omiten."""
    _sembrar_clima()
    _vault_temporal(monkeypatch, tmp_path)
    _modulo("captura").commands()["capturar"]("/nota Alfa")
    _posicion(cliente, "Fondo Grande", "10", "100")
    _precio("Fondo Grande", "120")
    with shell.conexion() as conn:
        fin.crear_deuda(conn, "Ana", "cena", "12,50")

    html = _pagina(cliente)

    assert "None" not in html


# --- El tiempo ---------------------------------------------------------------

def test_el_bloque_del_tiempo_ensena_hoy_y_los_dias_siguientes(cliente):
    """S2: el clima de hoy con su probabilidad, y los días que vienen detrás."""
    _sembrar_clima()

    html = _pagina(cliente)
    hoy = _seccion(html, "portada-clima")
    dias = _seccion(html, "portada-dias")

    assert "Despejado" in hoy
    assert "24" in hoy, "la cifra grande es el máximo de hoy"
    assert "mín 12°" in hoy
    assert "5 % de probabilidad" in hoy
    assert "Sábado" in dias and "Martes" in dias
    assert "80 %" in dias
    assert "—" in dias, "el día sin probabilidad lleva una raya, no un 0 %"


def test_sin_prevision_el_bloque_del_tiempo_no_dibuja_los_dias(cliente):
    """Sin previsión no hay días que enseñar: se queda el estado vacío."""
    html = _pagina(cliente)

    assert "id=\"portada-dias\"" not in html


def _icono_del_tiempo(html: str) -> str:
    """El SVG del icono del tiempo dentro de la tarjeta."""
    escena = re.search(r'<svg class="clima-escena".*?</svg>',
                       _seccion(html, "portada-clima"), re.S)
    assert escena, "la tarjeta del tiempo no dibuja el icono"
    return escena.group(0)


def test_el_icono_del_tiempo_sigue_al_dia_y_no_pinta_sol_siempre(cliente):
    """A1: un día nublado no lleva sol en el icono.

    La macro de la Portada era una copia de la del Clima y se quedó con el sol
    fijo: dibujaba sol y nube para «Nublado», con la palabra al lado. El usuario
    lo reportó: «veo soleado por aquí, no nublado».
    """
    _sembrar_clima(hoy=3)  # 3 = Nublado

    html = _pagina(cliente)
    icono = _icono_del_tiempo(html)

    assert "Nublado" in _seccion(html, "portada-clima")
    assert "--cielo-sol" not in icono, "un día nublado no lleva sol"
    assert "--text-primary" in icono, "la nube sigue siendo trazo de tinta"


def test_el_icono_del_tiempo_pinta_el_sol_cuando_lo_hace(cliente):
    """El sol se dibuja cuando el día lo dice, y sólo entonces."""
    _sembrar_clima(hoy=0)  # 0 = Despejado

    assert "--cielo-sol" in _icono_del_tiempo(_pagina(cliente))


def test_el_icono_del_tiempo_pinta_la_lluvia_y_no_el_sol(cliente):
    _sembrar_clima(hoy=63)  # 63 = lluvia moderada

    icono = _icono_del_tiempo(_pagina(cliente))

    assert "--cielo-lluvia" in icono
    assert "--cielo-sol" not in icono, "un día de lluvia no lleva sol"


def test_el_tiempo_es_una_tarjeta_mas_de_la_rejilla(cliente):
    """S2: mismo recuadro, mismo título con icono y enlace que los demás bloques.

    El usuario lo pidió así: «en la portada el clima, su recuadro debe de estar
    como el resto». Se va la forma de móvil y el bloque entra en la rejilla, en
    el orden que se configura en Opciones, con las clases de sus hermanos.
    """
    _sembrar_clima()

    html = _pagina(cliente)
    bloque = _seccion(html, "portada-clima")

    assert re.search(
        r'<section class="card widget" id="portada-clima" data-tono="clima"', html
    ), "el tiempo no es una tarjeta como las demás"
    assert '<h2 id="w-clima"><a href="/modulo/clima">' in bloque, (
        "el título no es la puerta al módulo, como en Cartera y los días"
    )
    assert "El tiempo" in bloque
    assert 'class="cifra"' in bloque, "la cifra grande usa la clase de la cartera"
    assert 'class="detalle"' in bloque, "lo secundario usa `.detalle`"
    assert "24" in bloque, "la cifra grande sigue siendo el máximo de hoy"


def test_no_queda_rastro_de_la_minisla(cliente):
    """S1 y S2: ni la forma de móvil, ni el notch, ni sus reglas de CSS.

    La escena que iba dentro de la minisla desaparece con ella: la Portada se
    queda con la capa del fondo, que es de la página entera.
    """
    _sembrar_clima()

    html = _pagina(cliente)

    for marca in ("portada-isla", "isla-notch", "isla-home", "isla-temp",
                  "isla-estado", "isla-sub", "isla-lugar"):
        assert marca not in html, f"la portada todavía pinta {marca}"
    assert "cielo-escena" not in html, "la escena de la minisla se fue con ella"
    for regla in (".isla", ".portada-isla", "--notch"):
        assert regla not in CSS, f"tokens.css todavía tiene {regla}"


def test_la_portada_dibuja_la_escena_del_cielo(cliente):
    """S3: la escena vive en `_cielo.html` y la comparten la Portada y el Clima.

    La definición de la nube va en su propio SVG: el script hace `innerHTML`
    sobre `.cielo-fondo` y borraría el `<symbol>` antes de dibujar.
    """
    html = _pagina(cliente)

    assert 'class="cielo-capa"' in html, "falta la capa del degradado"
    assert '<svg class="cielo-fondo"' in html, "falta la capa de la escena"
    assert 'id="cielo-nube"' in html, "la nube va en su propio SVG"
    assert "'.cielo-fondo'" in html, "el script dibuja sólo en la capa del fondo"


# --- La cartera --------------------------------------------------------------

def test_el_bloque_de_la_cartera_ensena_el_total_y_los_pesos(cliente):
    """S3: el total, cuántas posiciones hay y las barras de las de más peso."""
    _posicion(cliente, "Fondo Grande", "10", "100")
    _posicion(cliente, "Fondo Chico", "10", "100")
    _precio("Fondo Grande", "120")  # 10 × 120 = 1200
    _precio("Fondo Chico", "40")    # 10 × 40  =  400

    cartera = _seccion(_pagina(cliente), "portada-cartera")

    assert "1600.00 EUR" in cartera, "el total es el texto ya redondeado del módulo"
    assert "2 posiciones" in cartera
    assert "0 con ticker" in cartera
    assert cartera.index("Fondo Grande") < cartera.index("Fondo Chico")
    assert "75.0 %" in cartera
    assert "width: 100.0%" in cartera, "la de más peso define la escala de la barra"


def test_la_composicion_de_la_portada_ensena_el_nombre_de_la_clase(cliente):
    """La clase se lee por nombre: el código se queda en la base, no en la página.

    El nombre lo pone el módulo, que es quien tiene el vocabulario; la portada
    pinta lo que recibe, igual que la pantalla de la cartera.
    """
    _posicion(cliente, "Fondo Grande", "10", "100")
    _precio("Fondo Grande", "120")

    cartera = _seccion(_pagina(cliente), "portada-cartera")

    assert "<small>Fondo</small>" in cartera
    assert "<small>fondo</small>" not in cartera, "la portada sigue pintando el código"


def test_el_maximo_y_el_minimo_se_leen_al_tamano_del_texto(cliente):
    """«máx 24° · mín 12°» estaba en --text-sm y se leía por debajo del dato que
    acompaña. Sube a --text-base, el tamaño con el que se lee la app entera."""
    _sembrar_clima()

    bloque = _seccion(_pagina(cliente), "portada-clima")

    assert "máx 24° · mín 12°" in bloque
    regla = re.search(r"\.clima-meta \{(.*?)\}", CSS, re.S)
    assert regla, "tokens.css no tiene la regla de .clima-meta"
    assert "font-size: var(--text-base)" in regla.group(1), (
        "el máximo y el mínimo volvieron a un tamaño de letra chico"
    )


def test_el_enlace_del_bloque_de_notas_tiene_aire(cliente):
    """El enlace de Notas se veía apretado: se le da el `gap` del menú y aire
    arriba y abajo, con los tokens de espacio y sin tocar los demás títulos."""
    notas = _seccion(_pagina(cliente), "portada-notas")

    assert '<a class="enlace-notas"' in notas
    regla = re.search(r"\.enlace-notas \{(.*?)\}", CSS, re.S)
    assert regla, "tokens.css no tiene la regla del enlace de Notas"
    cuerpo = regla.group(1)
    assert "gap: var(--space-3)" in cuerpo, "el icono sigue pegado a la palabra"
    assert "padding: var(--space-1) 0" in cuerpo, "el enlace sigue sin aire propio"

    # Los otros cuatro títulos no cambian: su `gap` sigue siendo el de una
    # palabra sola, y el aire es sólo de este enlace.
    compartida = re.search(r"\.widget > h2 a \{(.*?)\}", CSS, re.S)
    assert compartida, "tokens.css no tiene la regla compartida de los títulos"
    assert "gap: var(--space-2)" in compartida.group(1)
    assert "padding" not in compartida.group(1)


def test_la_variacion_sale_de_las_dos_ultimas_valoraciones(cliente):
    """La variación es una resta entre dos datos guardados, no una cifra inventada."""
    _posicion(cliente, "Fondo Grande", "10", "100")
    _precio("Fondo Grande", "120")
    _valoracion("2026-11-05", "1600", "1000")
    _valoracion("2026-11-06", "1612.8", "1000")

    cartera = _seccion(_pagina(cliente), "portada-cartera")

    assert "+0,8 %" in cartera
    assert "desde el 5 nov" in cartera, "la variación es desde la valoración anterior"
    assert "Valorado el 6 nov" in cartera


def test_la_variacion_solo_se_llama_hoy_si_es_de_ayer_a_hoy(cliente):
    """Decir «hoy» de una subida de siete días sería atribuirle el mérito al día."""
    _posicion(cliente, "Fondo Grande", "10", "100")
    _precio("Fondo Grande", "120")
    _valoracion((date.today() - timedelta(days=1)).isoformat(), "1600", "1000")
    _valoracion(date.today().isoformat(), "1612.8", "1000")

    cartera = _seccion(_pagina(cliente), "portada-cartera")

    assert "+0,8 %" in cartera
    assert "hoy" in cartera


def test_una_variacion_de_varios_dias_no_se_llama_hoy(cliente):
    """Dos valoraciones separadas por una semana no son la variación de un día."""
    _posicion(cliente, "Fondo Grande", "10", "100")
    _precio("Fondo Grande", "120")
    _valoracion("2026-11-01", "1600", "1000")
    _valoracion("2026-11-08", "1612.8", "1000")

    cartera = _seccion(_pagina(cliente), "portada-cartera")

    assert "desde el 1 nov" in cartera
    assert "hoy" not in cartera


def test_con_una_sola_valoracion_no_se_pinta_variacion(cliente):
    """Con una valoración no hay variación: se omite en vez de afirmar un 0 %."""
    _posicion(cliente, "Fondo Grande", "10", "100")
    _precio("Fondo Grande", "120")
    _valoracion("2026-11-06", "1200", "1000")

    cartera = _seccion(_pagina(cliente), "portada-cartera")

    assert 'class="cambio' not in cartera
    assert "Valorado el 6 nov" in cartera


# --- Las notas ---------------------------------------------------------------

def test_el_bloque_de_notas_ensena_la_cuenta_y_las_dos_ultimas(cliente, monkeypatch,
                                                               tmp_path):
    """La bandeja dice cuánto espera y enseña las dos últimas notas del módulo."""
    _vault_temporal(monkeypatch, tmp_path)
    captura = _modulo("captura")
    for titulo in ("Alfa", "Beta", "Gamma"):
        assert captura.commands()["capturar"](f"/nota {titulo}").ok

    notas = _seccion(_pagina(cliente), "portada-notas")

    assert '<span class="num">3</span>' in notas
    assert "esperan en la bandeja" in notas
    assert "Gamma" in notas and "Beta" in notas
    assert "Alfa" not in notas, "sólo caben las dos últimas"


def test_una_sola_nota_se_cuenta_en_singular(cliente, monkeypatch, tmp_path):
    """«1 esperan» sería un error de concordancia en la portada."""
    _vault_temporal(monkeypatch, tmp_path)
    assert _modulo("captura").commands()["capturar"]("/nota Alfa").ok

    notas = _seccion(_pagina(cliente), "portada-notas")

    assert '<span class="num">1</span>' in notas
    assert "espera en la bandeja" in notas


# --- Lo que espera una decisión ---------------------------------------------

def test_el_bloque_pendiente_cuenta_deudas_y_gastos_por_confirmar(cliente):
    """S1: lo que pide una decisión, contado por el servicio, no por la plantilla."""
    with shell.conexion() as conn:
        fin.crear_deuda(conn, "Ana", "cena", "12,50")
        fin.crear_deuda(conn, "Luis", "taxi", "3")
        grupo = fin.crear_grupo(conn, "Piso")
        pagador = fin.crear_miembro(conn, grupo, "Ana")
        fin.crear_gasto_compartido(conn, grupo, pagador, "2026-11-01", "30")

    pendientes = _seccion(_pagina(cliente), "portada-pendientes")

    assert '<span class="num">2</span>' in pendientes
    assert "deudas pendientes de cobro" in pendientes
    assert '<span class="num">1</span>' in pendientes
    assert "gasto compartido por confirmar" in pendientes


def test_una_deuda_saldada_no_espera_decision(cliente):
    """El servicio ya excluye las saldadas: la portada no las vuelve a contar."""
    with shell.conexion() as conn:
        deuda = fin.crear_deuda(conn, "Ana", "cena", "12,50")
        fin.saldar_deuda(conn, deuda)

    pendientes = _seccion(_pagina(cliente), "portada-pendientes")

    assert "Nada espera una decisión" in pendientes


# --- La portada no espera a la red ------------------------------------------

def test_la_portada_no_sale_a_la_red(cliente, monkeypatch):
    """La pantalla que se abre todos los días no espera a ningún servidor.

    Ni los tipos del BCE ni la previsión: si la red cuelga, la portada no se
    entera. Lo que no esté guardado se dice, no se espera.
    """
    salidas = []
    monkeypatch.setattr("modules.markets.precios.tipos_ecb",
                        lambda *a, **k: salidas.append("bce") or {})
    original = _modulo("clima").prevision

    def espia(*args, **kwargs):
        if kwargs.get("refrescar", True):
            salidas.append("clima")
        return original(*args, **kwargs)

    monkeypatch.setattr(_modulo("clima"), "prevision", espia)

    html = _pagina(cliente)

    assert salidas == [], f"la portada salió a la red: {salidas}"
    assert "Sin previsión ahora mismo" in html


def test_una_cache_vieja_se_ensena_con_su_fecha(cliente):
    """La portada sirve lo guardado aunque sea viejo, y dice de cuándo es."""
    _sembrar_clima()
    with shell.conexion() as conn:
        conn.execute("UPDATE weather_cache SET obtenido_en = ?",
                     ((datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),))

    bloque = _seccion(_pagina(cliente), "portada-clima")

    assert "Previsión del" in bloque
    assert 'class="pie"' in bloque, "la fecha de la previsión va en el pie de la tarjeta"
    assert "Hoy," not in bloque, "una previsión de hace una semana no es hoy"
    assert "24" in bloque, "el dato sigue ahí: es viejo, no ausente"


def test_la_cabecera_es_una_banda_y_no_un_titulo_suelto(cliente):
    """El título de la portada va dentro de `.cabecera` y la ceja va fuera.

    La banda le da al scroll una referencia: en escritorio se queda pegada
    arriba con desenfoque y un borde. Sin el contenedor no hay banda que pegar.

    La ceja va FUERA a propósito: con ella dentro la banda medía 111 px de alto
    —medido con Chrome headless— y se comía el 12 % de una ventana de 900 para
    siempre. Con el título solo son 80.
    """
    banda = re.search(r'<header class="cabecera">(.*?)</header>', _pagina(cliente), re.S)

    assert banda, "el título de la portada perdió su banda"
    assert "<h1>Portada</h1>" in banda.group(1)
    assert 'class="sub"' not in banda.group(1), (
        "la ceja dentro de la banda la hace demasiado alta"
    )
