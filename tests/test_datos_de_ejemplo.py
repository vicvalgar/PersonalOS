"""Los datos de ejemplo: que llenen las dos pantallas y que no toquen lo real.

Lo que se prueba es lo que puede romperse en silencio: que el ejemplo no cumpla
las invariantes de Gastos (y entonces la pantalla no muestre a quién se le debe),
que el Lector quede con documentos sin texto, que correr el script dos veces
duplique el ejemplo, y que apuntado al directorio de datos real escriba algo.

La base real no se toca: `VICTORIA_DATA_DIR` apunta a un directorio temporal
antes de importar `app`, como en el resto de los tests de interfaz. El script se
llama con `--dir` a un directorio del propio test y la pantalla se pinta con
`RUTA_DB` apuntando a esa misma base.
"""

import os
import re
import shutil
import tempfile

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-datos-ejemplo-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db  # noqa: E402
from scripts import datos_de_ejemplo  # noqa: E402

TABLAS_DEL_EJEMPLO = (
    "finance_grupo",
    "finance_miembro",
    "finance_gasto_compartido",
    "finance_reparto",
    "finance_liquidacion",
    "reader_documento",
    "reader_parrafo",
)


@pytest.fixture(scope="module", autouse=True)
def directorio_temporal():
    """El directorio temporal del módulo se borra al terminar."""
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


def _sembrar(destino) -> int:
    """Corre el script como lo corre el usuario, y devuelve su código de salida."""
    return datos_de_ejemplo.main(["--dir", str(destino)])


def _cuentas(destino) -> dict[str, int]:
    """Cuántas filas tiene cada tabla del ejemplo en esa base."""
    conn = db.conectar(destino / "victoria.db")
    try:
        return {
            tabla: conn.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0]
            for tabla in TABLAS_DEL_EJEMPLO
        }
    finally:
        conn.close()


def _pantalla(tmp_path, monkeypatch, ruta: str) -> str:
    """El HTML de una pantalla de la app, servida contra la base del ejemplo."""
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    with TestClient(shell.app) as cliente:
        respuesta = cliente.get(ruta)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.text


# --- Gastos -----------------------------------------------------------------

def test_la_pantalla_de_gastos_muestra_el_grupo_su_gente_y_su_liquidacion(
    tmp_path, monkeypatch
):
    assert _sembrar(tmp_path) == 0

    html = _pantalla(tmp_path, monkeypatch, "/modulo/finance")

    assert datos_de_ejemplo.GRUPO in html
    for persona in datos_de_ejemplo.PERSONAS:
        assert persona in html
    # Los cuatro gastos están cerrados y suman 294,00: un borrador no contaría.
    assert "294,00" in html

    # La liquidación se ve en el resultado, no en una fila aparte: sin ella el
    # grupo necesitaría cuatro transferencias y no tres. Que sean tres es la
    # prueba de que el pago ya hecho está descontado.
    traspasos = re.findall(r'<li class="traspaso"', html)
    assert len(traspasos) == 3
    assert "Carla</strong> → <strong>Ana<" in html


# --- Lector -----------------------------------------------------------------

def test_la_pantalla_del_lector_lista_los_tres_articulos_y_uno_se_lee(
    tmp_path, monkeypatch
):
    assert _sembrar(tmp_path) == 0

    lista = _pantalla(tmp_path, monkeypatch, "/modulo/lector")
    for titulo in datos_de_ejemplo.TITULOS:
        assert titulo in lista

    # Se sigue el primer enlace de la lista, que es como llega el usuario.
    enlace = re.search(r'/modulo/lector\?documento=(\d+)', lista)
    assert enlace, "la lista del Lector no enlaza ningún documento"
    html = _pantalla(tmp_path, monkeypatch, f"/modulo/lector?documento={enlace.group(1)}")

    articulo = next(
        articulo
        for articulo in datos_de_ejemplo.ARTICULOS
        if articulo["titulo"] in html
    )
    assert articulo["parrafos"][0] in html


# --- Dos veces en el mismo directorio ---------------------------------------

def test_sembrar_dos_veces_en_el_mismo_directorio_no_duplica(tmp_path, capsys):
    assert _sembrar(tmp_path) == 0
    antes = _cuentas(tmp_path)
    capsys.readouterr()

    assert _sembrar(tmp_path) == 0

    assert _cuentas(tmp_path) == antes
    assert "ya estaba" in capsys.readouterr().out


# --- El directorio real -----------------------------------------------------

def test_apuntado_al_directorio_real_se_niega_y_no_escribe(tmp_path, monkeypatch, capsys):
    real = tmp_path / "datos-reales"
    real.mkdir()
    monkeypatch.setenv("VICTORIA_DATA_DIR", str(real))

    assert datos_de_ejemplo.main(["--dir", str(real)]) != 0

    assert list(real.iterdir()) == []
    assert "directorio de datos real" in capsys.readouterr().err


def test_la_portada_y_cartera_muestran_clima_notas_y_acciones_demo(tmp_path, monkeypatch):
    from core import config as cfg

    assert _sembrar(tmp_path) == 0
    captura_mod = shell._modulo("captura")
    assert captura_mod is not None
    monkeypatch.setattr(
        captura_mod,
        "_vaults",
        (
            cfg.Vault(
                nombre="general",
                ruta=tmp_path / "vault-demo",
                clasificacion="internal",
                perfil="full",
                bandeja="Bandeja",
                incluir=(),
                excluir=(),
            ),
        ),
    )

    cartera_html = _pantalla(tmp_path, monkeypatch, "/modulo/cartera")
    for nombre in ("Lockheed Martin", "NVIDIA", "AMD"):
        assert nombre in cartera_html

    portada_html = _pantalla(tmp_path, monkeypatch, "/")
    assert "Linköping" in portada_html
    assert "Ultramarines" in portada_html
