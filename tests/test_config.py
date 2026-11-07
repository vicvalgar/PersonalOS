"""Tests de configuración.

Fijan el bug que puso la base en la raíz del repositorio: una variable definida
pero vacía en el `.env` devuelve cadena vacía, no el valor por defecto, y
`Path("")` es `.`.
"""

from __future__ import annotations

import pytest

from core import config as cfg


@pytest.fixture()
def raiz(tmp_path, monkeypatch):
    for var in ("VICTORIA_DATA_DIR", "VICTORIA_MODELS_DIR", "VICTORIA_HOME"):
        monkeypatch.delenv(var, raising=False)
    (tmp_path / "vaults.yaml").write_text("vaults: []\n", encoding="utf-8")
    (tmp_path / "providers.yaml").write_text("proveedores: []\n", encoding="utf-8")
    return tmp_path


def test_data_dir_vacia_usa_el_default(raiz, monkeypatch):
    monkeypatch.setenv("VICTORIA_DATA_DIR", "")
    c = cfg.cargar(raiz)
    assert c.datos == raiz / "data", "una variable vacía no debe resolver a la raíz"


def test_data_dir_ausente_usa_el_default(raiz):
    c = cfg.cargar(raiz)
    assert c.datos == raiz / "data"


def test_data_dir_relativa_se_resuelve_contra_la_raiz(raiz, monkeypatch):
    monkeypatch.setenv("VICTORIA_DATA_DIR", "./otro")
    c = cfg.cargar(raiz)
    assert c.datos == raiz / "otro"


def test_data_dir_absoluta_se_respeta(raiz, monkeypatch, tmp_path):
    destino = tmp_path / "absoluto"
    monkeypatch.setenv("VICTORIA_DATA_DIR", str(destino))
    c = cfg.cargar(raiz)
    assert c.datos == destino


def test_models_dir_vacia_usa_el_default(raiz, monkeypatch):
    monkeypatch.setenv("VICTORIA_MODELS_DIR", "")
    c = cfg.cargar(raiz)
    assert c.modelos == raiz / "models"


# --- Vaults y clasificación por carpeta (ADR 005) ---------------------------

def test_carpeta_no_declarada_no_se_indexa(raiz):
    (raiz / "vaults.yaml").write_text(
        "vaults:\n"
        "  - nombre: m\n"
        "    ruta: /tmp/x\n"
        "    clasificacion: internal\n"
        "    clasificacion_por_carpeta:\n"
        "      TFM: private\n",
        encoding="utf-8",
    )
    v = cfg.cargar(raiz).vaults[0]
    assert v.clasificacion_de("TFM") == "private"
    assert v.clasificacion_de("Asignaturas") is None


def test_una_carpeta_no_puede_subir_el_techo(raiz):
    (raiz / "vaults.yaml").write_text(
        "vaults:\n"
        "  - nombre: m\n"
        "    ruta: /tmp/x\n"
        "    clasificacion: private\n"
        "    clasificacion_por_carpeta:\n"
        "      Asignaturas: public\n",
        encoding="utf-8",
    )
    v = cfg.cargar(raiz).vaults[0]
    assert v.clasificacion_de("Asignaturas") == "private", "el techo del vault manda"


def test_un_vault_ausente_no_es_un_error(raiz):
    (raiz / "vaults.yaml").write_text(
        "vaults:\n"
        "  - nombre: m\n"
        "    ruta: /ruta/que/no/existe\n"
        "    clasificacion: internal\n",
        encoding="utf-8",
    )
    v = cfg.cargar(raiz).vaults[0]
    assert v.presente is False


def test_expande_variables_de_entorno(raiz, monkeypatch):
    monkeypatch.setenv("MI_BASE", "/tmp/base")
    (raiz / "vaults.yaml").write_text(
        "vaults:\n"
        "  - nombre: m\n"
        "    ruta: ${MI_BASE}/vault\n"
        "    clasificacion: internal\n",
        encoding="utf-8",
    )
    v = cfg.cargar(raiz).vaults[0]
    assert str(v.ruta).replace("\\", "/").endswith("/tmp/base/vault")
