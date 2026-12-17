"""Ajustes comunes a toda la suite.

`VICTORIA_REFRESCO_PRECIOS=0` apaga el refresco automático de precios de
Cartera. Existe porque abrir `/modulo/cartera` lo dispara y una prueba no puede
salir a la red: los módulos que siembran tickers —`test_cartera_ui.py`,
`test_trading_consejo_ui.py`— la harían salir de verdad, y el resultado
dependería de si Yahoo contesta.

Va acá y no repetido en cada módulo para que un test nuevo que abra Cartera
herede la regla sin saber que existe. `tests/test_cartera_refresco.py` lo
enciende en las pruebas que miden el mecanismo, con `monkeypatch.setenv`.

`VICTORIA_SIN_DOTENV=1` corta la carga del `.env` de la máquina en
`core/config.py`. Sin eso, importar `app` volcaba el `.env` en `os.environ` y
cualquier test que llegara a la red del bot salía con el token real —la causa de
raíz anotada en `odd/tasks/telegram-bandeja.md` L12—. La bandera vale en la app
sólo si alguien la enciende; acá se enciende siempre.
"""

import os
from contextlib import contextmanager

import pytest

from core import db

os.environ["VICTORIA_REFRESCO_PRECIOS"] = "0"
os.environ["VICTORIA_SIN_DOTENV"] = "1"

# `TestClient` manda `Host: testserver`, que no es loopback. El guardia de origen
# rechazaría todo POST de la suite; se declara acá, una vez, en vez de repetirlo
# en cada test que escribe.
os.environ.setdefault("VICTORIA_HOSTS", "testserver")


@contextmanager
def _gestor_de_conexion(ruta):
    """Abre, entrega y cierra: el mismo gestor que arma `app.conexion`."""
    conn = db.conectar(ruta)
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture()
def gestor_db(tmp_path):
    """El gestor de conexión de la app, sobre una base de verdad en `tmp_path`.

    Es lo que recibe un `Pendientes`: una conexión por operación, porque SQLite
    no cruza hilos. La base se crea con `db.inicializar` —el mismo esquema que
    usa la app, no una copia que se desincroniza— y vive en `tmp_path`, así un
    test puede abrir una instancia nueva de `Pendientes` sobre ella —eso es un
    reinicio— sin arrastrar filas al test siguiente.
    """
    ruta = tmp_path / "victoria.db"
    inicial = db.conectar(ruta)
    db.inicializar(inicial, [])
    inicial.close()
    # El gestor es lo que se entrega: cada operación abre y cierra la suya.
    return lambda: _gestor_de_conexion(ruta)
