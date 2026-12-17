"""Tests de configuración.

Fijan el bug que puso la base en la raíz del repositorio: una variable definida
pero vacía en el `.env` devuelve cadena vacía, no el valor por defecto, y
`Path("")` es `.`.
"""

from __future__ import annotations

import os

import pytest

from core import config as cfg


@pytest.fixture()
def raiz(tmp_path, monkeypatch):
    for var in ("VICTORIA_DATA_DIR", "VICTORIA_MODELS_DIR", "VICTORIA_HOME"):
        monkeypatch.delenv(var, raising=False)
    (tmp_path / "vaults.yaml").write_text("vaults: []\n", encoding="utf-8")
    (tmp_path / "providers.yaml").write_text("proveedores: []\n", encoding="utf-8")
    return tmp_path


@pytest.fixture(autouse=True)
def _el_dotenv_se_carga(monkeypatch):
    """Estos tests prueban el cargador, así que piden la carga encendida.

    La suite la apaga por defecto (`VICTORIA_SIN_DOTENV=1` en
    `tests/conftest.py`, para no heredar los secretos de la máquina); probar
    `cargar_env` con la carga cortada no probaría el cargador. Las dos
    direcciones del interruptor las fija `tests/test_config_dotenv.py`.
    """
    monkeypatch.delenv("VICTORIA_SIN_DOTENV", raising=False)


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


# --- cargar_env: comentarios al final de línea y `export` --------------------
#
# El `.env` documentado en el LEEME se escribe con el comentario al lado
# (`ALLOWED_USER_ID=123  # mi id`). Si el comentario se pega al valor, la lista
# blanca de Telegram no parsea y el bot queda abierto a cualquiera.


def test_cargar_env_quita_el_comentario_al_final_de_la_linea(tmp_path, monkeypatch):
    monkeypatch.delenv("ALLOWED_USER_ID", raising=False)
    env = tmp_path / ".env"
    env.write_text("ALLOWED_USER_ID=123456789  # mi id\n", encoding="utf-8")

    cfg.cargar_env(env)

    assert os.environ["ALLOWED_USER_ID"] == "123456789"


def test_cargar_env_acepta_export(tmp_path, monkeypatch):
    monkeypatch.delenv("VICTORIA_PRUEBA", raising=False)
    env = tmp_path / ".env"
    env.write_text("export VICTORIA_PRUEBA=valor\n", encoding="utf-8")

    cfg.cargar_env(env)

    assert os.environ["VICTORIA_PRUEBA"] == "valor"


def test_cargar_env_respeta_la_almohadilla_dentro_de_comillas(tmp_path, monkeypatch):
    monkeypatch.delenv("VICTORIA_PRUEBA", raising=False)
    env = tmp_path / ".env"
    env.write_text('VICTORIA_PRUEBA="a # b"\n', encoding="utf-8")

    cfg.cargar_env(env)

    assert os.environ["VICTORIA_PRUEBA"] == "a # b"


def test_cargar_env_quita_las_comillas_y_el_comentario_a_la_vez(tmp_path, monkeypatch):
    monkeypatch.delenv("VICTORIA_PRUEBA", raising=False)
    env = tmp_path / ".env"
    env.write_text('VICTORIA_PRUEBA= "x" # y\n', encoding="utf-8")

    cfg.cargar_env(env)

    assert os.environ["VICTORIA_PRUEBA"] == "x"


def test_cargar_env_no_corta_un_valor_sin_espacio_antes_de_la_almohadilla(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("VICTORIA_PRUEBA", raising=False)
    env = tmp_path / ".env"
    env.write_text("VICTORIA_PRUEBA=abc#def\n", encoding="utf-8")

    cfg.cargar_env(env)

    assert os.environ["VICTORIA_PRUEBA"] == "abc#def"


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


def test_victoria_vault_root_resuelve_el_vault_general(raiz, monkeypatch, tmp_path):
    destino = tmp_path / "OBSIDIAN_CEREBRO"
    destino.mkdir()
    monkeypatch.setenv("VICTORIA_VAULT_ROOT", str(destino))
    (raiz / "vaults.yaml").write_text(
        "vaults:\n"
        "  - nombre: general\n"
        "    ruta: ${VAR_INEXISTENTE}/OBSIDIAN CEREBRO\n"
        "    clasificacion: internal\n",
        encoding="utf-8",
    )
    v = cfg.cargar(raiz).vaults[0]
    assert v.ruta == destino
    assert v.presente is True


def test_resolver_ruta_vault_tolera_permission_error(monkeypatch):
    monkeypatch.delenv("VICTORIA_VAULT_ROOT", raising=False)
    from pathlib import Path

    def _is_dir_restringido(self):
        if str(self).replace("\\", "/").startswith("/root"):
            raise PermissionError(13, "Permission denied", str(self))
        return False

    monkeypatch.setattr(Path, "is_dir", _is_dir_restringido)
    ruta = cfg._resolver_ruta_vault("general", "/no/existe")
    assert ruta == Path("/no/existe")
    assert cfg._es_directorio(Path("/root/vaults/OBSIDIAN_CEREBRO")) is False
