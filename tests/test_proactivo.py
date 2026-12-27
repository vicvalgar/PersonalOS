"""Tests del motor de Inteligencia Proactiva (`core/proactivo.py`), tarjeta visual y rutas."""

from __future__ import annotations

import os
import shutil
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-proactivo-test-")
os.environ.setdefault("VICTORIA_DATA_DIR", _DIR_TEMPORAL)

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, proactivo, router as rt, visual_cards  # noqa: E402
from modules import registry  # noqa: E402
from modules.finance import service as fin  # noqa: E402
from modules.markets import service as mkt  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def limpiar_temporal():
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


def _db_completa(tmp_path: Path):
    ruta = tmp_path / "victoria.db"
    conn = db.conectar(ruta)
    modulos = registry.construir(lambda: None)
    db.inicializar(conn, registry.tablas_de(modulos) + rt.TABLAS, version=1)
    return conn, ruta


def test_evaluar_alertas_bd_vacia_sin_tablas(tmp_path):
    conn = db.conectar(tmp_path / "vacia.db")
    try:
        assert proactivo.evaluar_alertas(conn, hoy=date(2026, 11, 26)) == []
        briefing = proactivo.generar_briefing_semanal(conn, hoy=date(2026, 11, 26))
        assert briefing["resumen_alertas"]["total"] == 0
        assert briefing["finanzas"]["gasto_mes_eur"] == 0.0
        assert briefing["cartera"]["posiciones"] == 0
    finally:
        conn.close()


def test_evaluar_alertas_dispara_reglas_y_severidades(tmp_path):
    conn, _ = _db_completa(tmp_path)
    hoy = date(2026, 11, 26)
    try:
        with conn:
            cta = fin.crear_cuenta(conn, "Principal", "corriente", "EUR")
            cat_ocio = fin.crear_categoria(conn, "Ocio", "gasto")
            cat_comida = fin.crear_categoria(conn, "Comida", "gasto")
            fin.crear_presupuesto(conn, cat_ocio, "2026-11", "100,00", "EUR")
            fin.crear_presupuesto(conn, cat_comida, "2026-11", "100,00", "EUR")
            fin.registrar(conn, cta, "2026-11-20", "gasto", "85,00", categoria_id=cat_ocio, nota="Cine")
            fin.registrar(conn, cta, "2026-11-21", "gasto", "110,00", categoria_id=cat_comida, nota="Compra")

            # Deuda antigua (> 30 días)
            fin.crear_deuda(conn, "Juan", "Cena", "25,00", fecha=(hoy - timedelta(days=35)).isoformat())

            # Cuarentena >= 5
            for i in range(5):
                conn.execute(
                    "INSERT INTO cerebro_cuarentena (clave, tipo, vault, ruta, peticion, estado, creado_en) "
                    "VALUES (?, 'nota', 'general', ?, 'pet', 'pendiente', '2026-11-20')",
                    (f"k-{i}", f"Bandeja/n{i}.md"),
                )

            # Recordatorios: 1 vencido y 1 hoy
            conn.execute(
                "INSERT INTO recordatorio (titulo, categoria, vence_en, avisa_en, estado, creado_at) "
                "VALUES ('Pagar IBI', 'personal', '2026-11-20T09:00:00', '2026-11-20T08:00:00', 'pendiente', '2026-11-10')"
            )
            conn.execute(
                "INSERT INTO recordatorio (titulo, categoria, vence_en, avisa_en, estado, creado_at) "
                "VALUES ('Llamar dentista', 'salud', '2026-11-26T17:00:00', '2026-11-26T16:00:00', 'pendiente', '2026-11-20')"
            )

            # Cartera con concentración >= 30%
            mkt.registrar(conn, mkt.Operacion(
                fecha="2026-11-01", instrumento="AAPL", clase="accion",
                tipo="compra", cantidad=Decimal("10"), precio=Decimal("100"),
            ))
            mkt.registrar(conn, mkt.Operacion(
                fecha="2026-11-01", instrumento="MSFT", clase="accion",
                tipo="compra", cantidad=Decimal("10"), precio=Decimal("100"),
            ))
            mkt.guardar_precio(conn, "AAPL", Decimal("150"), "EUR")
            mkt.guardar_precio(conn, "MSFT", Decimal("50"), "EUR")

        alertas = proactivo.evaluar_alertas(conn, hoy=hoy)
        por_id = {a["id"]: a for a in alertas}

        assert por_id[f"finance-presupuesto-{cat_comida}"]["severidad"] == "alta"
        assert por_id[f"finance-presupuesto-{cat_ocio}"]["severidad"] == "media"
        assert por_id["finance-deudas-antiguas"]["severidad"] == "info"
        assert por_id["cerebro-cuarentena-cola"]["severidad"] == "info"
        assert por_id["agenda-recordatorios-vencidos"]["severidad"] == "alta"
        assert por_id["agenda-recordatorios-hoy"]["severidad"] == "info"
        assert por_id["markets-concentracion-AAPL"]["severidad"] == "media"
        assert por_id["markets-concentracion-AAPL"]["valor"] == 75.0

        # Orden: altas primero, luego medias, luego info
        ord_sev = [{"alta": 0, "media": 1, "info": 2}[a["severidad"]] for a in alertas]
        assert ord_sev == sorted(ord_sev)

        briefing = proactivo.generar_briefing_semanal(conn, hoy=hoy)
        assert briefing["finanzas"]["gasto_mes_eur"] == 195.0
        assert briefing["finanzas"]["gasto_7d_eur"] == 195.0
        assert briefing["finanzas"]["deudas_abiertas_count"] == 1
        assert briefing["cartera"]["total_eur"] == 2000.0
        assert briefing["conocimiento"]["cuarentena_pendiente"] == 5
        assert briefing["agenda"]["vencidos"]["count"] == 1
        assert briefing["agenda"]["proximos_7d"]["count"] == 1
        assert "Briefing semanal VictorIA" in briefing["texto_resumen"]
    finally:
        conn.close()


def test_generar_tarjeta_briefing_crea_png_valido(tmp_path):
    datos = {
        "periodo": {"desde": "2026-11-19", "hasta": "2026-11-26", "mes": "2026-11"},
        "alertas": [
            {"id": "a1", "modulo": "finance", "severidad": "alta", "titulo": "Presupuesto superado"},
            {"id": "a2", "modulo": "markets", "severidad": "media", "titulo": "Alta concentración AAPL"},
        ],
        "resumen_alertas": {"alta": 1, "media": 1, "info": 0, "total": 2},
        "finanzas": {
            "gasto_mes_eur": 420.5,
            "gasto_7d_eur": 120.0,
            "balance_mes_eur": 580.0,
            "top_categorias": [{"categoria": "Comida", "gasto_eur": 210.0}],
            "deudas_abiertas_count": 1,
            "deudas_abiertas_eur": 25.0,
        },
        "cartera": {
            "total_eur": 12500.0,
            "pnl_eur": 850.0,
            "pnl_pct": 7.3,
            "posiciones": 5,
            "variacion_7d_pct": 1.8,
            "ultimo_consejo": {"fecha": "2026-11-26", "COMPRAR": 2, "MANTENER": 3, "VENDER": 0},
        },
        "conocimiento": {"notas_indexadas": 42, "cuarentena_pendiente": 3, "cuarentena_propuesta_lista": 1},
        "agenda": {
            "vencidos": {"count": 1, "titulos": ["Pagar IBI"]},
            "proximos_7d": {"count": 2, "items": [{"titulo": "Tutoría TFM", "vence_en": "2026-11-27T10:00:00"}]},
        },
    }
    salida = tmp_path / "briefing.png"
    res = visual_cards.generar_tarjeta_briefing(datos, salida)
    assert res.exists() and res.stat().st_size > 1000
    with Image.open(res) as im:
        assert im.format == "PNG"
        assert im.size == (visual_cards.ANCHO, visual_cards.ALTO_RESUMEN)


def test_briefing_y_alertas_incluyen_todo_envejecidas(tmp_path):
    conn = db.conectar(tmp_path / "todo.db")
    hoy = date(2026, 12, 23)
    vault = tmp_path / "vault-demo"
    vault.mkdir()
    (vault / "TODO.md").write_text(
        "# TODO\n\n## Activas\n\n"
        "- [ ] [2026-07-01] Revisar deuda vieja (#higiene)\n"
        "- [ ] [2026-12-20] Tarea fresca (#estudio)\n",
        encoding="utf-8",
    )
    try:
        alertas = proactivo.evaluar_alertas(conn, hoy=hoy, vault_dirs={"general": vault})
        por_id = {a["id"]: a for a in alertas}
        assert "cerebro-todo-envejecidas" in por_id
        assert por_id["cerebro-todo-envejecidas"]["severidad"] == "info"
        assert por_id["cerebro-todo-envejecidas"]["valor"] == 1

        briefing = proactivo.generar_briefing_semanal(conn, hoy=hoy, vault_dirs={"general": vault})
        assert briefing["conocimiento"]["todo_abiertas"] == 2
        assert briefing["conocimiento"]["todo_envejecidas_count"] == 1
        assert "TODO vault: 2 abierta(s) · 1 >120 días" in briefing["texto_resumen"]
    finally:
        conn.close()


def test_api_proactivo_y_portada_alertas(tmp_path, monkeypatch):
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    monkeypatch.setattr("modules.markets.precios.tipos_ecb", lambda *a, **k: {"EUR": Decimal("1")})
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()

    with TestClient(shell.app) as c:
        r_vacia = c.get("/").text
        assert 'id="portada-alertas"' not in r_vacia

        r_al0 = c.get("/api/proactivo/alertas")
        assert r_al0.status_code == 200
        assert r_al0.json()["ok"] is True
        assert r_al0.json()["alertas"] == []

        with shell.conexion() as conn:
            conn.execute(
                "INSERT INTO recordatorio (titulo, categoria, vence_en, avisa_en, estado, creado_at) "
                "VALUES ('Entrega TFM', 'master', '2020-01-01T10:00:00', '2020-01-01T09:00:00', 'pendiente', '2020-01-01')"
            )

        r_al1 = c.get("/api/proactivo/alertas")
        assert r_al1.status_code == 200
        data_al = r_al1.json()
        assert data_al["conteo"]["alta"] >= 1
        assert any(a["id"] == "agenda-recordatorios-vencidos" for a in data_al["alertas"])

        r_br = c.get("/api/proactivo/briefing")
        assert r_br.status_code == 200
        assert r_br.json()["ok"] is True
        assert r_br.json()["briefing"]["agenda"]["vencidos"]["count"] >= 1

        r_portada = c.get("/").text
        assert 'id="portada-alertas"' in r_portada
        assert "recordatorio(s) vencido(s)" in r_portada
