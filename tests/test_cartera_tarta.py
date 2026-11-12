"""La tarta de la composición de la Cartera (A10).

A10: «en composicion variedad de gráficos como pie chart etc y que sean
interactivos». La sección «Composición» sólo tenía barras horizontales; ahora
tiene además un anillo con el mismo reparto, y los dos se encienden juntos.

Lo que estos tests fijan:

  - **Mismo dato**: la tarta sale de las mismas filas de `composicion` que las
    barras, con los mismos pesos. No hay una segunda fuente de verdad.
  - **Servidor**: el anillo son círculos SVG con `stroke-dasharray`, dibujados en
    la plantilla. Se ve y se lee sin ejecutar una línea de JavaScript; el script
    añade el énfasis, no el contenido.
  - **El número es el dato**: cada porción lleva su nombre, su peso y su importe
    en el `aria-label`, y su fila de la lista los repite en texto. El color no
    identifica nada.
  - **Teclado**: cada porción es enfocable.

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca.
"""

import os
import re
import shutil
import tempfile
from pathlib import Path

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-cartera-tarta-")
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


# --- Atajos ------------------------------------------------------------------


def _posicion(cliente, instrumento: str, cantidad: str, precio: str,
              clase: str = "fondo") -> None:
    r = cliente.post("/api/cartera", json={
        "fecha": "2026-01-10", "instrumento": instrumento, "clase": clase,
        "tipo": "compra", "cantidad": cantidad, "precio": precio,
    })
    assert r.json()["ok"], r.json()


def _precio(instrumento: str, precio: str) -> None:
    """Deja un precio guardado: sin precio no hay valor, y sin valor no hay trozo."""
    with shell.conexion() as conn:
        mercados.guardar_precio(conn, instrumento, mercados.a_decimal(precio))


def _pagina(cliente, url: str = "/modulo/cartera") -> str:
    r = cliente.get(url)
    assert r.status_code == 200, r.text
    return r.text


def _dos_posiciones(cliente) -> None:
    """1200 y 400 euros: 75 % y 25 %, que es el reparto de casi todos los tests."""
    _posicion(cliente, "Fondo Grande", "10", "100")
    _posicion(cliente, "Fondo Chico", "10", "100")
    _precio("Fondo Grande", "120")  # 10 × 120 = 1200
    _precio("Fondo Chico", "40")    # 10 × 40  =  400


# --- Lectura del HTML --------------------------------------------------------


def _tarta(html: str) -> str:
    """La figura de la tarta, del `<figure>` a su cierre."""
    assert '<figure class="composicion-tarta">' in html, "la página no trae la tarta"
    desde = html.index('<figure class="composicion-tarta">')
    return html[desde:html.index("</figure>", desde)]


def _trozos(tarta: str) -> list[str]:
    """Los círculos de la tarta, en el orden en que se pintan."""
    return re.findall(r'<circle class="tarta-trozo[^"]*"[^>]*>', tarta)


def _atributo(trozo: str, nombre: str) -> str:
    encontrado = re.search(rf'{nombre}="([^"]*)"', trozo)
    assert encontrado, f"el trozo no lleva {nombre}"
    return encontrado.group(1)


def _filas(html: str) -> list[str]:
    """Las filas de la lista de la composición, sin la cabecera.

    Es la leyenda de la tarta: el mismo bucle de la plantilla pinta las filas y
    las porciones, así que van en el mismo orden.
    """
    trozos = html.split('<div class="composicion-fila">')[1:]
    return [trozo.split("</div>")[0] for trozo in trozos]


def _hoja() -> str:
    return (RAIZ / "ui" / "static" / "tokens.css").read_text(encoding="utf-8")


# --- El mismo dato que las barras --------------------------------------------


def test_la_tarta_se_dibuja_en_el_servidor_con_un_trozo_por_fila(cliente):
    """Sin ejecutar JavaScript: el anillo ya está en el HTML y mide lo que toca.

    `TestClient` no ejecuta scripts, así que lo que se lee acá es exactamente lo
    que ve un navegador con JS apagado. Cada trozo es un círculo con
    `stroke-dasharray` —el peso— y `stroke-dashoffset` —dónde empieza—, y el
    anillo empieza a las doce con la posición de más peso, como la lista.
    """
    _dos_posiciones(cliente)

    tarta = _tarta(_pagina(cliente))
    trozos = _trozos(tarta)

    assert len(trozos) == 2, "una porción por fila de la composición"
    assert [_atributo(t, "stroke-dasharray") for t in trozos] == [
        "75.0 100", "25.0 100",
    ], "cada porción mide su peso real sobre el total valorado"
    assert [_atributo(t, "stroke-dashoffset") for t in trozos] == [
        "-0.0", "-75.0",
    ], "cada porción empieza donde acaba la anterior"
    assert "<script" not in tarta, "la tarta se pinta en el servidor, no con JS"
    assert "<canvas" not in tarta, "no hay dibujo que dependa de JavaScript"


def test_la_tarta_y_la_lista_son_el_mismo_reparto(cliente):
    """Una sola fuente de verdad: los pares (peso, importe) coinciden uno a uno."""
    _dos_posiciones(cliente)

    html = _pagina(cliente)
    trozos = _trozos(_tarta(html))
    filas = _filas(html)

    assert len(trozos) == len(filas), (
        "la tarta y su leyenda tienen que tener el mismo número de piezas"
    )
    for trozo, fila in zip(trozos, filas):
        peso = _atributo(trozo, "stroke-dasharray").split(" ")[0]
        valor = _atributo(trozo, "data-valor")
        assert f"{peso} %" in fila, "la fila de la leyenda dice el mismo peso"
        assert f"{valor} EUR" in fila, "la fila de la leyenda dice el mismo importe"


def test_cada_trozo_lleva_escrito_su_nombre_su_peso_y_su_importe(cliente):
    """El color no dice qué es cada porción: lo dice su etiqueta.

    Quien no distingue los colores —o no ve el dibujo— recibe el nombre, el peso
    y el importe en el `aria-label` de la porción, y otra vez en texto en su fila.
    """
    _dos_posiciones(cliente)

    trozos = _trozos(_tarta(_pagina(cliente)))

    assert _atributo(trozos[0], "aria-label") == (
        "Fondo Grande: 75.0 % · 1200.00 EUR"
    )
    assert _atributo(trozos[1], "aria-label") == "Fondo Chico: 25.0 % · 400.00 EUR"


def test_cada_trozo_se_alcanza_con_el_teclado(cliente):
    """El foco llega a cada porción: no es un dibujo que sólo entiende el ratón."""
    _dos_posiciones(cliente)

    trozos = _trozos(_tarta(_pagina(cliente)))

    for trozo in trozos:
        assert _atributo(trozo, "tabindex") == "0"
        assert _atributo(trozo, "role") == "img"
        assert _atributo(trozo, "aria-label"), "sin etiqueta, el foco no dice nada"


def test_lo_que_quedo_fuera_del_reparto_no_es_un_trozo(cliente):
    """Sin precio no hay valor: no hay porción, ni un 0 % que sería mentira."""
    _posicion(cliente, "Fondo Grande", "10", "100")
    _posicion(cliente, "Sin precio", "10", "100")
    _precio("Fondo Grande", "120")

    tarta = _tarta(_pagina(cliente))

    assert len(_trozos(tarta)) == 1
    assert "Sin precio" not in tarta
    assert "1200.00 EUR" in tarta, "el centro dice el total del que son parte"


def test_sin_posiciones_no_se_dibuja_la_tarta(cliente):
    """Sin nada que repartir no queda una cáscara vacía: queda el estado vacío."""
    html = _pagina(cliente)

    assert '<figure class="composicion-tarta">' not in html
    assert "Sin posiciones" in html


# --- La rampa de series ------------------------------------------------------


def test_la_tarta_repite_la_rampa_de_seis_pasadas_seis_posiciones(cliente):
    """Siete posiciones y seis pasos: la rampa se repite en orden.

    Repetir el color no pierde dato —el nombre y el importe van escritos en cada
    porción—, así que no se inventa un séptimo color.
    """
    for i in range(7):
        _posicion(cliente, f"Fondo {i}", "1", "100")
        _precio(f"Fondo {i}", str(100 - i))

    trozos = _trozos(_tarta(_pagina(cliente)))

    assert len(trozos) == 7
    assert [re.search(r"serie-(\d)", t).group(1) for t in trozos] == [
        "1", "2", "3", "4", "5", "6", "1",
    ]


def test_la_tarta_usa_la_misma_rampa_de_series_que_el_reparto():
    """Ningún color nuevo: los seis pasos son los mismos del `.reparto`.

    La rampa vive en `.reparto .serie-N` como `background`; un anillo se traza
    con `stroke`, así que la tarta escribe los mismos seis `color-mix`. Este test
    impide que las dos copias se separen: si alguien cambia una, la otra tiene
    que cambiar.
    """
    css = _hoja()

    reparto = dict(re.findall(
        r"\.reparto \.serie-(\d) \{ background: ([^;]+); \}", css
    ))
    tarta = dict(re.findall(
        r"\.composicion-tarta \.serie-(\d) \{ stroke: ([^;]+); \}", css
    ))

    assert sorted(reparto) == ["1", "2", "3", "4", "5", "6"]
    assert tarta == reparto, (
        "la tarta usa colores que no son los de la rampa de series"
    )
    assert all("color-mix" in valor or valor == "var(--accent)"
               for valor in tarta.values()), (
        "la rampa dejó de ser una mezcla del acento con el color del texto"
    )


# --- Lo que no cambia --------------------------------------------------------


def test_la_tarta_no_cambia_las_barras_ni_los_pesos_de_la_lista(cliente):
    """Lo de antes sigue igual: las barras ordenadas por peso y sus porcentajes."""
    _dos_posiciones(cliente)

    html = _pagina(cliente)

    assert "Composición" in html
    assert "width: 100.0%" in html, "la barra mayor sigue definiendo la escala"
    assert "width: 33.3%" in html
    assert "75.0 %" in html and "25.0 %" in html
    assert html.index("Fondo Grande") < html.index("Fondo Chico"), (
        "la lista sigue ordenada por peso"
    )


def test_la_tarta_respeta_prefers_reduced_motion():
    """La casa anula toda transición con `prefers-reduced-motion`; la tarta también."""
    css = _hoja()

    desde = css.index("/* --- Cartera: la tarta de la composición")
    seccion = css[desde:]
    assert re.search(
        r"@media \(prefers-reduced-motion: reduce\) \{\s*\.tarta-trozo \{[^}]*transition: none;",
        seccion,
    ), "la tarta se mueve aunque el sistema pida no moverse"
