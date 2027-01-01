"""Tests de seguimiento y alertas por saldo/cuota restante (Gemini Paid + Antigravity)."""

from __future__ import annotations

import asyncio
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="personalos-cuotas-test-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import acceso, consumo, db, proactivo, router as rt  # noqa: E402
from modules import registry  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def limpiar_temporal():
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


@pytest.fixture()
def entorno(tmp_path, monkeypatch):
    ruta_db = tmp_path / "victoria.db"
    monkeypatch.setattr(shell, "RUTA_DB", ruta_db)
    monkeypatch.setenv("VICTORIA_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("VICTORIA_ANTIGRAVITY_FILE", raising=False)
    monkeypatch.setenv("HERMES_STATE_DB", str(tmp_path / "no-existe.db"))
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()
    return tmp_path, ruta_db


def _crear_hermes_db(ruta: Path, coste_usd: float, *, provider: str = "custom:gemini-paid") -> None:
    hc = sqlite3.connect(ruta)
    hc.execute(
        "CREATE TABLE session_model_usage ("
        "session_id TEXT, model TEXT, billing_provider TEXT, "
        "api_call_count INTEGER, input_tokens INTEGER, output_tokens INTEGER, "
        "cache_read_tokens INTEGER, estimated_cost_usd REAL, last_seen REAL)"
    )
    now_ts = datetime.now(timezone.utc).timestamp()
    hc.execute(
        "INSERT INTO session_model_usage VALUES ('s1', 'gemini-3-flash-preview', ?, 10, 100000, 10000, 50000, ?, ?)",
        (provider, coste_usd, now_ts),
    )
    hc.commit()
    hc.close()


def test_gemini_paid_calcula_restante_calibracion_y_alertas(entorno, monkeypatch):
    tmp_path, _ = entorno
    hermes_db = tmp_path / "hermes_state.db"
    _crear_hermes_db(hermes_db, 7.80)
    monkeypatch.setenv("HERMES_STATE_DB", str(hermes_db))

    with shell.conexion() as conn:
        res = consumo.resumen_gemini_paid(conn)
        assert res["hermes"]["fuente"] == "session_model_usage"
        assert res["restante_usd"] == pytest.approx(2.20, abs=0.05)
        assert res["estado"] == "media"
        assert res["coste_real_eur"] == 0.0

        alertas = consumo.evaluar_alertas_cuotas(conn, data_dir=tmp_path)
        ids = {a["id"]: a for a in alertas}
        assert ids["consumo-gemini-paid"]["severidad"] == "media"

        consumo.guardar_config_cuotas(conn, presupuesto_usd=10.0, saldo_actual_usd=1.00)
        res_cal = consumo.resumen_gemini_paid(conn)
        assert res_cal["calibrado"] is True
        assert res_cal["restante_usd"] == pytest.approx(1.00, abs=0.01)
        assert res_cal["estado"] == "alta"

        ahora_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO router_tool_call_log "
            "(proveedor, modelo, clasificacion, hash_payload, prompt_tokens, completion_tokens, coste, resultado, creado_en) "
            "VALUES ('gemini-paid', 'gemini-3-flash-preview', 'internal', 'h1', 0, 1000000, 0.0, 'ok', ?)",
            (ahora_iso,),
        )
        conn.commit()
        res_ago = consumo.resumen_gemini_paid(conn)
        assert res_ago["agotado"] is True
        assert res_ago["coste_real_eur"] > 0
        alertas_ago = consumo.evaluar_alertas_cuotas(conn, data_dir=tmp_path)
        assert alertas_ago[0]["tier"] == "agotado"


def test_antigravity_snapshot_api_y_proactivo(entorno):
    tmp_path, _ = entorno
    ahora = datetime.now(timezone.utc)
    payload = {
        "generatedAtMs": int(ahora.timestamp() * 1000),
        "credits": {
            "planName": "Pro",
            "availablePrompt": 500,
            "monthlyPrompt": 50000,
            "availableFlow": 100,
            "monthlyFlow": 150000,
        },
        "pools": [
            {
                "title": "Gemini Neon",
                "remainingPct": 22.0,
                "resetTime": "2026-12-24T06:28:00Z",
                "countdown": {"text": "2h 10m", "localTime": "06:28"},
                "isActivePool": True,
            },
            {
                "title": "Claude",
                "remainingPct": 85.0,
                "resetTime": "2026-12-24T08:00:00Z",
                "countdown": {"text": "4h 00m", "localTime": "08:00"},
                "isActivePool": False,
            },
        ],
    }

    with TestClient(shell.app) as c:
        r_post = c.post("/api/consumo/antigravity", json=payload)
        assert r_post.status_code == 200
        assert r_post.json()["ok"] is True

        r_cuotas = c.get("/api/consumo/cuotas")
        assert r_cuotas.status_code == 200
        data = r_cuotas.json()
        por_id = {a["id"]: a for a in data["alertas"]}
        assert por_id["consumo-antigravity-pool-gemini-neon"]["severidad"] == "media"
        assert "consumo-antigravity-pool-claude" not in por_id
        assert "consumo-antigravity-creditos-prompt" not in por_id

        r_ui = c.get("/consumo")
        assert r_ui.status_code == 200
        assert "Cuotas y saldo restante" in r_ui.text
        assert "Gemini Neon" in r_ui.text

        r_cfg = c.post(
            "/consumo/config",
            data={
                "presupuesto_usd": "10.00",
                "saldo_actual_usd": "8.00",
                "gemini_aviso_media_pct": "40",
                "gemini_aviso_alta_pct": "20",
                "ag_aviso_media_pct": "25",
                "ag_aviso_alta_pct": "10",
            },
            follow_redirects=False,
        )
        assert r_cfg.status_code == 303
        assert r_cfg.headers["location"] == "/consumo"

    with shell.conexion() as conn:
        alertas = proactivo.evaluar_alertas(conn)
        assert any(a["id"] == "consumo-antigravity-pool-gemini-neon" for a in alertas)

    antiguo = ahora - timedelta(hours=30)
    with shell.conexion() as conn:
        consumo.guardar_antigravity_snapshot(
            {**payload, "generatedAtMs": int(antiguo.timestamp() * 1000)},
            data_dir=tmp_path,
        )
        al_stale = {a["id"]: a for a in consumo.evaluar_alertas_cuotas(conn, ahora=ahora, data_dir=tmp_path)}
        assert al_stale["consumo-antigravity-stale"]["severidad"] == "info"


def test_bearer_en_puerta_de_acceso():
    async def mudo(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    puerta = acceso.PuertaDeAcceso(mudo, token="mi-token-seguro")

    def llamar(auth: str):
        msgs = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(m):
            msgs.append(m)

        headers = [(b"authorization", auth.encode())] if auth else []
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/consumo/antigravity",
            "headers": headers,
            "query_string": b"",
            "client": ("10.0.0.5", 50000),
        }
        asyncio.run(puerta(scope, receive, send))
        return next(m["status"] for m in msgs if m["type"] == "http.response.start")

    assert llamar("Bearer mi-token-seguro") == 200
    assert llamar("Bearer incorrecto") == 403
    assert llamar("") == 403
