"""Motor determinista de Pulsos Proactivos para VictorIA (0 tokens en reposo).

Evalúa cuatro fuentes locales/ligeras sin llamadas a LLM:
  1. Fechas señaladas y postales (Navidad, Año Nuevo, Reyes, Semana Santa,
     Feria de Abril de Sevilla y cumpleaños locales en `data/fechas_especiales.yaml`).
  2. Días de partido del FC Barcelona (ESPN JSON público sin API key, caché 12 h).
  3. Cuidado meteorológico intradía (lluvia fuerte, tormenta o rachas en 2–4 h).
  4. Iniciativa por silencio (lee `state.db` de Hermes en modo solo-lectura).

Guardrails:
  - Horario de silencio: 22:00–08:45 (Europe/Madrid).
  - Cupo diario: máx. 1 pulso espontáneo/día (tope absoluto 2/día si coincide
    fecha especial/partido con alerta meteorológica fuerte).
  - Deduplicación persistente en `proactivo_pulso_log`.
  - Modo `--stable` para `monitor_script` de Hermes: en reposo devuelve siempre
    el mismo JSON canónico (último `event_id` emitido) → hash idéntico → 0 tokens.
"""

from __future__ import annotations

import json
import os
import sqlite3
import urllib.error
import urllib.request
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import yaml

try:
    from zoneinfo import ZoneInfo

    _TZ_MADRID = ZoneInfo("Europe/Madrid")
except Exception:  # pragma: no cover - fallback sin tzdata
    _TZ_MADRID = None


TABLAS = [
    """
    CREATE TABLE IF NOT EXISTS proactivo_pulso_log (
        event_id   TEXT PRIMARY KEY,
        tipo       TEXT NOT NULL,
        dia        TEXT NOT NULL,
        enviado_en TEXT NOT NULL,
        resumen    TEXT NOT NULL DEFAULT '',
        payload    TEXT NOT NULL DEFAULT '{}'
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS proactivo_cache (
        clave       TEXT PRIMARY KEY,
        obtenido_en TEXT NOT NULL,
        payload     TEXT NOT NULL
    );
    """,
]

# Guardrails por defecto
SILENCIO_INICIO = time(22, 0)
SILENCIO_FIN = time(8, 45)
CUPO_DIARIO_NORMAL = 1
CUPO_DIARIO_MAXIMO = 2

# Umbrales meteorológicos intradía (próximas 4 horas)
VENTANA_LLUVIA_HORAS = 4
UMBRAL_PROB_LLUVIA_FUERTE = 70
UMBRAL_MM_HORA_FUERTE = 1.5
UMBRAL_MM_VENTANA_FUERTE = 4.0
UMBRAL_RACHA_FUERTE_KMH = 50.0

# Silencio en Telegram
UMBRAL_SILENCIO_HORAS = 48
COOLDOWN_SILENCIO_DIAS = 4

# Overrides verificados de Feria de Abril de Sevilla (lunes del Pescaíto / Alumbrado)
FERIA_SEVILLA_OVERRIDES: dict[int, str] = {
    2026: "2026-04-20",
    2027: "2027-04-12",
}

# FC Barcelona (ESPN public API, sin clave)
BARCA_TEAM_ID = "83"
BARCA_LEAGUES: tuple[tuple[str, str], ...] = (
    ("esp.1", "La Liga"),
    ("uefa.champions", "Champions League"),
    ("esp.copa_del_rey", "Copa del Rey"),
    ("esp.super_cup", "Supercopa"),
)
BARCA_CACHE_CLAVE = "barca_fixtures_v1"
BARCA_TTL_HORAS = 12


def ahora_madrid(ahora: datetime | None = None) -> datetime:
    """Devuelve datetime naive en hora local Europe/Madrid."""
    if ahora is not None:
        if ahora.tzinfo is not None and _TZ_MADRID is not None:
            return ahora.astimezone(_TZ_MADRID).replace(tzinfo=None)
        return ahora.replace(tzinfo=None)
    if _TZ_MADRID is not None:
        return datetime.now(_TZ_MADRID).replace(tzinfo=None)
    utc = datetime.now(timezone.utc).replace(tzinfo=None)
    y = utc.year
    mar31 = datetime(y, 3, 31, 1, 0)
    dst_start = mar31 - timedelta(days=(mar31.weekday() + 1) % 7)
    oct31 = datetime(y, 10, 31, 1, 0)
    dst_end = oct31 - timedelta(days=(oct31.weekday() + 1) % 7)
    offset = 2 if dst_start <= utc < dst_end else 1
    return utc + timedelta(hours=offset)


def en_horario_silencio(momento: datetime) -> bool:
    """True entre 22:00 y 08:45 (nunca interrumpir de noche ni pisar el brief de las 08:00)."""
    t = momento.time()
    return t >= SILENCIO_INICIO or t < SILENCIO_FIN


def _aplicar_tablas(conn: sqlite3.Connection) -> None:
    for ddl in TABLAS:
        conn.execute(ddl)
    conn.commit()


def asegurar_tablas(conn: sqlite3.Connection) -> None:
    """Crea tablas de pulsos si faltan (una sola vez por base en disco)."""
    from core import db

    db.asegurar_una_vez(conn, "pulsos_v1", _aplicar_tablas)


def domingo_pascua(anio: int) -> date:
    """Calcula el Domingo de Resurrección gregoriano (algoritmo Meeus/Jones/Butcher)."""
    a = anio % 19
    b = anio // 100
    c = anio % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(anio, mes, dia)


_FECHAS_YAML_CACHE: dict[str, tuple[int, int, dict[str, Any]]] = {}


def _cargar_config_fechas(config_path: Path | None = None) -> dict[str, Any]:
    """Lee `data/fechas_especiales.yaml` (o `VICTORIA_FECHAS_PATH`) con caché por mtime."""
    rutas: list[Path] = []
    if config_path is not None:
        rutas.append(Path(config_path))
    else:
        env_p = (os.environ.get("VICTORIA_FECHAS_PATH") or "").strip()
        if env_p:
            rutas.append(Path(env_p))
        raiz = Path(__file__).resolve().parent.parent
        rutas.append(raiz / "data" / "fechas_especiales.yaml")

    for ruta in rutas:
        try:
            st = ruta.stat()
        except OSError:
            continue
        if not ruta.is_file():
            continue
        clave = str(ruta)
        prev = _FECHAS_YAML_CACHE.get(clave)
        if prev is not None and prev[0] == st.st_mtime_ns and prev[1] == st.st_size:
            return prev[2]
        try:
            data = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
            if isinstance(data, dict):
                _FECHAS_YAML_CACHE[clave] = (st.st_mtime_ns, st.st_size, data)
                return data
        except Exception:
            continue
    return {}


def fechas_especiales_del_anio(anio: int, config_path: Path | None = None) -> list[dict[str, Any]]:
    """Devuelve las fechas especiales del año (fijas + Semana Santa + Feria + privadas)."""
    cfg = _cargar_config_fechas(config_path)
    salida: list[dict[str, Any]] = []

    def _add(fecha: date, clave: str, titulo: str, tema: str, mensaje: str, prioridad: int = 10) -> None:
        salida.append({
            "fecha": fecha.isoformat(),
            "id": f"fecha:{clave}:{fecha.isoformat()}",
            "clave": clave,
            "titulo": titulo,
            "tema": tema,
            "mensaje": mensaje,
            "prioridad": prioridad,
        })

    # 1. Festividades fijas españolas
    _add(
        date(anio, 12, 24), "nochebuena", "Feliz Nochebuena", "navidad",
        "Que disfrutes una nochebuena tranquila con los tuyos. Hoy desconecta del código y brinda.",
        prioridad=10,
    )
    _add(
        date(anio, 12, 25), "navidad", "Feliz Navidad", "navidad",
        "¡Feliz Navidad! Que pases un gran día en familia y descanses a gusto.",
        prioridad=10,
    )
    _add(
        date(anio, 12, 31), "nochevieja", "Feliz Nochevieja", "ano_nuevo",
        "Último día del año. Disfruta la cena, las uvas y despide el año por todo lo alto.",
        prioridad=10,
    )
    _add(
        date(anio, 1, 1), "ano_nuevo", "Feliz Año Nuevo", "ano_nuevo",
        f"¡Feliz {anio}! Nuevo año, nuevos retos y buenos proyectos por delante.",
        prioridad=10,
    )
    _add(
        date(anio, 1, 6), "reyes", "Feliz Día de Reyes", "reyes",
        "¡Felices Reyes! Que no falte el roscón ni alguna sorpresa buena hoy.",
        prioridad=10,
    )

    # 2. Semana Santa (cálculo astronómico exacto)
    pascua = domingo_pascua(anio)
    _add(
        pascua - timedelta(days=7), "domingo_ramos", "Domingo de Ramos", "semana_santa",
        "Arranca la Semana Santa en Sevilla. Que disfrutes del ambiente y las primeras salidas.",
        prioridad=20,
    )
    _add(
        pascua - timedelta(days=3), "jueves_santo", "Jueves Santo", "semana_santa",
        "Jueves Santo y Madrugá por delante. ¡Que tengas muy buena estación y noche en Sevilla!",
        prioridad=20,
    )
    _add(
        pascua - timedelta(days=2), "viernes_santo", "Viernes Santo", "semana_santa",
        "Viernes Santo tranquilo en casa o viendo cofradías. Disfruta el día.",
        prioridad=25,
    )

    # 3. Feria de Abril de Sevilla (override oficial o cálculo 2 semanas post-Pascua)
    feria_overrides = dict(FERIA_SEVILLA_OVERRIDES)
    cfg_over = (cfg.get("overrides") or {}).get("feria_sevilla") or {}
    if isinstance(cfg_over, dict):
        for k, v in cfg_over.items():
            try:
                feria_overrides[int(k)] = str(v).strip()
            except (TypeError, ValueError):
                continue

    if anio in feria_overrides:
        try:
            lunes_alumb = date.fromisoformat(feria_overrides[anio])
        except ValueError:
            lunes_alumb = pascua + timedelta(days=15)
    else:
        # Tradición: 2 semanas tras Semana Santa (lunes noche del Pescaíto)
        lunes_alumb = pascua + timedelta(days=15)

    _add(
        lunes_alumb, "feria_pescaito", "Noche del Pescaíto y Alumbrado", "feria",
        "¡Esta noche se enciende la portada de la Feria de Sevilla! Prepara buen zapato y mejor compañía.",
        prioridad=15,
    )
    _add(
        lunes_alumb + timedelta(days=1), "feria_inicio", "Arranca la Feria de Abril", "feria",
        "¡Feliz Feria de Abril! A disfrutar el Real, el rebujito y los días de Sevilla.",
        prioridad=18,
    )

    # 4. Cumpleaños privados (desde data/fechas_especiales.yaml — gitignored)
    for item in cfg.get("cumpleanos") or []:
        if not isinstance(item, dict):
            continue
        nombre = str(item.get("nombre") or "").strip()
        raw_f = str(item.get("fecha") or "").strip()
        if not nombre or len(raw_f) != 5 or "-" not in raw_f:
            continue
        try:
            mes, dia = int(raw_f[:2]), int(raw_f[3:5])
            f_cumple = date(anio, mes, dia)
        except ValueError:
            continue
        nota = str(item.get("nota") or "").strip()
        if item.get("propio"):
            titulo = f"¡Feliz cumpleaños, {nombre}!"
            mensaje = nota or "Un año más y con un proyecto enorme entre manos. ¡Disfruta tu día al máximo!"
        else:
            titulo = f"Cumpleaños de {nombre}"
            mensaje = nota or f"Hoy es el cumpleaños de {nombre}. No te olvides de felicitarle con cariño."
        _add(f_cumple, f"cumple-{nombre.lower().replace(' ', '-')}", titulo, "cumpleanos", mensaje, prioridad=5)

    # 5. Fechas custom
    for item in cfg.get("custom") or []:
        if not isinstance(item, dict):
            continue
        raw_f = str(item.get("fecha") or "").strip()
        titulo = str(item.get("titulo") or "").strip()
        if not raw_f or not titulo:
            continue
        try:
            if len(raw_f) == 5 and "-" in raw_f:
                f_custom = date(anio, int(raw_f[:2]), int(raw_f[3:5]))
            elif len(raw_f) == 10:
                f_custom = date.fromisoformat(raw_f)
                if f_custom.year != anio:
                    continue
            else:
                continue
        except ValueError:
            continue
        clave = str(item.get("id") or titulo.lower().replace(" ", "-")[:24]).strip()
        tema = str(item.get("tema") or "cumpleanos").strip()
        mensaje = str(item.get("mensaje") or titulo).strip()
        _add(f_custom, f"custom-{clave}", titulo, tema, mensaje, prioridad=12)

    salida.sort(key=lambda x: (x["fecha"], x["prioridad"], x["clave"]))
    return salida


def fecha_especial_hoy(hoy: date, config_path: Path | None = None) -> dict[str, Any] | None:
    """Devuelve la fecha especial más prioritaria de `hoy`, o None."""
    hoy_iso = hoy.isoformat()
    matches = [f for f in fechas_especiales_del_anio(hoy.year, config_path=config_path) if f["fecha"] == hoy_iso]
    if not matches:
        return None
    matches.sort(key=lambda x: x["prioridad"])
    return matches[0]


# ---------------------------------------------------------------------------
# FC Barcelona (ESPN public API + caché SQLite 12 h)
# ---------------------------------------------------------------------------

def _fetch_json_default(url: str, timeout: float = 8.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 VictorIA/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _parsear_partido_espn(ev: dict[str, Any], competicion: str) -> dict[str, Any] | None:
    raw_date = str(ev.get("date") or "").strip()
    if not raw_date:
        return None
    try:
        dt_utc = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
        if dt_utc.tzinfo is None:
            dt_utc = dt_utc.replace(tzinfo=timezone.utc)
        dt_local = dt_utc.astimezone(_TZ_MADRID).replace(tzinfo=None) if _TZ_MADRID else (dt_utc + timedelta(hours=1)).replace(tzinfo=None)
    except ValueError:
        return None

    comp = ((ev.get("competitions") or [{}])[0]) or {}
    estado = str(((comp.get("status") or {}).get("type") or {}).get("name") or "")
    if estado in ("STATUS_FINAL", "STATUS_FULL_TIME", "STATUS_CANCELED", "STATUS_POSTPONED"):
        return None

    venue = str(((comp.get("venue") or {}).get("fullName")) or "").strip()
    nombre = str(ev.get("name") or "").strip()
    rival = nombre
    localia = ""

    competitors = comp.get("competitors") or []
    for c in competitors:
        team = c.get("team") or {}
        tid = str(c.get("id") or team.get("id") or "")
        tname = str(team.get("displayName") or team.get("name") or "").strip()
        if tid == BARCA_TEAM_ID:
            localia = "casa" if str(c.get("homeAway") or "").lower() == "home" else "fuera"
        elif tname:
            rival = tname

    if rival == nombre and " at " in nombre:
        izq, der = nombre.split(" at ", 1)
        if "barcelona" in izq.lower():
            rival = der.strip()
            localia = localia or "fuera"
        else:
            rival = izq.strip()
            localia = localia or "casa"

    titulo = f"FC Barcelona vs {rival}" if localia == "casa" else f"{rival} vs FC Barcelona"
    return {
        "id": str(ev.get("id") or f"{dt_local.date().isoformat()}-{rival}"),
        "fecha": dt_local.date().isoformat(),
        "hora": dt_local.strftime("%H:%M"),
        "inicio_local": dt_local.strftime("%Y-%m-%dT%H:%M:%S"),
        "titulo": titulo,
        "rival": rival,
        "localia": localia,
        "competicion": competicion,
        "estadio": venue,
        "estado": estado,
    }


def obtener_partidos_barca(
    conn: sqlite3.Connection,
    *,
    fetcher: Callable[[str], dict[str, Any]] | None = None,
    ahora: datetime | None = None,
    ttl_horas: int = BARCA_TTL_HORAS,
) -> list[dict[str, Any]]:
    """Devuelve próximos partidos del FC Barcelona con caché SQLite (12 h)."""
    asegurar_tablas(conn)
    now_utc = datetime.now(timezone.utc)
    fila = conn.execute(
        "SELECT obtenido_en, payload FROM proactivo_cache WHERE clave = ?",
        (BARCA_CACHE_CLAVE,),
    ).fetchone()
    if fila and fetcher is None:
        try:
            obtenido = datetime.fromisoformat(fila["obtenido_en"])
            if obtenido.tzinfo is None:
                obtenido = obtenido.replace(tzinfo=timezone.utc)
            if now_utc - obtenido < timedelta(hours=ttl_horas):
                datos = json.loads(fila["payload"])
                if isinstance(datos, list):
                    return datos
        except Exception:
            pass

    fetch_fn = fetcher or _fetch_json_default
    partidos_map: dict[str, dict[str, Any]] = {}
    alguno_ok = False
    for slug, nombre_comp in BARCA_LEAGUES:
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/teams/{BARCA_TEAM_ID}/schedule?fixture=true"
        try:
            raw = fetch_fn(url)
            alguno_ok = True
        except Exception:
            continue
        for ev in raw.get("events") or []:
            parsed = _parsear_partido_espn(ev, nombre_comp)
            if parsed:
                partidos_map[parsed["id"]] = parsed

    if not alguno_ok and fila:
        try:
            datos = json.loads(fila["payload"])
            if isinstance(datos, list):
                return datos
        except Exception:
            pass

    partidos = sorted(partidos_map.values(), key=lambda p: p["inicio_local"])
    if alguno_ok:
        conn.execute(
            "INSERT INTO proactivo_cache (clave, obtenido_en, payload) VALUES (?, ?, ?) "
            "ON CONFLICT(clave) DO UPDATE SET obtenido_en=excluded.obtenido_en, payload=excluded.payload",
            (BARCA_CACHE_CLAVE, now_utc.isoformat(), json.dumps(partidos, ensure_ascii=False)),
        )
        conn.commit()
    return partidos


# ---------------------------------------------------------------------------
# Cuidado meteorológico intradía
# ---------------------------------------------------------------------------

def evaluar_clima_cuidado(clima_payload: dict[str, Any] | None, momento: datetime) -> dict[str, Any] | None:
    """Detecta lluvia intensa, tormenta o rachas fuertes en las próximas 2–4 horas."""
    if not isinstance(clima_payload, dict):
        return None
    dias = clima_payload.get("dias") or []
    if not dias:
        return None
    hoy_iso = momento.date().isoformat()
    dia_hoy = None
    for d in dias:
        fecha_d = d.get("fecha") if isinstance(d, dict) else getattr(d, "fecha", None)
        if fecha_d == hoy_iso:
            dia_hoy = d
            break
    if dia_hoy is None:
        return None

    horas = dia_hoy.get("horas") if isinstance(dia_hoy, dict) else getattr(dia_hoy, "horas", ())
    if not horas:
        return None

    h_ini = momento.hour
    h_fin = min(23, h_ini + VENTANA_LLUVIA_HORAS)
    ventana = []
    for h in horas:
        hh = h.get("hora") if isinstance(h, dict) else getattr(h, "hora", None)
        if hh is not None and h_ini <= int(hh) <= h_fin:
            ventana.append(h)
    if not ventana:
        return None

    def _g(obj: Any, key: str, default=None):
        return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)

    mm_total = 0.0
    max_prob = 0
    max_mm = 0.0
    max_racha = 0.0
    hora_pico = None
    hay_tormenta = False
    desc_pico = ""

    for h in ventana:
        prob = int(_g(h, "prob_lluvia", 0) or 0)
        mm = float(_g(h, "lluvia_mm", 0.0) or 0.0)
        racha = float(_g(h, "racha_kmh", 0.0) or 0.0)
        desc = str(_g(h, "descripcion", "") or "")
        hh = int(_g(h, "hora", 0) or 0)

        mm_total += mm
        if prob > max_prob:
            max_prob = prob
        if mm > max_mm:
            max_mm = mm
            hora_pico = hh
            desc_pico = desc
        if "tormenta" in desc.lower():
            hay_tormenta = True
            if hora_pico is None:
                hora_pico = hh
                desc_pico = desc
        if racha > max_racha:
            max_racha = racha
            if hora_pico is None and racha >= UMBRAL_RACHA_FUERTE_KMH:
                hora_pico = hh

    bloque = "manana" if momento.hour < 14 else "tarde"
    lugar = str(clima_payload.get("lugar") or os.environ.get("VICTORIA_WEATHER_CITY") or "tu ciudad")

    if hay_tormenta:
        return {
            "id": f"clima:tormenta:{hoy_iso}:{bloque}",
            "tipo": "clima_cuidado",
            "severidad": "alta",
            "urgente": True,
            "titulo": f"Tormenta prevista en {lugar}",
            "detalle": f"Se espera {desc_pico.lower() or 'tormenta'} hacia las {hora_pico:02d}:00 (~{mm_total:.1f} mm en las próximas horas). Si sales, lleva paraguas y ten precaución.",
            "hora_pico": f"{hora_pico:02d}:00" if hora_pico is not None else "",
            "mm_ventana": round(mm_total, 1),
            "prob_lluvia": max_prob,
            "racha_kmh": round(max_racha, 1),
        }

    lluvia_fuerte = max_prob >= UMBRAL_PROB_LLUVIA_FUERTE and (
        max_mm >= UMBRAL_MM_HORA_FUERTE or mm_total >= UMBRAL_MM_VENTANA_FUERTE
    )
    if lluvia_fuerte:
        return {
            "id": f"clima:lluvia:{hoy_iso}:{bloque}",
            "tipo": "clima_cuidado",
            "severidad": "alta" if mm_total >= 6.0 else "media",
            "urgente": True,
            "titulo": f"Lluvia fuerte en {lugar} (~{mm_total:.1f} mm)",
            "detalle": f"Probabilidad {max_prob}% con pico hacia las {hora_pico:02d}:00 ({max_mm:.1f} mm/h). Coge paraguas si vas a salir luego.",
            "hora_pico": f"{hora_pico:02d}:00" if hora_pico is not None else "",
            "mm_ventana": round(mm_total, 1),
            "prob_lluvia": max_prob,
            "racha_kmh": round(max_racha, 1),
        }

    if max_racha >= UMBRAL_RACHA_FUERTE_KMH:
        return {
            "id": f"clima:viento:{hoy_iso}:{bloque}",
            "tipo": "clima_cuidado",
            "severidad": "media",
            "urgente": True,
            "titulo": f"Rachas fuertes en {lugar} ({max_racha:.0f} km/h)",
            "detalle": f"Viento con rachas de hasta {max_racha:.0f} km/h en las próximas horas. Ojo al salir.",
            "hora_pico": f"{hora_pico:02d}:00" if hora_pico is not None else "",
            "mm_ventana": round(mm_total, 1),
            "prob_lluvia": max_prob,
            "racha_kmh": round(max_racha, 1),
        }

    return None


# ---------------------------------------------------------------------------
# Iniciativa por silencio (lectura read-only de Hermes state.db + contexto)
# ---------------------------------------------------------------------------

def ultimo_mensaje_usuario_ts(state_db_path: Path | None) -> float | None:
    """Devuelve el epoch Unix del último mensaje `user` en Telegram en `state.db`."""
    env_st = (os.environ.get("VICTORIA_HERMES_STATE_DB") or "").strip()
    ruta = state_db_path or (Path(env_st) if env_st else None)
    if ruta is None:
        return None
    try:
        is_f = ruta.is_file()
    except OSError:
        return None
    if not is_f:
        return None
    try:
        conn = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True, timeout=3)
        try:
            fila = conn.execute(
                "SELECT MAX(m.timestamp) FROM messages m "
                "JOIN sessions s ON m.session_id = s.id "
                "WHERE m.role = 'user' AND (s.source = 'telegram' OR s.id LIKE '%telegram%')"
            ).fetchone()
            val = fila[0] if fila else None
            return float(val) if val is not None else None
        finally:
            conn.close()
    except Exception:
        return None


def _gancho_contextual(vault_root: Path | None) -> dict[str, str]:
    """Extrae 1 gancho real de `CONTEXTO_ACTIVO.md` o `Bandeja/` (sin LLM)."""
    env_vr = (os.environ.get("VICTORIA_VAULT_ROOT") or "").strip()
    root = vault_root or (Path(env_vr) if env_vr else None)
    try:
        es_dir = bool(root and root.is_dir())
    except OSError:
        es_dir = False
    if es_dir:
        ctx = root / "CONTEXTO_ACTIVO.md"
        if ctx.is_file():
            try:
                lineas = [
                    ln.strip(" -*\t")
                    for ln in ctx.read_text(encoding="utf-8", errors="replace").splitlines()
                    if ln.strip().startswith(("-", "*", "1.", "2.", "3.")) and len(ln.strip()) > 12
                ]
                if lineas:
                    return {
                        "fuente": "CONTEXTO_ACTIVO.md",
                        "gancho": lineas[0][:140],
                    }
            except Exception:
                pass
        bandeja = root / "Bandeja"
        if bandeja.is_dir():
            notas = [p.stem for p in sorted(bandeja.glob("*.md")) if p.name.lower() != "para-leer.md"]
            if notas:
                return {
                    "fuente": "Bandeja",
                    "gancho": f"Tienes pendiente de revisar: {notas[0][:100]}",
                }
    return {
        "fuente": "saludo",
        "gancho": "Saludo cercano breve para ver qué tal lleva la semana.",
    }


# ---------------------------------------------------------------------------
# Registro, cupos y evaluación principal
# ---------------------------------------------------------------------------

def _ultimo_registro(conn: sqlite3.Connection) -> tuple[str, dict[str, Any]]:
    fila = conn.execute(
        "SELECT event_id, payload FROM proactivo_pulso_log ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    if not fila:
        return "baseline", {"event_id": "baseline", "trigger": False}
    try:
        payload = json.loads(fila["payload"] or "{}")
        if isinstance(payload, dict) and payload.get("event_id"):
            return str(fila["event_id"]), payload
    except Exception:
        pass
    return str(fila["event_id"]), {"event_id": str(fila["event_id"]), "trigger": False}


def _ultimo_event_id(conn: sqlite3.Connection) -> str:
    return _ultimo_registro(conn)[0]


def _ya_emitido(conn: sqlite3.Connection, event_id: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM proactivo_pulso_log WHERE event_id = ?", (event_id,)
        ).fetchone()
        is not None
    )


def _emitidos_hoy(conn: sqlite3.Connection, dia_iso: str) -> int:
    fila = conn.execute(
        "SELECT COUNT(*) AS n FROM proactivo_pulso_log WHERE dia = ?", (dia_iso,)
    ).fetchone()
    return int(fila["n"] or 0) if fila else 0


def _ultimo_silencio_dia(conn: sqlite3.Connection) -> date | None:
    fila = conn.execute(
        "SELECT dia FROM proactivo_pulso_log WHERE tipo = 'silencio_checkin' ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    if not fila:
        return None
    try:
        return date.fromisoformat(str(fila["dia"]))
    except ValueError:
        return None


def _registrar_pulso(
    conn: sqlite3.Connection,
    event_id: str,
    tipo: str,
    dia_iso: str,
    ahora: datetime,
    resumen: str,
    payload: dict[str, Any],
) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO proactivo_pulso_log (event_id, tipo, dia, enviado_en, resumen, payload) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            event_id,
            tipo,
            dia_iso,
            ahora.strftime("%Y-%m-%dT%H:%M:%S"),
            resumen[:240],
            json.dumps(payload, ensure_ascii=False),
        ),
    )
    conn.commit()


def _respuesta_estable(last_id: str) -> dict[str, Any]:
    """Salida canónica idéntica en reposo para que `monitor_script` no despierte al LLM."""
    return {"event_id": last_id, "trigger": False}


def evaluar_pulso_estable(conn: sqlite3.Connection, **kwargs: Any) -> dict[str, Any]:
    """Como `evaluar_pulso`, pero en reposo repite el último JSON emitido bit-a-bit.

    Así `cron/monitor.py` de Hermes nunca despierta al LLM al volver de un pulso
    activo al estado de reposo (mismo SHA-256 antes y después del silencio).
    """
    res = evaluar_pulso(conn, **kwargs)
    if res.get("trigger"):
        return res
    last_id, last_payload = _ultimo_registro(conn)
    if last_id == "baseline":
        return _respuesta_estable("baseline")
    return last_payload


def evaluar_pulso(
    conn: sqlite3.Connection,
    *,
    ahora: datetime | None = None,
    clima_payload: dict[str, Any] | None = None,
    agenda_items: list[dict[str, Any]] | None = None,
    state_db_path: Path | None = None,
    vault_root: Path | None = None,
    config_fechas: Path | None = None,
    fetcher_barca: Callable[[str], dict[str, Any]] | None = None,
    umbral_silencio_horas: float = UMBRAL_SILENCIO_HORAS,
    cooldown_silencio_dias: int = COOLDOWN_SILENCIO_DIAS,
    ignorar_silencio_horario: bool = False,
    solo_lectura: bool = False,
    ahora_epoch: float | None = None,
) -> dict[str, Any]:
    """Evalúa si toca emitir un pulso espontáneo ahora mismo."""
    from core import pulsos_v2

    asegurar_tablas(conn)
    pulsos_v2.asegurar_tablas_v2(conn)
    momento = ahora_madrid(ahora)
    hoy = momento.date()
    hoy_iso = hoy.isoformat()
    last_id = _ultimo_event_id(conn)

    if not ignorar_silencio_horario and en_horario_silencio(momento):
        return _respuesta_estable(last_id)

    dial = pulsos_v2.leer_dial(conn)
    cupo_normal = 2 if dial.get("modo") == "activo" else CUPO_DIARIO_NORMAL
    umbral_sil = 36.0 if dial.get("modo") == "activo" else umbral_silencio_horas

    emitidos_hoy = _emitidos_hoy(conn, hoy_iso)
    if emitidos_hoy >= CUPO_DIARIO_MAXIMO:
        return _respuesta_estable(last_id)

    def _ok(cand: dict[str, Any] | None) -> bool:
        if not cand or _ya_emitido(conn, cand["event_id"]):
            return False
        return pulsos_v2.pulso_permitido(dial, cand.get("tipo", ""), cand.get("severidad", ""))

    candidato: dict[str, Any] | None = None

    # 1. Fecha especial (postal + felicitación)
    esp = fecha_especial_hoy(hoy, config_path=config_fechas)
    if esp:
        c = {
            "event_id": esp["id"],
            "trigger": True,
            "tipo": "fecha_especial",
            "tema": esp["tema"],
            "titulo": esp["titulo"],
            "mensaje": esp["mensaje"],
            "urgente": True,
            "necesita_postal": True,
        }
        if _ok(c):
            candidato = c

    # 2. Encargo nocturno completado esta noche (listo tras las 08:45)
    if candidato is None:
        enc = pulsos_v2.siguiente_encargo_listo_sin_avisar(conn, marcar_avisado=not solo_lectura)
        if enc and _ok(enc):
            candidato = enc

    # 3. Día de partido del FC Barcelona (a partir de las 09:30) — solo si aún no hay candidato
    partidos_cache: list[dict[str, Any]] = []
    if candidato is None and (momento.hour > 9 or (momento.hour == 9 and momento.minute >= 30)):
        try:
            partidos_cache = obtener_partidos_barca(conn, fetcher=fetcher_barca, ahora=momento)
        except Exception:
            partidos_cache = []

    if candidato is None and partidos_cache:
        de_hoy = [p for p in partidos_cache if p.get("fecha") == hoy_iso]
        if de_hoy:
            p = de_hoy[0]
            c = {
                "event_id": f"barca:{p['id']}",
                "trigger": True,
                "tipo": "partido_barca",
                "tema": "barca",
                "titulo": f"Hoy juega el Barça: {p['titulo']}",
                "mensaje": f"{p['competicion']} · {p['hora']}h" + (f" · {p['estadio']}" if p.get("estadio") else ""),
                "partido": p,
                "urgente": True,
                "necesita_postal": True,
            }
            if _ok(c):
                candidato = c

    # 4. Alertas de precio objetivo / invalidación en Bolsa (`trading_tesis`)
    if candidato is None:
        c_pr = pulsos_v2.evaluar_precios_objetivo(conn, momento)
        if _ok(c_pr):
            candidato = c_pr

    # 5. Cuidado meteorológico intradía (lluvia fuerte / tormenta / rachas)
    if candidato is None and clima_payload:
        aviso_clima = evaluar_clima_cuidado(clima_payload, momento)
        if aviso_clima:
            c_cl = {
                "event_id": aviso_clima["id"],
                "trigger": True,
                "tipo": "clima_cuidado",
                "severidad": aviso_clima.get("severidad", "media"),
                "titulo": aviso_clima["titulo"],
                "mensaje": aviso_clima["detalle"],
                "clima": aviso_clima,
                "urgente": bool(aviso_clima.get("urgente")),
                "necesita_postal": False,
            }
            if _ok(c_cl):
                candidato = c_cl

    # 6. Post-partido del FC Barcelona (marcador final últimas 15 h)
    if candidato is None and not solo_lectura or (candidato is None and fetcher_barca is not None):
        c_bp = pulsos_v2.evaluar_barca_post(
            conn, momento, fetcher=fetcher_barca, sin_spoilers=dial.get("barca_sin_spoilers", False)
        )
        if _ok(c_bp):
            candidato = c_bp

    # 7. Víspera de entregas y frentes dormidos (17:00–20:30)
    if candidato is None:
        c_ent = pulsos_v2.evaluar_entregas_y_frentes(
            agenda_items, momento, vault_root=vault_root, state_db_path=state_db_path
        )
        if _ok(c_ent):
            candidato = c_ent

    # 8. Plan del finde (viernes 13:00–16:00)
    if candidato is None:
        c_pf = pulsos_v2.evaluar_plan_finde(
            conn, momento, clima_payload=clima_payload, partidos_barca=partidos_cache, vault_root=vault_root
        )
        if _ok(c_pf):
            candidato = c_pf

    # 9. Serendipia semanal (miércoles/jueves 17:00–20:30)
    if candidato is None:
        c_ser = pulsos_v2.evaluar_serendipia(conn, momento, state_db_path=state_db_path)
        if _ok(c_ser):
            candidato = c_ser

    # 10. Iniciativa por silencio (solo si aún no se envió nada hoy)
    if candidato is None and emitidos_hoy < cupo_normal:
        ts_ultimo = ultimo_mensaje_usuario_ts(state_db_path)
        if ts_ultimo is not None:
            ref_epoch = ahora_epoch if ahora_epoch is not None else datetime.now(timezone.utc).timestamp()
            horas_sin_hablar = max(0.0, (ref_epoch - ts_ultimo) / 3600.0)
            ult_sil = _ultimo_silencio_dia(conn)
            cooldown_ok = ult_sil is None or (hoy - ult_sil).days >= cooldown_silencio_dias
            if horas_sin_hablar >= umbral_sil and cooldown_ok:
                gancho = _gancho_contextual(vault_root)
                c_sil = {
                    "event_id": f"silencio:{hoy_iso}",
                    "trigger": True,
                    "tipo": "silencio_checkin",
                    "titulo": f"Llevas {int(horas_sin_hablar)} h sin pasarte por aquí",
                    "mensaje": gancho["gancho"],
                    "horas_sin_hablar": int(horas_sin_hablar),
                    "fuente_gancho": gancho["fuente"],
                    "urgente": False,
                    "necesita_postal": False,
                }
                if _ok(c_sil):
                    candidato = c_sil

    if candidato is None:
        return _respuesta_estable(last_id)

    # Si ya se alcanzó el cupo normal hoy, solo dejamos pasar un 2º pulso si es urgente
    if emitidos_hoy >= cupo_normal and not candidato.get("urgente"):
        return _respuesta_estable(last_id)

    if not solo_lectura:
        _registrar_pulso(
            conn,
            candidato["event_id"],
            candidato["tipo"],
            hoy_iso,
            momento,
            candidato.get("titulo") or "",
            candidato,
        )
    return candidato
