"""Tests del guardia de origen.

La app escucha en loopback y no tiene autenticación: un POST desde otra pestaña
del mismo navegador, o desde un dominio que resuelve a 127.0.0.1, escribe en el
vault y en la base. El guardia cierra las dos cosas mirando cabeceras que el
navegador pone y una página no puede falsificar.
"""

from __future__ import annotations

import os
import shutil
import tempfile

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-guardia-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, guardia  # noqa: E402
from core import router as rt  # noqa: E402
from modules import registry  # noqa: E402

HOSTS = guardia.HOSTS_POR_DEFECTO
LOCAL = {"host": "127.0.0.1:8000"}


@pytest.fixture(scope="module", autouse=True)
def directorio_temporal():
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()
    with TestClient(shell.app) as c:
        yield c


# --- La decisión, sin red -----------------------------------------------------

def test_una_lectura_no_se_mira():
    assert guardia.motivo_de_rechazo("GET", {"host": "evil.example"}, HOSTS) is None


def test_un_post_sin_cabeceras_de_navegador_pasa():
    """curl y los tests no mandan Origin ni Sec-Fetch-Site."""
    assert guardia.motivo_de_rechazo("POST", LOCAL, HOSTS) is None


def test_un_post_de_otro_sitio_se_rechaza():
    cabeceras = {**LOCAL, "origin": "https://evil.example"}
    assert guardia.motivo_de_rechazo("POST", cabeceras, HOSTS) is not None


def test_un_post_del_mismo_origen_pasa():
    cabeceras = {**LOCAL, "origin": "http://127.0.0.1:8000"}
    assert guardia.motivo_de_rechazo("POST", cabeceras, HOSTS) is None


def test_sec_fetch_site_cross_site_se_rechaza():
    cabeceras = {**LOCAL, "sec-fetch-site": "cross-site"}
    assert guardia.motivo_de_rechazo("POST", cabeceras, HOSTS) is not None


def test_sec_fetch_site_same_origin_pasa():
    cabeceras = {**LOCAL, "sec-fetch-site": "same-origin"}
    assert guardia.motivo_de_rechazo("POST", cabeceras, HOSTS) is None


def test_un_host_desconocido_se_rechaza_es_dns_rebinding():
    cabeceras = {"host": "evil.example", "origin": "http://evil.example"}
    assert guardia.motivo_de_rechazo("POST", cabeceras, HOSTS) is not None


def test_un_host_vacio_se_rechaza():
    assert guardia.motivo_de_rechazo("POST", {}, HOSTS) is not None


def test_localhost_e_ipv6_estan_permitidos():
    assert guardia.motivo_de_rechazo("POST", {"host": "localhost:8000"}, HOSTS) is None
    assert guardia.motivo_de_rechazo("POST", {"host": "[::1]:8000"}, HOSTS) is None


def test_el_puerto_no_cambia_el_host():
    assert guardia.host_de({"host": "127.0.0.1:9999"}) == "127.0.0.1"
    assert guardia.host_de({"host": "[::1]:8000"}) == "[::1]"


def test_un_origen_nulo_se_rechaza():
    cabeceras = {**LOCAL, "origin": "null"}
    assert guardia.motivo_de_rechazo("POST", cabeceras, HOSTS) is not None


def test_victoria_hosts_amplia_la_lista_sin_reemplazarla(monkeypatch):
    monkeypatch.setenv(guardia.VARIABLE_HOSTS, "192.168.1.10, otro.local")

    hosts = guardia.hosts_permitidos()

    assert "192.168.1.10" in hosts
    assert "otro.local" in hosts
    assert "127.0.0.1" in hosts, "ampliar no puede sacar el loopback"


def test_un_origen_con_puerto_distinto_sigue_siendo_el_mismo_sitio():
    cabeceras = {**LOCAL, "origin": "http://127.0.0.1:9999"}
    assert guardia.motivo_de_rechazo("POST", cabeceras, HOSTS) is None


# --- La app de verdad ---------------------------------------------------------

def test_la_app_rechaza_un_post_de_otro_sitio(cliente):
    respuesta = cliente.post(
        "/opciones/apariencia",
        data={"tema": "claro"},
        headers={"origin": "https://evil.example"},
    )

    assert respuesta.status_code == 403


def test_la_app_acepta_un_post_del_mismo_origen(cliente):
    respuesta = cliente.post(
        "/opciones/apariencia",
        data={"tema": "claro"},
        headers={"origin": "http://testserver"},
        follow_redirects=False,
    )

    assert respuesta.status_code in (200, 303)


def test_la_app_rechaza_un_host_desconocido(cliente):
    respuesta = cliente.post(
        "/opciones/apariencia",
        data={"tema": "claro"},
        headers={"host": "evil.example"},
    )

    assert respuesta.status_code == 403


def test_un_post_rechazado_no_escribe_en_el_vault(cliente, tmp_path, monkeypatch):
    """El rechazo tiene que ocurrir antes del efecto, no después."""
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setattr(shell, "_vault_activo", lambda: vault, raising=False)

    respuesta = cliente.post(
        "/modulo/captura/anadir",
        data={"texto": "no debería existir"},
        headers={"origin": "https://evil.example"},
    )

    assert respuesta.status_code == 403
    assert list(vault.iterdir()) == []
