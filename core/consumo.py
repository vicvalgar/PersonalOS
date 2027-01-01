"""Consumo de API (VictorIA + Hermes Agent + Antigravity) y alertas por saldo restante.

Lee en modo sólo lectura:
1. `router_tool_call_log` de `victoria.db` (llamadas de los módulos de VictorIA).
2. `session_model_usage` (o `sessions` como respaldo) de `state.db` de Hermes Agent
   (si existe en `HERMES_STATE_DB` o `/root/.hermes/state.db`).
3. Snapshot JSON de Antigravity en `VICTORIA_ANTIGRAVITY_FILE` o
   `<VICTORIA_DATA_DIR>/antigravity_usage.json`.

Nunca falla si Hermes o el snapshot de Antigravity no existen en esta máquina:
degrada con suavidad y muestra el resto sin error.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent

# Precios oficiales Standard del tier de pago de Gemini (USD por 1M tokens).
PRECIOS_USD_1M: dict[str, dict[str, float]] = {
    "gemini-3-flash-preview": {"input": 0.50, "output": 3.00, "cache_read": 0.05},
    "gemini-3.1-flash-lite": {"input": 0.25, "output": 1.50, "cache_read": 0.025},
    "gemini-3.5-flash-lite": {"input": 0.25, "output": 1.50, "cache_read": 0.025},
}
PRECIO_GEMINI_FALLBACK = {"input": 0.50, "output": 3.00, "cache_read": 0.05}
USD_A_EUR_FALLBACK = 0.92
ANTIGRAVITY_STALE_HORAS = 24.0

# Claves en la tabla `preferencias` (sin esquema nuevo).
PREF_GEMINI_PRESUPUESTO_USD = "consumo_gemini_presupuesto_usd"
PREF_GEMINI_AVISO_MEDIA = "consumo_gemini_aviso_media_pct"
PREF_GEMINI_AVISO_ALTA = "consumo_gemini_aviso_alta_pct"
PREF_GEMINI_CAL_SALDO_USD = "consumo_gemini_cal_saldo_usd"
PREF_GEMINI_CAL_BASE_USD = "consumo_gemini_cal_base_usd"
PREF_GEMINI_CAL_EN = "consumo_gemini_cal_en"
PREF_GEMINI_CAL_MES = "consumo_gemini_cal_mes"
PREF_AG_AVISO_MEDIA = "consumo_ag_aviso_media_pct"
PREF_AG_AVISO_ALTA = "consumo_ag_aviso_alta_pct"

CONFIG_POR_DEFECTO: dict[str, Any] = {
    "gemini_presupuesto_usd": 10.0,
    "gemini_aviso_media_pct": 30,
    "gemini_aviso_alta_pct": 15,
    "gemini_cal_saldo_usd": None,
    "gemini_cal_base_usd": 0.0,
    "gemini_cal_en": "",
    "gemini_cal_mes": "",
    "ag_aviso_media_pct": 25,
    "ag_aviso_alta_pct": 10,
}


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
    if not _existe_tabla(conn, "router_tool_call_log"):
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
        "cuotas": datos_cuotas(conn),
    }


# --- Cuotas restantes (Gemini Paid + Antigravity) ----------------------------


def _existe_tabla(conn: sqlite3.Connection, nombre: str) -> bool:
    try:
        from core import db

        return db.existe_tabla(conn, nombre)
    except sqlite3.Error:
        return False


def _float_seguro(valor: Any, defecto: float | None = None) -> float | None:
    if valor is None:
        return defecto
    txt = str(valor).strip().replace(",", ".")
    if not txt:
        return defecto
    try:
        return float(txt)
    except ValueError:
        return defecto


def _int_acotado(valor: Any, defecto: int, minimo: int = 1, maximo: int = 99) -> int:
    num = _float_seguro(valor, None)
    if num is None:
        return defecto
    return max(minimo, min(maximo, int(round(num))))


def _leer_pref(conn: sqlite3.Connection, clave: str, defecto: str = "") -> str:
    if not _existe_tabla(conn, "preferencias"):
        return defecto
    try:
        fila = conn.execute(
            "SELECT valor FROM preferencias WHERE clave = ?", (clave,)
        ).fetchone()
        return str(fila[0]) if fila and fila[0] is not None else defecto
    except sqlite3.Error:
        return defecto


def _escribir_pref(conn: sqlite3.Connection, clave: str, valor: str) -> None:
    conn.execute(
        "INSERT INTO preferencias (clave, valor) VALUES (?, ?) "
        "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
        (clave, valor),
    )


def _inicio_mes_utc(ahora: datetime | None = None) -> tuple[str, str, float]:
    """Devuelve (YYYY-MM, YYYY-MM-01, epoch_inicio_mes_utc)."""
    ref = ahora or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    inicio = ref.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return inicio.strftime("%Y-%m"), inicio.strftime("%Y-%m-%d"), inicio.timestamp()


_CLAVES_CONFIG_CUOTAS = (
    PREF_GEMINI_PRESUPUESTO_USD,
    PREF_GEMINI_CAL_SALDO_USD,
    PREF_GEMINI_CAL_BASE_USD,
    PREF_GEMINI_CAL_EN,
    PREF_GEMINI_CAL_MES,
    PREF_GEMINI_AVISO_MEDIA,
    PREF_GEMINI_AVISO_ALTA,
    PREF_AG_AVISO_MEDIA,
    PREF_AG_AVISO_ALTA,
)


def leer_config_cuotas(conn: sqlite3.Connection) -> dict[str, Any]:
    """Lee crédito mensual gratis ($ USD), calibración y umbrales en una sola consulta."""
    prefs: dict[str, str] = {}
    if _existe_tabla(conn, "preferencias"):
        try:
            ph = ",".join("?" for _ in _CLAVES_CONFIG_CUOTAS)
            prefs = {
                str(r[0]): str(r[1])
                for r in conn.execute(
                    f"SELECT clave, valor FROM preferencias WHERE clave IN ({ph})",
                    _CLAVES_CONFIG_CUOTAS,
                ).fetchall()
                if r[1] is not None
            }
        except sqlite3.Error:
            prefs = {}

    presupuesto_usd = _float_seguro(
        prefs.get(PREF_GEMINI_PRESUPUESTO_USD, ""),
        CONFIG_POR_DEFECTO["gemini_presupuesto_usd"],
    )
    if presupuesto_usd is None or presupuesto_usd <= 0:
        presupuesto_usd = float(CONFIG_POR_DEFECTO["gemini_presupuesto_usd"])

    cal_raw = prefs.get(PREF_GEMINI_CAL_SALDO_USD, "").strip()
    cal_saldo_usd = _float_seguro(cal_raw, None) if cal_raw else None
    cal_base = _float_seguro(prefs.get(PREF_GEMINI_CAL_BASE_USD, "0"), 0.0) or 0.0
    cal_en = prefs.get(PREF_GEMINI_CAL_EN, "").strip()
    cal_mes = prefs.get(PREF_GEMINI_CAL_MES, "").strip()

    g_media = _int_acotado(
        prefs.get(PREF_GEMINI_AVISO_MEDIA, ""),
        CONFIG_POR_DEFECTO["gemini_aviso_media_pct"],
    )
    g_alta = _int_acotado(
        prefs.get(PREF_GEMINI_AVISO_ALTA, ""),
        CONFIG_POR_DEFECTO["gemini_aviso_alta_pct"],
    )
    if g_alta >= g_media:
        g_alta = max(1, g_media - 1)

    ag_media = _int_acotado(
        prefs.get(PREF_AG_AVISO_MEDIA, ""),
        CONFIG_POR_DEFECTO["ag_aviso_media_pct"],
    )
    ag_alta = _int_acotado(
        prefs.get(PREF_AG_AVISO_ALTA, ""),
        CONFIG_POR_DEFECTO["ag_aviso_alta_pct"],
    )
    if ag_alta >= ag_media:
        ag_alta = max(1, ag_media - 1)

    return {
        "gemini_presupuesto_usd": round(presupuesto_usd, 2),
        "gemini_aviso_media_pct": g_media,
        "gemini_aviso_alta_pct": g_alta,
        "gemini_cal_saldo_usd": round(cal_saldo_usd, 4) if cal_saldo_usd is not None else None,
        "gemini_cal_base_usd": round(cal_base, 6),
        "gemini_cal_en": cal_en,
        "gemini_cal_mes": cal_mes,
        "ag_aviso_media_pct": ag_media,
        "ag_aviso_alta_pct": ag_alta,
    }


def _usd_a_eur(conn: sqlite3.Connection) -> tuple[float, str]:
    """Devuelve (factor EUR por 1 USD, origen) usando tipos BCE de `markets_tipo_cambio`."""
    if _existe_tabla(conn, "markets_tipo_cambio"):
        try:
            fila = conn.execute(
                "SELECT unidades FROM markets_tipo_cambio WHERE moneda = 'USD'"
            ).fetchone()
            if fila and fila[0] is not None:
                usd_por_eur = Decimal(str(fila[0]))
                if usd_por_eur > 0:
                    return float(Decimal("1") / usd_por_eur), "bce"
        except Exception:
            pass
    return USD_A_EUR_FALLBACK, "estimado"


def _precio_gemini_modelo(modelo: str) -> dict[str, float]:
    m = str(modelo or "").strip().lower()
    for clave, precios in PRECIOS_USD_1M.items():
        if clave in m:
            return precios
    return PRECIO_GEMINI_FALLBACK


def _coste_tokens_usd(
    modelo: str,
    prompt_tokens: int,
    completion_tokens: int,
    cache_read_tokens: int = 0,
) -> float:
    p = _precio_gemini_modelo(modelo)
    return (
        max(0, prompt_tokens) * p["input"]
        + max(0, completion_tokens) * p["output"]
        + max(0, cache_read_tokens) * p["cache_read"]
    ) / 1_000_000.0


def _gasto_gemini_paid_victoria(conn: sqlite3.Connection, *, desde_iso: str = "") -> dict[str, Any]:
    vacio = {"llamadas": 0, "prompt": 0, "completion": 0, "coste_usd": 0.0}
    if not _existe_tabla(conn, "router_tool_call_log"):
        return vacio
    try:
        if desde_iso:
            filas = conn.execute(
                "SELECT modelo, prompt_tokens, completion_tokens, coste "
                "FROM router_tool_call_log "
                "WHERE lower(proveedor) = 'gemini-paid' AND substr(creado_en, 1, 10) >= ?",
                (desde_iso,),
            ).fetchall()
        else:
            filas = conn.execute(
                "SELECT modelo, prompt_tokens, completion_tokens, coste "
                "FROM router_tool_call_log WHERE lower(proveedor) = 'gemini-paid'"
            ).fetchall()
    except sqlite3.Error:
        return vacio

    llamadas = 0
    prompt = 0
    completion = 0
    coste_usd = 0.0
    for r in filas:
        llamadas += 1
        pt = int(r[1] or 0)
        ct = int(r[2] or 0)
        prompt += pt
        completion += ct
        c_row = float(r[3] or 0.0)
        coste_usd += c_row if c_row > 0 else _coste_tokens_usd(str(r[0] or ""), pt, ct)

    return {
        "llamadas": llamadas,
        "prompt": prompt,
        "completion": completion,
        "coste_usd": round(coste_usd, 6),
    }


def _gasto_gemini_paid_hermes(*, desde_ts: float = 0.0) -> dict[str, Any]:
    ruta = _ruta_hermes_db()
    vacio = {
        "disponible": False,
        "fuente": None,
        "llamadas": 0,
        "prompt": 0,
        "completion": 0,
        "cache_read": 0,
        "coste_usd": 0.0,
        "historico_usd": 0.0,
        "sin_atribuir_usd": 0.0,
    }
    if ruta is None:
        return vacio

    try:
        hconn = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True, timeout=3)
    except sqlite3.Error:
        return vacio

    try:
        tablas = {
            r[0]
            for r in hconn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "session_model_usage" in tablas:
            cols = {
                r[1] for r in hconn.execute("PRAGMA table_info(session_model_usage)").fetchall()
            }
            col_cache = "cache_read_tokens" if "cache_read_tokens" in cols else None
            col_cost = "estimated_cost_usd" if "estimated_cost_usd" in cols else None
            col_calls = "api_call_count" if "api_call_count" in cols else None
            col_ts = "last_seen" if "last_seen" in cols else ("first_seen" if "first_seen" in cols else None)
            sel_cache = col_cache or "0"
            sel_cost = col_cost or "0.0"
            sel_calls = col_calls or "1"
            sel_ts = col_ts or "0"

            filas = hconn.execute(
                f"SELECT model, {sel_calls}, input_tokens, output_tokens, {sel_cache}, {sel_cost}, {sel_ts} "
                "FROM session_model_usage "
                "WHERE lower(COALESCE(billing_provider, '')) = 'custom:gemini-paid'"
            ).fetchall()
            llamadas = prompt = completion = cache_read = 0
            coste_usd = 0.0
            historico_usd = 0.0
            for r in filas:
                mod = str(r[0] or "")
                calls = int(r[1] or 0)
                pt = int(r[2] or 0)
                ct = int(r[3] or 0)
                cr = int(r[4] or 0)
                est = float(r[5] or 0.0)
                ts_row = float(r[6] or 0.0) if r[6] is not None else 0.0
                c_val = est if est > 0 else _coste_tokens_usd(mod, pt, ct, cr)
                historico_usd += c_val
                if desde_ts > 0 and col_ts and ts_row > 0 and ts_row < desde_ts:
                    continue
                llamadas += calls
                prompt += pt
                completion += ct
                cache_read += cr
                coste_usd += c_val

            sin_atribuir = 0.0
            filas_amb = hconn.execute(
                f"SELECT model, input_tokens, output_tokens, {sel_cache}, {sel_cost} "
                "FROM session_model_usage "
                "WHERE lower(COALESCE(billing_provider, '')) = 'custom' "
                "AND lower(COALESCE(model, '')) LIKE '%gemini%'"
            ).fetchall()
            for r in filas_amb:
                est = float(r[4] or 0.0)
                sin_atribuir += (
                    est
                    if est > 0
                    else _coste_tokens_usd(str(r[0] or ""), int(r[1] or 0), int(r[2] or 0), int(r[3] or 0))
                )

            return {
                "disponible": True,
                "fuente": "session_model_usage",
                "llamadas": llamadas,
                "prompt": prompt,
                "completion": completion,
                "cache_read": cache_read,
                "coste_usd": round(coste_usd, 6),
                "historico_usd": round(historico_usd, 6),
                "sin_atribuir_usd": round(sin_atribuir, 6),
            }

        if "sessions" in tablas:
            cols = {r[1] for r in hconn.execute("PRAGMA table_info(sessions)").fetchall()}
            if "billing_provider" in cols:
                col_in = "input_tokens" if "input_tokens" in cols else "prompt_tokens"
                col_out = "output_tokens" if "output_tokens" in cols else "completion_tokens"
                col_cost = "estimated_cost_usd" if "estimated_cost_usd" in cols else None
                col_ts = "started_at" if "started_at" in cols else None
                sel_cost = col_cost or "0.0"
                sel_ts = col_ts or "0"
                filas = hconn.execute(
                    f"SELECT model, {col_in}, {col_out}, {sel_cost}, {sel_ts} FROM sessions "
                    "WHERE lower(COALESCE(billing_provider, '')) = 'custom:gemini-paid'"
                ).fetchall()
                llamadas = prompt = completion = 0
                coste_usd = 0.0
                historico_usd = 0.0
                for r in filas:
                    pt = int(r[1] or 0)
                    ct = int(r[2] or 0)
                    est = float(r[3] or 0.0)
                    ts_row = float(r[4] or 0.0) if isinstance(r[4], (int, float)) else 0.0
                    c_val = est if est > 0 else _coste_tokens_usd(str(r[0] or ""), pt, ct)
                    historico_usd += c_val
                    if desde_ts > 0 and col_ts and ts_row > 0 and ts_row < desde_ts:
                        continue
                    llamadas += 1
                    prompt += pt
                    completion += ct
                    coste_usd += c_val
                return {
                    "disponible": True,
                    "fuente": "sessions",
                    "llamadas": llamadas,
                    "prompt": prompt,
                    "completion": completion,
                    "cache_read": 0,
                    "coste_usd": round(coste_usd, 6),
                    "historico_usd": round(historico_usd, 6),
                    "sin_atribuir_usd": 0.0,
                }
        return vacio
    except sqlite3.Error:
        return vacio
    finally:
        hconn.close()


def _estado_por_porcentaje(pct_restante: float, umbral_media: int, umbral_alta: int) -> str:
    if pct_restante <= umbral_alta:
        return "alta"
    if pct_restante <= umbral_media:
        return "media"
    return "ok"


def resumen_gemini_paid(
    conn: sqlite3.Connection,
    *,
    config: dict[str, Any] | None = None,
    ahora: datetime | None = None,
) -> dict[str, Any]:
    """Calcula el consumo del mes frente al crédito mensual gratis ($10 USD por defecto)."""
    cfg = config or leer_config_cuotas(conn)
    usd_eur, fuente_fx = _usd_a_eur(conn)
    mes_actual, inicio_iso, inicio_ts = _inicio_mes_utc(ahora)

    vic = _gasto_gemini_paid_victoria(conn, desde_iso=inicio_iso)
    her = _gasto_gemini_paid_hermes(desde_ts=inicio_ts)
    vic_hist = _gasto_gemini_paid_victoria(conn)

    total_mes_usd = vic["coste_usd"] + her["coste_usd"]
    historico_usd = vic_hist["coste_usd"] + float(her.get("historico_usd") or 0.0)
    presupuesto_usd = float(cfg["gemini_presupuesto_usd"])

    cal_saldo_usd = cfg.get("gemini_cal_saldo_usd")
    cal_base_usd = float(cfg.get("gemini_cal_base_usd") or 0.0)
    cal_mes = str(cfg.get("gemini_cal_mes") or "")
    calibrado = cal_saldo_usd is not None and (not cal_mes or cal_mes == mes_actual)

    if calibrado:
        delta_usd = max(0.0, total_mes_usd - cal_base_usd)
        gasto_desde_cal_usd = delta_usd
        restante_usd = float(cal_saldo_usd) - gasto_desde_cal_usd
        gastado_usd = max(0.0, presupuesto_usd - restante_usd)
    else:
        gasto_desde_cal_usd = total_mes_usd
        gastado_usd = total_mes_usd
        restante_usd = presupuesto_usd - gastado_usd

    pct_restante = (restante_usd / presupuesto_usd) * 100.0 if presupuesto_usd > 0 else 0.0
    pct_restante_clamped = max(0.0, min(100.0, round(pct_restante, 1)))
    agotado = restante_usd <= 0.0
    estado = (
        "alta"
        if agotado
        else _estado_por_porcentaje(pct_restante, cfg["gemini_aviso_media_pct"], cfg["gemini_aviso_alta_pct"])
    )

    return {
        "mes": mes_actual,
        "presupuesto_usd": round(presupuesto_usd, 2),
        "gastado_usd": round(gastado_usd, 2),
        "gasto_tracked_usd": round(total_mes_usd, 4),
        "gasto_desde_cal_usd": round(gasto_desde_cal_usd, 2),
        "historico_usd": round(historico_usd, 2),
        "restante_usd": round(max(0.0, restante_usd), 2),
        "restante_real_usd": round(restante_usd, 2),
        "restante_eur_equiv": round(max(0.0, restante_usd) * usd_eur, 2),
        "coste_real_eur": round(max(0.0, -restante_usd) * usd_eur, 2),
        "pct_restante": pct_restante_clamped,
        "agotado": agotado,
        "estado": estado,
        "usd_a_eur": round(usd_eur, 4),
        "fuente_fx": fuente_fx,
        "calibrado": calibrado,
        "calibrado_en": cfg.get("gemini_cal_en") or "",
        "calibrado_saldo_usd": cal_saldo_usd if calibrado else None,
        "victoria": vic,
        "hermes": her,
        "sin_atribuir_usd": round(her.get("sin_atribuir_usd", 0.0), 2),
        "umbral_media_pct": cfg["gemini_aviso_media_pct"],
        "umbral_alta_pct": cfg["gemini_aviso_alta_pct"],
    }


def guardar_config_cuotas(
    conn: sqlite3.Connection,
    *,
    presupuesto_usd: float | str | None = None,
    saldo_actual_usd: float | str | None = None,
    gemini_aviso_media_pct: int | str | None = None,
    gemini_aviso_alta_pct: int | str | None = None,
    ag_aviso_media_pct: int | str | None = None,
    ag_aviso_alta_pct: int | str | None = None,
    limpiar_calibracion: bool = False,
    ahora: datetime | None = None,
) -> dict[str, Any]:
    """Persiste crédito mensual gratis ($ USD), calibración y umbrales en `preferencias`."""
    actual = leer_config_cuotas(conn)
    mes_actual, inicio_iso, inicio_ts = _inicio_mes_utc(ahora)

    if presupuesto_usd is not None and str(presupuesto_usd).strip() != "":
        val = _float_seguro(presupuesto_usd, None)
        if val is not None and val > 0:
            _escribir_pref(conn, PREF_GEMINI_PRESUPUESTO_USD, f"{val:.2f}")

    if limpiar_calibracion:
        _escribir_pref(conn, PREF_GEMINI_CAL_SALDO_USD, "")
        _escribir_pref(conn, PREF_GEMINI_CAL_BASE_USD, "0")
        _escribir_pref(conn, PREF_GEMINI_CAL_EN, "")
        _escribir_pref(conn, PREF_GEMINI_CAL_MES, "")
    elif saldo_actual_usd is not None and str(saldo_actual_usd).strip() != "":
        saldo = _float_seguro(saldo_actual_usd, None)
        if saldo is not None and saldo >= 0:
            vic = _gasto_gemini_paid_victoria(conn, desde_iso=inicio_iso)
            her = _gasto_gemini_paid_hermes(desde_ts=inicio_ts)
            base_usd = vic["coste_usd"] + her["coste_usd"]
            ahora_iso = (ahora or datetime.now(timezone.utc)).isoformat(timespec="seconds")
            _escribir_pref(conn, PREF_GEMINI_CAL_SALDO_USD, f"{saldo:.4f}")
            _escribir_pref(conn, PREF_GEMINI_CAL_BASE_USD, f"{base_usd:.6f}")
            _escribir_pref(conn, PREF_GEMINI_CAL_EN, ahora_iso)
            _escribir_pref(conn, PREF_GEMINI_CAL_MES, mes_actual)

    g_media = _int_acotado(gemini_aviso_media_pct, actual["gemini_aviso_media_pct"])
    g_alta = _int_acotado(gemini_aviso_alta_pct, actual["gemini_aviso_alta_pct"])
    if g_alta >= g_media:
        g_alta = max(1, g_media - 1)
    _escribir_pref(conn, PREF_GEMINI_AVISO_MEDIA, str(g_media))
    _escribir_pref(conn, PREF_GEMINI_AVISO_ALTA, str(g_alta))

    ag_media = _int_acotado(ag_aviso_media_pct, actual["ag_aviso_media_pct"])
    ag_alta = _int_acotado(ag_aviso_alta_pct, actual["ag_aviso_alta_pct"])
    if ag_alta >= ag_media:
        ag_alta = max(1, ag_media - 1)
    _escribir_pref(conn, PREF_AG_AVISO_MEDIA, str(ag_media))
    _escribir_pref(conn, PREF_AG_AVISO_ALTA, str(ag_alta))

    conn.commit()
    return leer_config_cuotas(conn)


def _candidatas_antigravity_json(data_dir: Path | None = None) -> list[Path]:
    env_file = (os.environ.get("VICTORIA_ANTIGRAVITY_FILE") or "").strip()
    if env_file:
        return [Path(env_file)]
    candidatas: list[Path] = []
    if data_dir is not None:
        candidatas.append(Path(data_dir) / "antigravity_usage.json")
    else:
        env_dir = (os.environ.get("VICTORIA_DATA_DIR") or "").strip()
        base = Path(env_dir) if env_dir else RAIZ / "data"
        if not base.is_absolute():
            base = RAIZ / base
        candidatas.append(base / "antigravity_usage.json")
    # Sincronización automática vía Syncthing desde el hook de usage-hud en PC (sin tareas en Windows).
    env_vault = (os.environ.get("VICTORIA_VAULT_ROOT") or "").strip()
    if env_vault:
        candidatas.append(Path(env_vault) / ".victoria" / "antigravity_usage.json")
    vistas: list[Path] = []
    for p in candidatas:
        if p not in vistas:
            vistas.append(p)
    return vistas


def ruta_antigravity_json(data_dir: Path | None = None) -> Path:
    """Ruta del snapshot JSON más reciente de Antigravity (Syncthing o local)."""
    candidatas = _candidatas_antigravity_json(data_dir)
    existentes: list[tuple[float, Path]] = []
    for p in candidatas:
        try:
            if p.is_file():
                existentes.append((p.stat().st_mtime, p))
        except OSError:
            continue
    if existentes:
        existentes.sort(key=lambda x: x[0], reverse=True)
        return existentes[0][1]
    return candidatas[0]


def guardar_antigravity_snapshot(payload: dict[str, Any], *, data_dir: Path | None = None) -> Path:
    """Valida y guarda atómicamente el snapshot de cuotas de Antigravity."""
    if not isinstance(payload, dict):
        raise ValueError("El snapshot de Antigravity debe ser un objeto JSON.")
    pools = payload.get("pools")
    credits = payload.get("credits")
    if pools is not None and not isinstance(pools, list):
        raise ValueError("'pools' debe ser una lista.")
    if credits is not None and not isinstance(credits, dict):
        raise ValueError("'credits' debe ser un objeto.")
    if pools is None and credits is None:
        raise ValueError("Faltan 'pools' y 'credits' en el snapshot.")

    datos = dict(payload)
    datos.setdefault("receivedAtIso", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    if not datos.get("generatedAtMs"):
        datos["generatedAtMs"] = int(datetime.now(timezone.utc).timestamp() * 1000)

    env_file = (os.environ.get("VICTORIA_ANTIGRAVITY_FILE") or "").strip()
    if env_file:
        destino = Path(env_file)
    elif data_dir is not None:
        destino = Path(data_dir) / "antigravity_usage.json"
    else:
        env_dir = (os.environ.get("VICTORIA_DATA_DIR") or "").strip()
        base = Path(env_dir) if env_dir else RAIZ / "data"
        if not base.is_absolute():
            base = RAIZ / base
        destino = base / "antigravity_usage.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, destino)
    return destino


def _parse_ts_antigravity(datos: dict[str, Any]) -> datetime | None:
    ms = datos.get("generatedAtMs")
    if isinstance(ms, (int, float)) and ms > 0:
        return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
    iso = str(datos.get("receivedAtIso") or "").strip()
    if iso:
        try:
            dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _a_madrid(dt_utc: datetime) -> datetime:
    try:
        from zoneinfo import ZoneInfo

        return dt_utc.astimezone(ZoneInfo("Europe/Madrid"))
    except Exception:
        y = dt_utc.year
        mar31 = datetime(y, 3, 31, 1, 0, tzinfo=timezone.utc)
        dst_start = mar31 - timedelta(days=(mar31.weekday() + 1) % 7)
        oct31 = datetime(y, 10, 31, 1, 0, tzinfo=timezone.utc)
        dst_end = oct31 - timedelta(days=(oct31.weekday() + 1) % 7)
        offset = 2 if dst_start <= dt_utc < dst_end else 1
        return dt_utc + timedelta(hours=offset)


def _countdown_vivo(reset_iso: str, ahora_utc: datetime) -> tuple[str, str]:
    """Recalcula cuenta atrás y hora local Europe/Madrid desde `reset_time`."""
    if not reset_iso:
        return "—", "—"
    try:
        reset_dt = datetime.fromisoformat(reset_iso.replace("Z", "+00:00"))
        if reset_dt.tzinfo is None:
            reset_dt = reset_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return "—", "—"

    diff_s = int((reset_dt - ahora_utc).total_seconds())
    local_str = _a_madrid(reset_dt).strftime("%H:%M")
    if diff_s <= 0:
        return "Ya reiniciado", local_str
    dias, rem = divmod(diff_s, 86400)
    horas, rem = divmod(rem, 3600)
    mins = rem // 60
    if dias > 0:
        return f"{dias}d {horas}h", local_str
    if horas > 0:
        return f"{horas}h {mins:02d}m", local_str
    return f"{mins}m", local_str


def resumen_antigravity(
    *,
    umbral_media_pct: int = 25,
    umbral_alta_pct: int = 10,
    ahora: datetime | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Lee y normaliza el snapshot local de Antigravity."""
    ruta = ruta_antigravity_json(data_dir)
    vacio = {
        "disponible": False,
        "ruta": str(ruta),
        "actualizado_en": "",
        "antiguedad_horas": None,
        "desactualizado": False,
        "pools": [],
        "credits": None,
        "weekly": None,
    }
    if not ruta.is_file():
        return vacio

    try:
        crudo = json.loads(ruta.read_text(encoding="utf-8"))
        if not isinstance(crudo, dict):
            return vacio
    except (OSError, ValueError):
        return vacio

    ahora_utc = ahora or datetime.now(timezone.utc)
    if ahora_utc.tzinfo is None:
        ahora_utc = ahora_utc.replace(tzinfo=timezone.utc)

    ts = _parse_ts_antigravity(crudo)
    antiguedad_h = round(max(0.0, (ahora_utc - ts).total_seconds() / 3600.0), 1) if ts else None
    desactualizado = antiguedad_h is not None and antiguedad_h >= ANTIGRAVITY_STALE_HORAS

    pools_out: list[dict[str, Any]] = []
    for raw_p in crudo.get("pools") or []:
        if not isinstance(raw_p, dict):
            continue
        title = str(raw_p.get("title") or "Pool").strip()
        pct = _float_seguro(raw_p.get("remainingPct"), None)
        if pct is None:
            frac = _float_seguro(raw_p.get("remainingFraction"), 0.0) or 0.0
            pct = frac * 100.0
        pct = max(0.0, min(100.0, round(pct, 1)))
        cd = raw_p.get("countdown") if isinstance(raw_p.get("countdown"), dict) else {}
        reset_time = str(raw_p.get("resetTime") or "")
        cd_text, cd_local = _countdown_vivo(reset_time, ahora_utc)
        if cd_text == "—":
            cd_text = str(cd.get("text") or "—")
            cd_local = str(cd.get("localTime") or "—")
        pools_out.append({
            "title": title,
            "remaining_pct": pct,
            "reset_time": reset_time,
            "countdown_text": cd_text,
            "countdown_local": cd_local,
            "is_active": bool(raw_p.get("isActivePool")),
            "estado": _estado_por_porcentaje(pct, umbral_media_pct, umbral_alta_pct),
        })

    credits_out = None
    raw_c = crudo.get("credits")
    if isinstance(raw_c, dict):
        avail_p = int(_float_seguro(raw_c.get("availablePrompt"), 0) or 0)
        month_p = int(_float_seguro(raw_c.get("monthlyPrompt"), 0) or 0)
        avail_f = int(_float_seguro(raw_c.get("availableFlow"), 0) or 0)
        month_f = int(_float_seguro(raw_c.get("monthlyFlow"), 0) or 0)
        credits_out = {
            "plan_name": str(raw_c.get("planName") or "Plan"),
            "available_prompt": avail_p,
            "monthly_prompt": month_p,
            "available_flow": avail_f,
            "monthly_flow": month_f,
        }

    weekly_out = None
    raw_w = crudo.get("weekly")
    if isinstance(raw_w, dict):
        weekly_out = {
            "total_work": int(_float_seguro(raw_w.get("totalWork"), 0) or 0),
            "today_work": int(_float_seguro(raw_w.get("todayWork"), 0) or 0),
            "total_turns": int(_float_seguro(raw_w.get("totalTurns"), 0) or 0),
        }

    return {
        "disponible": True,
        "ruta": str(ruta),
        "actualizado_en": _a_madrid(ts).strftime("%Y-%m-%d %H:%M") if ts else "",
        "actualizado_iso": ts.isoformat(timespec="seconds") if ts else "",
        "antiguedad_horas": antiguedad_h,
        "desactualizado": desactualizado,
        "pools": pools_out,
        "credits": credits_out,
        "weekly": weekly_out,
        "umbral_media_pct": umbral_media_pct,
        "umbral_alta_pct": umbral_alta_pct,
    }


def _slug_id(texto: str) -> str:
    limpio = "".join(ch.lower() if ch.isalnum() else "-" for ch in str(texto or ""))
    while "--" in limpio:
        limpio = limpio.replace("--", "-")
    return limpio.strip("-")[:40] or "pool"


def evaluar_alertas_cuotas(
    conn: sqlite3.Connection,
    *,
    ahora: datetime | None = None,
    data_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Genera alertas proactivas en función del saldo/cuota restante."""
    cfg = leer_config_cuotas(conn)
    gem = resumen_gemini_paid(conn, config=cfg, ahora=ahora)
    ag = resumen_antigravity(
        umbral_media_pct=cfg["ag_aviso_media_pct"],
        umbral_alta_pct=cfg["ag_aviso_alta_pct"],
        ahora=ahora,
        data_dir=data_dir,
    )
    alertas: list[dict[str, Any]] = []

    # --- Gemini de Pago (crédito mensual gratuito $10 USD) ---
    tiene_datos_gemini = (
        gem["calibrado"]
        or gem["victoria"]["llamadas"] > 0
        or gem["hermes"]["llamadas"] > 0
    )
    if tiene_datos_gemini:
        if gem["agotado"]:
            alertas.append({
                "id": "consumo-gemini-paid",
                "modulo": "consumo",
                "severidad": "alta",
                "titulo": "Crédito gratis mensual de Gemini agotado",
                "detalle": (
                    f"Consumo del mes ({gem['mes']}): ${gem['gastado_usd']:.2f} sobre "
                    f"${gem['presupuesto_usd']:.2f} gratis. Exceso estimado: {gem['coste_real_eur']:.2f} €."
                ),
                "valor": 0.0,
                "umbral": gem["umbral_alta_pct"],
                "enlace": "/consumo",
                "tier": "agotado",
            })
        elif gem["estado"] in ("alta", "media"):
            umbral = gem["umbral_alta_pct"] if gem["estado"] == "alta" else gem["umbral_media_pct"]
            etiqueta = "bajo" if gem["estado"] == "alta" else "en descenso"
            alertas.append({
                "id": "consumo-gemini-paid",
                "modulo": "consumo",
                "severidad": gem["estado"],
                "titulo": (
                    f"Crédito gratis Gemini {etiqueta}: queda {gem['pct_restante']:.0f}% "
                    f"(${gem['restante_usd']:.2f})"
                ),
                "detalle": (
                    f"Quedan ${gem['restante_usd']:.2f} de ${gem['presupuesto_usd']:.2f} gratis "
                    f"este mes ({gem['mes']}). Mientras quede crédito, gasto real: 0,00 €."
                ),
                "valor": gem["pct_restante"],
                "umbral": umbral,
                "enlace": "/consumo",
                "tier": gem["estado"],
            })

    # --- Antigravity ---
    if ag["disponible"]:
        for p in ag["pools"]:
            if p["estado"] in ("alta", "media"):
                umbral = ag["umbral_alta_pct"] if p["estado"] == "alta" else ag["umbral_media_pct"]
                reset_txt = (
                    f" Reset en {p['countdown_text']} ({p['countdown_local']})."
                    if p["countdown_text"] and p["countdown_text"] != "—"
                    else ""
                )
                alertas.append({
                    "id": f"consumo-antigravity-pool-{_slug_id(p['title'])}",
                    "modulo": "consumo",
                    "severidad": p["estado"],
                    "titulo": f"Antigravity ({p['title']}): queda {p['remaining_pct']:.0f}%",
                    "detalle": f"Cuota del pool al {p['remaining_pct']:.1f}% restante.{reset_txt}",
                    "valor": p["remaining_pct"],
                    "umbral": umbral,
                    "enlace": "/consumo",
                    "reset_time": p["reset_time"],
                    "tier": p["estado"],
                })

        if ag["desactualizado"]:
            alertas.append({
                "id": "consumo-antigravity-stale",
                "modulo": "consumo",
                "severidad": "info",
                "titulo": f"Antigravity sin sincronizar desde hace {ag['antiguedad_horas']:.0f} h",
                "detalle": "Sincroniza el snapshot cuando uses Antigravity en el PC.",
                "valor": ag["antiguedad_horas"],
                "umbral": ANTIGRAVITY_STALE_HORAS,
                "enlace": "/consumo",
                "tier": "info",
            })

    return alertas


def datos_cuotas(
    conn: sqlite3.Connection,
    *,
    ahora: datetime | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Resumen consolidado de cuotas restantes, configuración y alertas."""
    cfg = leer_config_cuotas(conn)
    gem = resumen_gemini_paid(conn, config=cfg, ahora=ahora)
    ag = resumen_antigravity(
        umbral_media_pct=cfg["ag_aviso_media_pct"],
        umbral_alta_pct=cfg["ag_aviso_alta_pct"],
        ahora=ahora,
        data_dir=data_dir,
    )
    alertas = evaluar_alertas_cuotas(conn, ahora=ahora, data_dir=data_dir)
    return {
        "config": cfg,
        "gemini_paid": gem,
        "antigravity": ag,
        "alertas": alertas,
    }
