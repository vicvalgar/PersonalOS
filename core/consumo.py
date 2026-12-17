"""Consumo de API (VictorIA + Hermes Agent).

Lee en modo sólo lectura:
1. `router_tool_call_log` de `victoria.db` (llamadas de los módulos de VictorIA).
2. `state.db` de Hermes Agent (si existe en `HERMES_STATE_DB` o `/root/.hermes/state.db`).

Nunca falla si Hermes no está en esta máquina (p. ej. PC Windows sin Hermes):
declara `hermes_disponible = False` y muestra el consumo de VictorIA sin error.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def _ruta_hermes_db() -> Path | None:
    candidatas = []
    env_p = (os.environ.get("HERMES_STATE_DB") or "").strip()
    if env_p:
        candidatas.append(Path(env_p))
    candidatas.extend(
        [
            Path("/root/.hermes/state.db"),
            Path.home() / ".hermes" / "state.db",
        ]
    )
    for p in candidatas:
        try:
            if p.is_file():
                return p
        except OSError:
            continue
    return None


def _cortes_iso() -> dict[str, str]:
    ahora = datetime.now(timezone.utc)
    return {
        "hoy": ahora.strftime("%Y-%m-%d"),
        "d7": (ahora - timedelta(days=7)).strftime("%Y-%m-%d"),
        "d30": (ahora - timedelta(days=30)).strftime("%Y-%m-%d"),
    }


def _cortes_ts() -> dict[str, float]:
    ahora = datetime.now(timezone.utc)
    inicio_hoy = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    return {
        "hoy": inicio_hoy.timestamp(),
        "d7": (ahora - timedelta(days=7)).timestamp(),
        "d30": (ahora - timedelta(days=30)).timestamp(),
    }


def _resumen_victoria(conn: sqlite3.Connection) -> dict[str, Any]:
    cortes = _cortes_iso()
    vacio = {
        "periodos": {
            k: {"llamadas": 0, "prompt": 0, "completion": 0, "total": 0, "coste": 0.0}
            for k in ("hoy", "d7", "d30", "total")
        },
        "por_modelo": [],
        "recientes": [],
    }
    try:
        existe = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='router_tool_call_log'"
        ).fetchone()
        if not existe:
            return vacio
    except sqlite3.Error:
        return vacio

    def _agg(where: str = "", params: tuple = ()) -> dict[str, Any]:
        row = conn.execute(
            f"SELECT COUNT(*) AS n, COALESCE(SUM(prompt_tokens), 0) AS pt, "
            f"COALESCE(SUM(completion_tokens), 0) AS ct, COALESCE(SUM(coste), 0.0) AS c "
            f"FROM router_tool_call_log {where}",
            params,
        ).fetchone()
        pt = int(row[1] or 0)
        ct = int(row[2] or 0)
        return {
            "llamadas": int(row[0] or 0),
            "prompt": pt,
            "completion": ct,
            "total": pt + ct,
            "coste": round(float(row[3] or 0.0), 4),
        }

    periodos = {
        "hoy": _agg("WHERE substr(creado_en, 1, 10) >= ?", (cortes["hoy"],)),
        "d7": _agg("WHERE substr(creado_en, 1, 10) >= ?", (cortes["d7"],)),
        "d30": _agg("WHERE substr(creado_en, 1, 10) >= ?", (cortes["d30"],)),
        "total": _agg(),
    }

    modelos = []
    for r in conn.execute(
        "SELECT proveedor, modelo, COUNT(*) AS n, "
        "COALESCE(SUM(prompt_tokens), 0) AS pt, COALESCE(SUM(completion_tokens), 0) AS ct, "
        "COALESCE(SUM(coste), 0.0) AS c "
        "FROM router_tool_call_log "
        "GROUP BY proveedor, modelo ORDER BY (pt + ct) DESC, n DESC LIMIT 20"
    ).fetchall():
        pt, ct = int(r[3] or 0), int(r[4] or 0)
        modelos.append(
            {
                "origen": "VictorIA",
                "proveedor": r[0] or "—",
                "modelo": r[1] or "—",
                "llamadas": int(r[2] or 0),
                "prompt": pt,
                "completion": ct,
                "total": pt + ct,
                "coste": round(float(r[5] or 0.0), 4),
            }
        )

    recientes = []
    for r in conn.execute(
        "SELECT creado_en, proveedor, modelo, clasificacion, prompt_tokens, completion_tokens, resultado "
        "FROM router_tool_call_log ORDER BY id DESC LIMIT 20"
    ).fetchall():
        pt, ct = int(r[4] or 0), int(r[5] or 0)
        recientes.append(
            {
                "fecha": str(r[0] or "")[:16].replace("T", " "),
                "proveedor": r[1] or "—",
                "modelo": r[2] or "—",
                "clasificacion": r[3] or "—",
                "total": pt + ct,
                "resultado": r[6] or "ok",
            }
        )

    return {"periodos": periodos, "por_modelo": modelos, "recientes": recientes}


def _resumen_hermes() -> dict[str, Any]:
    ruta = _ruta_hermes_db()
    base = {
        "disponible": False,
        "ruta": str(ruta) if ruta else None,
        "periodos": {
            k: {"sesiones": 0, "mensajes": 0, "tools": 0, "prompt": 0, "completion": 0, "total": 0, "coste": 0.0}
            for k in ("hoy", "d7", "d30", "total")
        },
        "por_modelo": [],
        "recientes": [],
    }
    if ruta is None:
        return base

    try:
        hconn = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True, timeout=3)
    except sqlite3.Error:
        return base

    try:
        cols = {
            r[1]
            for r in hconn.execute("PRAGMA table_info(sessions)").fetchall()
        }
        if not cols:
            return base

        base["disponible"] = True
        col_in = "input_tokens" if "input_tokens" in cols else ("prompt_tokens" if "prompt_tokens" in cols else None)
        col_out = "output_tokens" if "output_tokens" in cols else ("completion_tokens" if "completion_tokens" in cols else None)
        col_cost = "estimated_cost_usd" if "estimated_cost_usd" in cols else ("cost_usd" if "cost_usd" in cols else None)
        col_msg = "message_count" if "message_count" in cols else None
        col_tool = "tool_call_count" if "tool_call_count" in cols else None
        col_ts = "started_at" if "started_at" in cols else ("created_at" if "created_at" in cols else None)
        col_model = "model" if "model" in cols else None
        col_src = "source" if "source" in cols else None
        col_title = "title" if "title" in cols else None

        sel_in = f"COALESCE(SUM({col_in}), 0)" if col_in else "0"
        sel_out = f"COALESCE(SUM({col_out}), 0)" if col_out else "0"
        sel_cost = f"COALESCE(SUM({col_cost}), 0.0)" if col_cost else "0.0"
        sel_msg = f"COALESCE(SUM({col_msg}), 0)" if col_msg else "0"
        sel_tool = f"COALESCE(SUM({col_tool}), 0)" if col_tool else "0"

        ts_cortes = _cortes_ts()
        iso_cortes = _cortes_iso()

        # Detectar si started_at es numérico (epoch) o texto ISO
        es_num = True
        if col_ts:
            sample = hconn.execute(f"SELECT {col_ts} FROM sessions WHERE {col_ts} IS NOT NULL LIMIT 1").fetchone()
            if sample and isinstance(sample[0], str):
                es_num = False

        def _agg(periodo: str) -> dict[str, Any]:
            where, params = "", ()
            if periodo != "total" and col_ts:
                if es_num:
                    where = f"WHERE {col_ts} >= ?"
                    params = (ts_cortes[periodo],)
                else:
                    where = f"WHERE substr({col_ts}, 1, 10) >= ?"
                    params = (iso_cortes[periodo],)
            row = hconn.execute(
                f"SELECT COUNT(*), {sel_msg}, {sel_tool}, {sel_in}, {sel_out}, {sel_cost} "
                f"FROM sessions {where}",
                params,
            ).fetchone()
            pt, ct = int(row[3] or 0), int(row[4] or 0)
            return {
                "sesiones": int(row[0] or 0),
                "mensajes": int(row[1] or 0),
                "tools": int(row[2] or 0),
                "prompt": pt,
                "completion": ct,
                "total": pt + ct,
                "coste": round(float(row[5] or 0.0), 4),
            }

        base["periodos"] = {k: _agg(k) for k in ("hoy", "d7", "d30", "total")}

        if col_model:
            grp_src = f"COALESCE({col_src}, 'hermes')" if col_src else "'hermes'"
            for r in hconn.execute(
                f"SELECT {grp_src}, COALESCE({col_model}, 'sin modelo'), COUNT(*), {sel_in}, {sel_out}, {sel_cost} "
                f"FROM sessions GROUP BY 1, 2 ORDER BY ({sel_in} + {sel_out}) DESC, COUNT(*) DESC LIMIT 20"
            ).fetchall():
                pt, ct = int(r[3] or 0), int(r[4] or 0)
                modelo_limpio = str(r[1])
                if "/" in modelo_limpio and modelo_limpio.endswith(".gguf"):
                    modelo_limpio = Path(modelo_limpio).name
                base["por_modelo"].append(
                    {
                        "origen": "Hermes",
                        "proveedor": str(r[0]),
                        "modelo": modelo_limpio,
                        "llamadas": int(r[2] or 0),
                        "prompt": pt,
                        "completion": ct,
                        "total": pt + ct,
                        "coste": round(float(r[5] or 0.0), 4),
                    }
                )

        # Sesiones recientes
        order_col = col_ts or "rowid"
        s_model = col_model or "''"
        s_src = col_src or "'hermes'"
        s_title = col_title or "''"
        s_in = col_in or "0"
        s_out = col_out or "0"
        s_msg = col_msg or "0"
        s_tool = col_tool or "0"
        s_ts = col_ts or "''"
        for r in hconn.execute(
            f"SELECT {s_ts}, {s_src}, {s_model}, {s_title}, {s_msg}, {s_tool}, {s_in}, {s_out} "
            f"FROM sessions ORDER BY {order_col} DESC LIMIT 15"
        ).fetchall():
            raw_ts = r[0]
            if isinstance(raw_ts, (int, float)) and raw_ts > 0:
                fecha = datetime.fromtimestamp(raw_ts).strftime("%Y-%m-%d %H:%M")
            else:
                fecha = str(raw_ts or "")[:16].replace("T", " ")
            mod = str(r[2] or "—")
            if mod.endswith(".gguf"):
                mod = Path(mod).name
            base["recientes"].append(
                {
                    "fecha": fecha,
                    "canal": str(r[1] or "—"),
                    "modelo": mod,
                    "titulo": str(r[3] or "Sin título")[:64],
                    "mensajes": int(r[4] or 0),
                    "tools": int(r[5] or 0),
                    "total": int(r[6] or 0) + int(r[7] or 0),
                }
            )
    except sqlite3.Error:
        pass
    finally:
        hconn.close()

    return base


def datos_consumo(conn: sqlite3.Connection) -> dict[str, Any]:
    """Devuelve el consolidado de consumo de API (VictorIA + Hermes)."""
    vic = _resumen_victoria(conn)
    her = _resumen_hermes()

    combinado = {}
    for k in ("hoy", "d7", "d30", "total"):
        vp = vic["periodos"][k]
        hp = her["periodos"][k]
        combinado[k] = {
            "tokens": vp["total"] + hp["total"],
            "prompt": vp["prompt"] + hp["prompt"],
            "completion": vp["completion"] + hp["completion"],
            "llamadas_victoria": vp["llamadas"],
            "sesiones_hermes": hp["sesiones"],
            "mensajes_hermes": hp["mensajes"],
            "coste": round(vp["coste"] + hp["coste"], 4),
        }

    modelos = sorted(
        vic["por_modelo"] + her["por_modelo"],
        key=lambda m: (m["total"], m["llamadas"]),
        reverse=True,
    )
    max_tok = max((m["total"] for m in modelos), default=1) or 1
    for m in modelos:
        m["pct_barra"] = round(m["total"] * 100.0 / max_tok, 1) if m["total"] > 0 else 0.0

    return {
        "combinado": combinado,
        "victoria": vic,
        "hermes": her,
        "modelos": modelos,
    }
