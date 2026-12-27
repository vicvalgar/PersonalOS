"""Fast JSON endpoints on the warm FastAPI server for `victoria-cli`."""

from __future__ import annotations

import datetime as dt
from typing import Callable

from fastapi import APIRouter

from core import proactivo


def crear_router(
    conexion: Callable,
    *,
    obtener_vault_dirs: Callable | None = None,
) -> APIRouter:
    """Build the `/api/cli` router using the app's SQLite connection provider."""
    router = APIRouter(prefix="/api/cli", tags=["cli"])

    def _vault_dirs():
        if obtener_vault_dirs is None:
            return None
        try:
            return obtener_vault_dirs()
        except Exception:
            return None

    @router.get("/alertas")
    def cli_alertas():
        with conexion() as conn:
            alertas = proactivo.evaluar_alertas(conn, vault_dirs=_vault_dirs())
        return {
            "ok": True,
            "fecha": dt.date.today().isoformat(),
            "conteo": {
                "alta": sum(1 for a in alertas if a["severidad"] == "alta"),
                "media": sum(1 for a in alertas if a["severidad"] == "media"),
                "info": sum(1 for a in alertas if a["severidad"] == "info"),
                "total": len(alertas),
            },
            "alertas": alertas,
        }

    @router.get("/briefing")
    def cli_briefing():
        with conexion() as conn:
            briefing = proactivo.generar_briefing_semanal(conn, vault_dirs=_vault_dirs())
        return {"ok": True, **briefing}

    @router.get("/scorecard")
    def cli_scorecard():
        from modules.trading import service as trd_svc

        with conexion() as conn:
            sc = trd_svc.scorecard_consejo(conn)
        return {"ok": True, "scorecard": sc}

    return router
