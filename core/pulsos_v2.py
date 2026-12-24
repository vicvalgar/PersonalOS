"""Inteligencia proactiva Fase 2 para VictorIA (0 tokens en reposo).

Amplía `core/pulsos.py` con:
  - A1: Víspera de entregas académicas/GCal y frentes dormidos en `CONTEXTO_ACTIVO.md`.
  - A2: Cola de encargos nocturnos (`proactivo_encargo_nocturno`) para las 03:30 sin ruido nocturno.
  - B1: Agregador determinista para el Wrapped Mensual (`generar_datos_wrapped`).
  - B2: Post-partido del FC Barcelona (marcador final y próximo choque, con opción sin spoilers).
  - B3: Alertas de precio objetivo / invalidación sobre `trading_tesis` + `markets_precio`.
  - B4: Pulso de viernes «Plan del finde».
  - C1: Serendipia semanal cruzando temas recientes de Telegram con `core.cerebro.buscar_hibrido`.
  - D:  Dial de iniciativa (`tranquilo` / `normal` / `activo`) y tipos silenciados.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from core import pulsos

TABLAS_V2 = [
    """
    CREATE TABLE IF NOT EXISTS proactivo_encargo_nocturno (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        titulo       TEXT NOT NULL,
        prompt       TEXT NOT NULL,
        estado       TEXT NOT NULL DEFAULT 'pendiente',
        creado_en    TEXT NOT NULL,
        ejecutado_en TEXT,
        ruta_nota    TEXT NOT NULL DEFAULT '',
        resumen      TEXT NOT NULL DEFAULT '',
        error        TEXT NOT NULL DEFAULT '',
        avisado      INTEGER NOT NULL DEFAULT 0
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS proactivo_preferencia (
        clave TEXT PRIMARY KEY,
        valor TEXT NOT NULL
    );
    """,
]

MODOS_DIAL = ("tranquilo", "normal", "activo")
CLAVE_DIAL = "pulso_modo"
CLAVE_SILENCIADOS = "pulso_silenciados"
CLAVE_SIN_SPOILERS = "barca_sin_spoilers"

TIPOS_TRANQUILO = {"fecha_especial", "partido_barca", "clima_cuidado", "encargo_listo"}

_PALABRAS_ENTREGA = (
    "entreg", "práctica", "practica", "examen", "parcial", "tfm",
    "presenta", "defensa", "proyecto", "memoria", "cita", "médico", "medico",
)

_STOPWORDS_ES = {
    "para", "como", "pero", "porque", "sobre", "entre", "desde", "hasta",
    "donde", "cuando", "quien", "cual", "cuales", "unos", "unas", "este",
    "esta", "estos", "estas", "esos", "esas", "algo", "nada", "todo", "toda",
    "todos", "todas", "mucho", "poco", "muy", "más", "mas", "menos", "bien",
    "mal", "hoy", "ayer", "mañana", "luego", "ahora", "antes", "después",
    "tengo", "tienes", "tiene", "tener", "hacer", "hago", "hace", "quiero",
    "puedo", "puede", "puedes", "dime", "dame", "ponme", "apunta", "guarda",
    "mira", "busca", "leer", "leído", "victoria", "gracias", "hola", "buenas",
    "buenos", "dias", "días", "tardes", "noches", "vale", "okay", "claro",
    "favor", "cosa", "cosas", "tema", "temas", "creo", "sabes", "ver",
}

_RE_NUMERO = re.compile(r"(\d+(?:[.,]\d+)?)")
_RE_FECHA_ISO = re.compile(r"(20\d{2}-\d{2}-\d{2})")


def asegurar_tablas_v2(conn: sqlite3.Connection) -> None:
    pulsos.asegurar_tablas(conn)
    for ddl in TABLAS_V2:
        conn.execute(ddl)
    conn.commit()


# ---------------------------------------------------------------------------
# D. Dial de iniciativa y preferencias (usa `preferencias` o `proactivo_preferencia`)
# ---------------------------------------------------------------------------

def _tabla_prefs(conn: sqlite3.Connection) -> str:
    fila = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='preferencias'"
    ).fetchone()
    return "preferencias" if fila is not None else "proactivo_preferencia"


def _leer_pref(conn: sqlite3.Connection, clave: str, defecto: str = "") -> str:
    asegurar_tablas_v2(conn)
    tabla = _tabla_prefs(conn)
    fila = conn.execute(f"SELECT valor FROM {tabla} WHERE clave = ?", (clave,)).fetchone()
    return str(fila["valor"]) if fila else defecto


def _escribir_pref(conn: sqlite3.Connection, clave: str, valor: str) -> None:
    asegurar_tablas_v2(conn)
    tabla = _tabla_prefs(conn)
    conn.execute(
        f"INSERT INTO {tabla} (clave, valor) VALUES (?, ?) "
        f"ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
        (clave, valor),
    )
    conn.commit()


def leer_dial(conn: sqlite3.Connection) -> dict[str, Any]:
    modo = _leer_pref(conn, CLAVE_DIAL, "normal").strip().lower()
    if modo not in MODOS_DIAL:
        modo = "normal"
    raw_sil = _leer_pref(conn, CLAVE_SILENCIADOS, "[]")
    try:
        silenciados = [str(x) for x in json.loads(raw_sil) if str(x).strip()]
    except Exception:
        silenciados = []
    sin_spoilers = _leer_pref(conn, CLAVE_SIN_SPOILERS, "0").strip() in ("1", "true", "si")
    return {
        "modo": modo,
        "silenciados": sorted(set(silenciados)),
        "barca_sin_spoilers": sin_spoilers,
    }


def guardar_dial(
    conn: sqlite3.Connection,
    *,
    modo: str | None = None,
    silenciar: str | None = None,
    reactivar: str | None = None,
    barca_sin_spoilers: bool | None = None,
) -> dict[str, Any]:
    actual = leer_dial(conn)
    if modo is not None:
        m = modo.strip().lower()
        if m not in MODOS_DIAL:
            raise ValueError(f"Modo no válido ({m}); usa: {', '.join(MODOS_DIAL)}")
        _escribir_pref(conn, CLAVE_DIAL, m)
    sils = set(actual["silenciados"])
    if silenciar:
        sils.add(silenciar.strip())
        _escribir_pref(conn, CLAVE_SILENCIADOS, json.dumps(sorted(sils)))
    if reactivar:
        if reactivar.strip().lower() == "todo":
            sils.clear()
        else:
            sils.discard(reactivar.strip())
        _escribir_pref(conn, CLAVE_SILENCIADOS, json.dumps(sorted(sils)))
    if barca_sin_spoilers is not None:
        _escribir_pref(conn, CLAVE_SIN_SPOILERS, "1" if barca_sin_spoilers else "0")
    return leer_dial(conn)


def pulso_permitido(dial: dict[str, Any], tipo: str, severidad: str = "") -> bool:
    if tipo in set(dial.get("silenciados") or []):
        return False
    modo = dial.get("modo", "normal")
    if modo == "tranquilo":
        if tipo == "clima_cuidado":
            return severidad == "alta"
        return tipo in TIPOS_TRANQUILO
    return True


# ---------------------------------------------------------------------------
# A1. Víspera de entregas y frentes dormidos
# ---------------------------------------------------------------------------

def _mencion_reciente_en_chat(state_db_path: Path | None, palabras: list[str], horas: int = 24) -> bool:
    env_st = (os.environ.get("VICTORIA_HERMES_STATE_DB") or "").strip()
    ruta = state_db_path or (Path(env_st) if env_st else None)
    try:
        ok_r = bool(ruta and ruta.is_file())
    except OSError:
        ok_r = False
    if not ok_r or not palabras:
        return False
    try:
        corte = datetime.now(timezone.utc).timestamp() - horas * 3600
        conn = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True, timeout=3)
        try:
            filas = conn.execute(
                "SELECT m.content FROM messages m JOIN sessions s ON m.session_id = s.id "
                "WHERE m.role = 'user' AND m.timestamp >= ? AND (s.source = 'telegram' OR s.id LIKE '%telegram%')",
                (corte,),
            ).fetchall()
            blob = " ".join(str(r[0] or "").lower() for r in filas)
            return any(p in blob for p in palabras)
        finally:
            conn.close()
    except Exception:
        return False


def evaluar_entregas_y_frentes(
    agenda_items: list[dict[str, Any]] | None,
    momento: datetime,
    *,
    vault_root: Path | None = None,
    state_db_path: Path | None = None,
) -> dict[str, Any] | None:
    """Detecta entregas de mañana (17:00–20:30) o frentes parados >10d."""
    if not (17 <= momento.hour <= 20):
        return None
    manana_iso = (momento.date() + timedelta(days=1)).isoformat()

    for it in agenda_items or []:
        if not isinstance(it, dict):
            continue
        vence = str(it.get("vence_en") or "")
        if not vence.startswith(manana_iso):
            continue
        tit = str(it.get("titulo") or "").strip()
        tit_low = tit.lower()
        if any(kw in tit_low for kw in _PALABRAS_ENTREGA):
            tokens = [w for w in re.findall(r"[a-záéíóúñ0-9]{4,}", tit_low) if w not in _STOPWORDS_ES]
            if not _mencion_reciente_en_chat(state_db_path, tokens[:3], horas=18):
                hora_txt = str(it.get("hora_texto") or ("Todo el día" if it.get("todo_el_dia") else vence[11:16]))
                return {
                    "event_id": f"entrega:{manana_iso}:{re.sub(r'[^a-z0-9]+', '-', tit_low)[:24]}",
                    "trigger": True,
                    "tipo": "entrega_vispera",
                    "titulo": f"Mañana tienes: {tit}",
                    "mensaje": f"Vence mañana ({hora_txt}). ¿Lo llevas cerrado o te echo un cable a repasarlo?",
                    "urgente": False,
                    "necesita_postal": False,
                }

    # Si no hay entrega mañana, revisar frentes dormidos en CONTEXTO_ACTIVO.md (>10 días)
    env_vr = (os.environ.get("VICTORIA_VAULT_ROOT") or "").strip()
    root = vault_root or (Path(env_vr) if env_vr else None)
    ctx = (root / "CONTEXTO_ACTIVO.md") if root else None
    try:
        has_ctx = bool(ctx and ctx.is_file())
    except OSError:
        has_ctx = False
    if has_ctx:
        try:
            hoy = momento.date()
            for ln in ctx.read_text(encoding="utf-8", errors="replace").splitlines():
                m = _RE_FECHA_ISO.search(ln)
                if not m:
                    continue
                try:
                    f_frente = date.fromisoformat(m.group(1))
                except ValueError:
                    continue
                dias = (hoy - f_frente).days
                if dias >= 10:
                    limpia = re.sub(r"\[?\d{4}-\d{2}-\d{2}\]?", "", ln).strip(" -*#\t:")
                    semana = hoy.strftime("%Y-W%W")
                    return {
                        "event_id": f"frente:{semana}:{re.sub(r'[^a-z0-9]+', '-', limpia.lower())[:20]}",
                        "trigger": True,
                        "tipo": "frente_dormido",
                        "titulo": f"Frente parado ({dias} días): {limpia[:60]}",
                        "mensaje": f"Lleva {dias} días sin movimiento en CONTEXTO_ACTIVO. ¿Le dedicamos hoy 15 minutos a un primer paso?",
                        "urgente": False,
                        "necesita_postal": False,
                    }
        except Exception:
            pass
    return None


# ---------------------------------------------------------------------------
# B2. Post-partido FC Barcelona
# ---------------------------------------------------------------------------

def _fetch_json(url: str, timeout: float = 8.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 VictorIA/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def evaluar_barca_post(
    conn: sqlite3.Connection,
    momento: datetime,
    *,
    fetcher: Callable[[str], dict[str, Any]] | None = None,
    sin_spoilers: bool = False,
) -> dict[str, Any] | None:
    """Detecta partidos del Barça recién terminados (últimas 15 h) para comentar resultado."""
    fetch_fn = fetcher or _fetch_json
    tz = pulsos._TZ_MADRID
    ahora_utc = (momento.replace(tzinfo=tz).astimezone(timezone.utc) if tz else datetime.now(timezone.utc))

    for slug, comp_nombre in pulsos.BARCA_LEAGUES[:3]:
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/teams/{pulsos.BARCA_TEAM_ID}/schedule"
        try:
            raw = fetch_fn(url)
        except Exception:
            continue
        for ev in raw.get("events") or []:
            comp = ((ev.get("competitions") or [{}])[0]) or {}
            estado = str(((comp.get("status") or {}).get("type") or {}).get("name") or "")
            if estado not in ("STATUS_FINAL", "STATUS_FULL_TIME"):
                continue
            raw_date = str(ev.get("date") or "").strip()
            try:
                dt_start_utc = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
                if dt_start_utc.tzinfo is None:
                    dt_start_utc = dt_start_utc.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            # Un partido dura ~2h; avisar si terminó entre 0h y 15h atrás
            dt_fin_est = dt_start_utc + timedelta(hours=2)
            horas_desde_fin = (ahora_utc - dt_fin_est).total_seconds() / 3600.0
            if not (0.0 <= horas_desde_fin <= 15.0):
                continue

            competitors = comp.get("competitors") or []
            marcador_barca = None
            marcador_rival = None
            rival = str(ev.get("shortName") or ev.get("name") or "rival")
            for c in competitors:
                team = c.get("team") or {}
                tid = str(c.get("id") or team.get("id") or "")
                sc_raw = c.get("score")
                sc_val = sc_raw.get("displayValue") if isinstance(sc_raw, dict) else sc_raw
                if tid == pulsos.BARCA_TEAM_ID:
                    marcador_barca = sc_val
                else:
                    rival = str(team.get("displayName") or team.get("name") or rival)
                    marcador_rival = sc_val

            eid = f"barca_post:{ev.get('id') or dt_start_utc.date().isoformat()}"
            if sin_spoilers:
                return {
                    "event_id": eid,
                    "trigger": True,
                    "tipo": "barca_post",
                    "titulo": f"Finalizó el partido del Barça vs {rival}",
                    "mensaje": f"El choque de {comp_nombre} ya ha terminado (modo sin spoilers activo). Dime cuando quieras saber el marcador.",
                    "urgente": False,
                    "necesita_postal": False,
                }
            if marcador_barca is not None and marcador_rival is not None:
                res_txt = f"FC Barcelona {marcador_barca} - {marcador_rival} {rival}"
            else:
                res_txt = str(ev.get("name") or f"FC Barcelona vs {rival}")
            return {
                "event_id": eid,
                "trigger": True,
                "tipo": "barca_post",
                "titulo": f"Final del Barça ({comp_nombre})",
                "mensaje": f"{res_txt}.",
                "urgente": False,
                "necesita_postal": False,
            }
    return None


# ---------------------------------------------------------------------------
# B3. Alertas de Precio Objetivo / Invalidación sobre `trading_tesis`
# ---------------------------------------------------------------------------

def _extraer_precio_num(texto: str) -> float | None:
    if not texto:
        return None
    m = _RE_NUMERO.search(str(texto))
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


def evaluar_precios_objetivo(conn: sqlite3.Connection, momento: datetime) -> dict[str, Any] | None:
    """Comprueba `trading_tesis` contra `markets_precio` para avisar en tiempo real."""
    has_tesis = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='trading_tesis'"
    ).fetchone()
    has_precios = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='markets_precio'"
    ).fetchone()
    if not (has_tesis and has_precios):
        return None

    precios = {
        str(r["instrumento"]).upper(): (r["precio"], r["moneda"])
        for r in conn.execute("SELECT instrumento, precio, moneda FROM markets_precio").fetchall()
    }
    # Mapear también tickers desde markets_instrumento
    has_inst = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='markets_instrumento'"
    ).fetchone()
    if has_inst:
        for r in conn.execute("SELECT instrumento, ticker FROM markets_instrumento").fetchall():
            inst = str(r["instrumento"]).upper()
            tk = str(r["ticker"] or "").upper()
            if inst in precios and tk and tk not in precios:
                precios[tk] = precios[inst]

    semana = momento.strftime("%Y-W%W")
    for row in conn.execute(
        "SELECT ticker, precio_objetivo, invalidacion FROM trading_tesis ORDER BY ticker ASC"
    ).fetchall():
        tk = str(row["ticker"]).upper()
        if tk not in precios:
            continue
        raw_p, mon = precios[tk]
        try:
            actual = float(Decimal(str(raw_p)))
        except Exception:
            continue

        obj = _extraer_precio_num(row["precio_objetivo"] or "")
        if obj is not None and obj > 0 and actual >= obj:
            return {
                "event_id": f"precio_obj:{tk}:{semana}",
                "trigger": True,
                "tipo": "precio_objetivo",
                "titulo": f"{tk} alcanzó tu precio objetivo ({actual:.2f} {mon})",
                "mensaje": f"Cotiza a {actual:.2f} {mon}, por encima de tu objetivo ({obj:.2f} {mon}).",
                "urgente": True,
                "necesita_postal": False,
            }

        inv_raw = str(row["invalidacion"] or "")
        inv = _extraer_precio_num(inv_raw)
        if inv is not None and inv > 0 and ("bajo" in inv_raw.lower() or "stop" in inv_raw.lower() or "<" in inv_raw or actual <= inv):
            if actual <= inv:
                return {
                    "event_id": f"precio_inv:{tk}:{semana}",
                    "trigger": True,
                    "tipo": "precio_objetivo",
                    "titulo": f"{tk} tocó tu nivel de vigilancia ({actual:.2f} {mon})",
                    "mensaje": f"Cotiza a {actual:.2f} {mon}, en o por debajo de tu invalidación ({inv:.2f} {mon}).",
                    "urgente": True,
                    "necesita_postal": False,
                }
    return None


# ---------------------------------------------------------------------------
# B4. Plan del Finde (viernes 13:00–16:00)
# ---------------------------------------------------------------------------

def evaluar_plan_finde(
    conn: sqlite3.Connection,
    momento: datetime,
    *,
    clima_payload: dict[str, Any] | None = None,
    partidos_barca: list[dict[str, Any]] | None = None,
    vault_root: Path | None = None,
) -> dict[str, Any] | None:
    """Viernes 13:00–16:00: resume clima del finde, partido del Barça y 1 lectura pendiente."""
    if momento.weekday() != 4 or not (13 <= momento.hour <= 16):
        return None

    sabado = (momento.date() + timedelta(days=1)).isoformat()
    domingo = (momento.date() + timedelta(days=2)).isoformat()
    partes: list[str] = []

    dias = (clima_payload or {}).get("dias") or []
    clima_finde = []
    for d in dias:
        f_d = d.get("fecha") if isinstance(d, dict) else getattr(d, "fecha", "")
        if f_d in (sabado, domingo):
            nom = "Sáb" if f_d == sabado else "Dom"
            tmax = round(float(d.get("t_max") if isinstance(d, dict) else getattr(d, "t_max", 0) or 0))
            desc = str(d.get("descripcion") if isinstance(d, dict) else getattr(d, "descripcion", "") or "")
            clima_finde.append(f"{nom} {tmax}° ({desc.lower()})")
    if clima_finde:
        partes.append("Tiempo: " + " · ".join(clima_finde))

    for p in partidos_barca or []:
        if p.get("fecha") in (sabado, domingo):
            partes.append(f"Barça: {p['titulo']} ({p['fecha'][8:10]} · {p['hora']}h)")
            break

    env_vr = (os.environ.get("VICTORIA_VAULT_ROOT") or "").strip()
    root = vault_root or (Path(env_vr) if env_vr else None)
    bandeja = (root / "Bandeja") if root else None
    try:
        has_ban = bool(bandeja and bandeja.is_dir())
    except OSError:
        has_ban = False
    if has_ban:
        pend = [p.stem for p in sorted(bandeja.glob("*.md")) if p.name.lower() != "para-leer.md"]
        if pend:
            partes.append(f"Lectura sugerida: {pend[0][:60]}")

    if not partes:
        return None
    semana = momento.strftime("%Y-W%W")
    return {
        "event_id": f"plan_finde:{semana}",
        "trigger": True,
        "tipo": "plan_finde",
        "titulo": "Plan rápido del fin de semana",
        "mensaje": " | ".join(partes),
        "urgente": False,
        "necesita_postal": False,
    }


# ---------------------------------------------------------------------------
# C1. Serendipia semanal (Telegram reciente -> búsqueda híbrida Obsidian/Raindrop)
# ---------------------------------------------------------------------------

def evaluar_serendipia(
    conn: sqlite3.Connection,
    momento: datetime,
    *,
    state_db_path: Path | None = None,
) -> dict[str, Any] | None:
    """Miércoles/jueves 17:00–20:30: conecta un tema reciente del chat con tu archivo antiguo."""
    if momento.weekday() not in (2, 3) or not (17 <= momento.hour <= 20):
        return None
    has_cerebro = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='cerebro_nota'"
    ).fetchone()
    if not has_cerebro:
        return None

    env_st = (os.environ.get("VICTORIA_HERMES_STATE_DB") or "").strip()
    ruta_st = state_db_path or (Path(env_st) if env_st else None)
    try:
        has_st = bool(ruta_st and ruta_st.is_file())
    except OSError:
        has_st = False
    if not has_st:
        return None

    corte = datetime.now(timezone.utc).timestamp() - 7 * 24 * 3600
    try:
        st = sqlite3.connect(f"file:{ruta_st}?mode=ro", uri=True, timeout=3)
        try:
            filas = st.execute(
                "SELECT m.content FROM messages m JOIN sessions s ON m.session_id = s.id "
                "WHERE m.role = 'user' AND m.timestamp >= ? AND (s.source = 'telegram' OR s.id LIKE '%telegram%') "
                "ORDER BY m.timestamp DESC LIMIT 15",
                (corte,),
            ).fetchall()
        finally:
            st.close()
    except Exception:
        return None

    if not filas:
        return None

    conteo: dict[str, int] = {}
    for r in filas:
        txt = re.sub(r"https?://\S+", " ", str(r[0] or "").lower())
        for tok in re.findall(r"[a-záéíóúñ0-9]{4,}", txt):
            if tok not in _STOPWORDS_ES:
                conteo[tok] = conteo.get(tok, 0) + 1
    if not conteo:
        return None

    top_terms = [k for k, _ in sorted(conteo.items(), key=lambda kv: (-kv[1], kv[0]))[:4]]
    consulta = " ".join(top_terms)

    try:
        from core import cerebro

        hits = cerebro.buscar_hibrido(conn, consulta, limite=6)
    except Exception:
        return None

    elegida = None
    for h in hits:
        carp = str(h.get("carpeta") or "").lower()
        if carp != "bandeja":
            elegida = h
            break
    if elegida is None and hits:
        elegida = hits[0]
    if not elegida:
        return None

    semana = momento.strftime("%Y-W%W")
    titulo_n = str(elegida.get("titulo") or elegida.get("ruta") or "nota")
    cita = f"[{elegida.get('vault', 'general')}:{elegida.get('ruta', '')}]"
    extracto = str(elegida.get("extracto") or elegida.get("resumen") or "").strip()[:140]
    return {
        "event_id": f"serendipia:{semana}",
        "trigger": True,
        "tipo": "serendipia",
        "titulo": f"Conexión con tu archivo ({top_terms[0]})",
        "mensaje": f"Esta semana tocaste '{', '.join(top_terms[:2])}'. Rescate de tu vault: «{titulo_n}» {cita}. {extracto}".strip(),
        "cita": cita,
        "urgente": False,
        "necesita_postal": False,
    }


# ---------------------------------------------------------------------------
# B1. Datos del Wrapped Mensual (0 tokens)
# ---------------------------------------------------------------------------

def _mes_anterior(mes_actual: str) -> str:
    anio, mes = int(mes_actual[:4]), int(mes_actual[5:7])
    if mes == 1:
        return f"{anio - 1}-12"
    return f"{anio}-{mes - 1:02d}"


def generar_datos_wrapped(
    conn: sqlite3.Connection,
    *,
    mes: str | None = None,
    hoy: date | None = None,
    state_db_path: Path | None = None,
) -> dict[str, Any]:
    """Consolida métricas reales del mes para el Wrapped Mensual Engraving."""
    ref = hoy or pulsos.ahora_madrid().date()
    if mes:
        mes_obj = mes
    elif ref.day <= 5:
        mes_obj = _mes_anterior(ref.strftime("%Y-%m"))
    else:
        mes_obj = ref.strftime("%Y-%m")
    mes_prev = _mes_anterior(mes_obj)

    def _existe(tabla: str) -> bool:
        return conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabla,)
        ).fetchone() is not None

    # 1. Finanzas (AvaricIA)
    fin = {
        "gasto_eur": 0.0,
        "gasto_prev_eur": 0.0,
        "delta_gasto_pct": None,
        "ingreso_eur": 0.0,
        "balance_eur": 0.0,
        "movimientos": 0,
        "top_categorias": [],
    }
    if _existe("finance_transaccion"):
        from modules.finance import service as fin_svc

        tot = (fin_svc.total_mes(conn, mes_obj).get("EUR") or {})
        tot_prev = (fin_svc.total_mes(conn, mes_prev).get("EUR") or {})
        gasto = round(int(tot.get("gastos", 0)) / 100.0, 2)
        gasto_prev = round(int(tot_prev.get("gastos", 0)) / 100.0, 2)
        ingreso = round(int(tot.get("ingresos", 0)) / 100.0, 2)
        fin["gasto_eur"] = gasto
        fin["gasto_prev_eur"] = gasto_prev
        fin["ingreso_eur"] = ingreso
        fin["balance_eur"] = round(ingreso - gasto, 2)
        if gasto_prev > 0:
            fin["delta_gasto_pct"] = round((gasto - gasto_prev) / gasto_prev * 100.0, 1)

        n_mov = conn.execute(
            "SELECT COUNT(*) FROM finance_transaccion WHERE deleted_at IS NULL AND substr(fecha, 1, 7) = ?",
            (mes_obj,),
        ).fetchone()
        fin["movimientos"] = int(n_mov[0] or 0) if n_mov else 0

        nombres_cat = {}
        if _existe("finance_categoria"):
            nombres_cat = {
                r["id"]: r["nombre"]
                for r in conn.execute("SELECT id, nombre FROM finance_categoria").fetchall()
            }
        cats = [g for g in fin_svc.gasto_por_categoria(conn, mes_obj) if g.moneda == "EUR"]
        cats.sort(key=lambda g: -g.total)
        fin["top_categorias"] = [
            {
                "nombre": nombres_cat.get(g.categoria_id, "Sin categoría") if g.categoria_id else "Sin categoría",
                "eur": round(g.total / 100.0, 2),
            }
            for g in cats[:4]
        ]

    # 2. Cartera y Trading
    cart = {
        "total_eur": None,
        "pnl_eur": None,
        "pnl_pct": None,
        "curva_mes": [],
        "var_mes_pct": None,
        "mejor_activo": None,
        "peor_activo": None,
        "scorecard_pct": None,
        "scorecard_eval": 0,
    }
    if _existe("markets_operacion"):
        from modules.markets import service as mkt_svc

        val_row = None
        if _existe("markets_valoracion"):
            val_row = conn.execute(
                "SELECT valor_total, coste_total FROM markets_valoracion ORDER BY fecha DESC LIMIT 1"
            ).fetchone()
        if val_row:
            tot_c = float(Decimal(str(val_row["valor_total"])))
            cost_c = float(Decimal(str(val_row["coste_total"])))
            cart["total_eur"] = round(tot_c, 2)
            cart["pnl_eur"] = round(tot_c - cost_c, 2)
            if cost_c:
                cart["pnl_pct"] = round((tot_c - cost_c) / cost_c * 100.0, 2)

        try:
            tipos, _ = mkt_svc.leer_tipos(conn)
            mapa = mkt_svc.mapeos(conn)
            evo = mkt_svc.serie_evolucion(conn, clases=("accion", "materia"), tipos=tipos, mapa=mapa)
            pts_mes = [
                pt for pt in (evo.get("puntos") or [])
                if str(pt.get("fecha") or "").startswith(mes_obj)
            ]
            if not pts_mes:
                pts_mes = list(evo.get("puntos") or [])[-30:]
            for pt in pts_mes:
                vs = str(pt.get("valor_eur") or "").strip()
                if vs:
                    cart["curva_mes"].append({"fecha": str(pt["fecha"]), "valor": round(float(Decimal(vs)), 2)})
            if len(cart["curva_mes"]) >= 2 and cart["curva_mes"][0]["valor"]:
                v0 = cart["curva_mes"][0]["valor"]
                v1 = cart["curva_mes"][-1]["valor"]
                cart["var_mes_pct"] = round((v1 - v0) / v0 * 100.0, 1)
        except Exception:
            pass

        if _existe("markets_precio_historial"):
            movs_act = []
            for r in conn.execute(
                "SELECT instrumento, MIN(fecha) AS f0, MAX(fecha) AS f1 "
                "FROM markets_precio_historial WHERE substr(fecha, 1, 7) = ? GROUP BY instrumento",
                (mes_obj,),
            ).fetchall():
                inst = str(r["instrumento"])
                p0 = conn.execute(
                    "SELECT precio FROM markets_precio_historial WHERE instrumento=? AND fecha=?",
                    (inst, r["f0"]),
                ).fetchone()
                p1 = conn.execute(
                    "SELECT precio FROM markets_precio_historial WHERE instrumento=? AND fecha=?",
                    (inst, r["f1"]),
                ).fetchone()
                if p0 and p1:
                    try:
                        v0, v1 = float(Decimal(str(p0[0]))), float(Decimal(str(p1[0])))
                        if v0 > 0:
                            movs_act.append({"ticker": inst, "var_pct": round((v1 - v0) / v0 * 100.0, 1)})
                    except Exception:
                        pass
            if movs_act:
                movs_act.sort(key=lambda x: x["var_pct"], reverse=True)
                cart["mejor_activo"] = movs_act[0]
                cart["peor_activo"] = movs_act[-1]

    if _existe("trading_consejo"):
        from modules.trading import service as trd_svc

        sc = trd_svc.scorecard_consejo(conn)
        cart["scorecard_pct"] = sc.get("tasa_acierto_pct")
        cart["scorecard_eval"] = int(sc.get("evaluados") or 0)

    # 3. Cerebro y conversación
    cer = {"notas_total": 0, "notas_mes": 0, "mensajes_usuario": 0}
    if _existe("cerebro_nota"):
        r_tot = conn.execute("SELECT COUNT(*) FROM cerebro_nota").fetchone()
        cer["notas_total"] = int(r_tot[0] or 0) if r_tot else 0
        r_mes = conn.execute(
            "SELECT COUNT(*) FROM cerebro_nota WHERE substr(indexado_en, 1, 7) = ?", (mes_obj,)
        ).fetchone()
        cer["notas_mes"] = int(r_mes[0] or 0) if r_mes else 0

    env_st = (os.environ.get("VICTORIA_HERMES_STATE_DB") or "").strip()
    ruta_st = state_db_path or (Path(env_st) if env_st else None)
    try:
        has_st = bool(ruta_st and ruta_st.is_file())
    except OSError:
        has_st = False
    if has_st:
        try:
            anio, m_num = int(mes_obj[:4]), int(mes_obj[5:7])
            ini_ep = datetime(anio, m_num, 1, tzinfo=timezone.utc).timestamp()
            fin_ep = (datetime(anio + 1, 1, 1, tzinfo=timezone.utc) if m_num == 12 else datetime(anio, m_num + 1, 1, tzinfo=timezone.utc)).timestamp()
            st = sqlite3.connect(f"file:{ruta_st}?mode=ro", uri=True, timeout=3)
            try:
                r_msg = st.execute(
                    "SELECT COUNT(*) FROM messages m JOIN sessions s ON m.session_id = s.id "
                    "WHERE m.role='user' AND m.timestamp >= ? AND m.timestamp < ? AND (s.source='telegram' OR s.id LIKE '%telegram%')",
                    (ini_ep, fin_ep),
                ).fetchone()
                cer["mensajes_usuario"] = int(r_msg[0] or 0) if r_msg else 0
            finally:
                st.close()
        except Exception:
            pass

    return {
        "mes": mes_obj,
        "finanzas": fin,
        "cartera": cart,
        "cerebro": cer,
    }


# ---------------------------------------------------------------------------
# A2. Cola de Encargos Nocturnos (03:30 sin ruido nocturno)
# ---------------------------------------------------------------------------

def encolar_encargo(conn: sqlite3.Connection, titulo: str, prompt: str, *, ahora: datetime | None = None) -> int:
    asegurar_tablas_v2(conn)
    mom = pulsos.ahora_madrid(ahora)
    cur = conn.execute(
        "INSERT INTO proactivo_encargo_nocturno (titulo, prompt, estado, creado_en) VALUES (?, ?, 'pendiente', ?)",
        (titulo.strip()[:120], prompt.strip(), mom.strftime("%Y-%m-%dT%H:%M:%S")),
    )
    conn.commit()
    return int(cur.lastrowid)


def listar_encargos(conn: sqlite3.Connection, estado: str | None = None) -> list[dict[str, Any]]:
    asegurar_tablas_v2(conn)
    if estado:
        filas = conn.execute(
            "SELECT * FROM proactivo_encargo_nocturno WHERE estado = ? ORDER BY id ASC",
            (estado,),
        ).fetchall()
    else:
        filas = conn.execute("SELECT * FROM proactivo_encargo_nocturno ORDER BY id DESC LIMIT 20").fetchall()
    return [dict(f) for f in filas]


def completar_encargo(
    conn: sqlite3.Connection,
    encargo_id: int,
    *,
    ruta_nota: str = "",
    resumen: str = "",
    error: str = "",
    ahora: datetime | None = None,
) -> bool:
    asegurar_tablas_v2(conn)
    mom = pulsos.ahora_madrid(ahora)
    estado = "error" if error else "listo"
    cur = conn.execute(
        "UPDATE proactivo_encargo_nocturno "
        "SET estado = ?, ejecutado_en = ?, ruta_nota = ?, resumen = ?, error = ? "
        "WHERE id = ?",
        (estado, mom.strftime("%Y-%m-%dT%H:%M:%S"), ruta_nota.strip(), resumen.strip(), error.strip(), encargo_id),
    )
    conn.commit()
    return cur.rowcount > 0


def check_encargos_estable(conn: sqlite3.Connection) -> dict[str, Any]:
    """Salida estable para el cron nocturno 03:30 (`monitor_script`)."""
    asegurar_tablas_v2(conn)
    pendientes = conn.execute(
        "SELECT id, titulo, prompt, creado_en FROM proactivo_encargo_nocturno "
        "WHERE estado = 'pendiente' ORDER BY id ASC LIMIT 2"
    ).fetchall()
    if pendientes:
        items = [dict(r) for r in pendientes]
        ids_s = "-".join(str(x["id"]) for x in items)
        return {"event_id": f"encargos:{ids_s}", "trigger": True, "encargos": items}

    ultimo = conn.execute(
        "SELECT id FROM proactivo_encargo_nocturno WHERE estado != 'pendiente' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if ultimo:
        return {"event_id": f"encargos-done:{ultimo['id']}", "trigger": False}
    return {"event_id": "encargos-idle", "trigger": False}


def siguiente_encargo_listo_sin_avisar(conn: sqlite3.Connection, *, marcar_avisado: bool = True) -> dict[str, Any] | None:
    """Devuelve el último encargo terminado de noche pendiente de avisar por la mañana."""
    asegurar_tablas_v2(conn)
    fila = conn.execute(
        "SELECT id, titulo, ruta_nota, resumen FROM proactivo_encargo_nocturno "
        "WHERE estado = 'listo' AND avisado = 0 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if not fila:
        return None
    if marcar_avisado:
        conn.execute("UPDATE proactivo_encargo_nocturno SET avisado = 1 WHERE id = ?", (fila["id"],))
        conn.commit()
    return {
        "event_id": f"encargo_listo:{fila['id']}",
        "trigger": True,
        "tipo": "encargo_listo",
        "titulo": f"Encargo nocturno listo: {fila['titulo']}",
        "mensaje": f"{fila['resumen'] or 'Resumen preparado.'} Guardado en: {fila['ruta_nota'] or 'Bandeja/'}".strip(),
        "urgente": True,
        "necesita_postal": False,
    }
