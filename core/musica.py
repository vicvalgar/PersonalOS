"""Historial y Wrapped semanal/mensual de música (YouTube Music).

Usa `ytmusicapi` (opcional, sin credenciales en el repo) en modo polling para
construir un historial durable en SQLite (`musica_reproduccion`). También
permite importar `watch-history.json` de Google Takeout para backfilling.

Auth soportada (colocar manualmente en `data/`, nunca en el repo):
  - `ytmusic_browser.json` (generado con `ytmusicapi browser`)
  - `ytmusic_oauth.json`   (generado con `ytmusicapi oauth`)
  - o variable de entorno `YTMUSIC_AUTH_FILE`
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent

TABLAS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS musica_reproduccion (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        video_id      TEXT NOT NULL DEFAULT '',
        titulo        TEXT NOT NULL,
        artista       TEXT NOT NULL DEFAULT 'Desconocido',
        album         TEXT NOT NULL DEFAULT '',
        duracion_s    INTEGER NOT NULL DEFAULT 0,
        escuchado_en  TEXT NOT NULL,
        fuente        TEXT NOT NULL DEFAULT 'ytmusic_history',
        hash_unico    TEXT NOT NULL UNIQUE,
        creado_en     TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_musica_fecha ON musica_reproduccion (escuchado_en)",
    """
    CREATE TABLE IF NOT EXISTS musica_sync_estado (
        clave  TEXT PRIMARY KEY,
        valor  TEXT NOT NULL
    )
    """,
]

_NOMBRES_MESES = (
    "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)


def _data_dir(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir)
    env_dir = (os.environ.get("VICTORIA_DATA_DIR") or "").strip()
    base = Path(env_dir) if env_dir else RAIZ / "data"
    return base if base.is_absolute() else RAIZ / base


def ruta_auth_ytmusic(data_dir: Path | None = None) -> Path | None:
    """Devuelve la ruta de auth de `ytmusicapi` si existe, o None."""
    env_auth = (os.environ.get("YTMUSIC_AUTH_FILE") or "").strip()
    if env_auth:
        p = Path(env_auth)
        return p if p.is_file() else None
    base = _data_dir(data_dir)
    for nombre in ("ytmusic_browser.json", "ytmusic_oauth.json", "browser.json", "oauth.json"):
        p = base / nombre
        if p.is_file():
            return p
    return None


def _hash_play(*partes: str) -> str:
    crudo = "|".join(str(p or "").strip().lower() for p in partes)
    return hashlib.sha256(crudo.encode("utf-8")).hexdigest()


def _parse_duracion_s(item: dict[str, Any]) -> int:
    seg = item.get("duration_seconds")
    if isinstance(seg, (int, float)) and seg > 0:
        return int(seg)
    txt = str(item.get("duration") or "").strip()
    if not txt:
        return 0
    piezas = txt.split(":")
    try:
        nums = [int(x) for x in piezas]
    except ValueError:
        return 0
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    return 0


def _artista_de(item: dict[str, Any]) -> str:
    artists = item.get("artists")
    if isinstance(artists, list) and artists:
        nombres = [str(a.get("name") or "").strip() for a in artists if isinstance(a, dict)]
        nombres = [n for n in nombres if n]
        if nombres:
            return ", ".join(nombres[:2])
    return "Desconocido"


def _album_de(item: dict[str, Any]) -> str:
    album = item.get("album")
    if isinstance(album, dict):
        return str(album.get("name") or "").strip()
    if isinstance(album, str):
        return album.strip()
    return ""


def _fecha_bucket(played: str, hoy: date) -> tuple[str, date] | None:
    p = str(played or "").strip().lower()
    if p in ("today", "hoy"):
        return ("today", hoy)
    if p in ("yesterday", "ayer"):
        return ("day", hoy - timedelta(days=1))
    lunes_actual = hoy - timedelta(days=hoy.weekday())
    if p in ("this week", "esta semana"):
        return ("week", lunes_actual)
    if p in ("last week", "la semana pasada", "semana pasada"):
        return ("last_week", lunes_actual - timedelta(days=7))
    if p in ("this month", "este mes"):
        return ("month", hoy.replace(day=1))
    return None


def _leer_estado(conn: sqlite3.Connection, clave: str, defecto: str = "") -> str:
    row = conn.execute("SELECT valor FROM musica_sync_estado WHERE clave = ?", (clave,)).fetchone()
    return str(row[0]) if row else defecto


def _guardar_estado(conn: sqlite3.Connection, clave: str, valor: str) -> None:
    conn.execute(
        "INSERT INTO musica_sync_estado (clave, valor) VALUES (?, ?) "
        "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
        (clave, valor),
    )


def sincronizar_ytmusic(
    conn: sqlite3.Connection,
    *,
    data_dir: Path | None = None,
    ahora: datetime | None = None,
    cliente: Any = None,
) -> dict[str, Any]:
    """Consulta `get_history()` en YouTube Music e inserta reproducciones nuevas."""
    if cliente is None:
        auth = ruta_auth_ytmusic(data_dir)
        if auth is None:
            return {
                "ok": False,
                "configurado": False,
                "error": "Falta ytmusic_browser.json (o ytmusic_oauth.json) en data/.",
                "insertadas": 0,
            }
        try:
            from ytmusicapi import YTMusic

            cliente = YTMusic(str(auth))
        except Exception as err:
            return {
                "ok": False,
                "configurado": True,
                "error": f"No se pudo iniciar ytmusicapi: {type(err).__name__}: {err}",
                "insertadas": 0,
            }

    try:
        historial = cliente.get_history() or []
    except Exception as err:
        return {
            "ok": False,
            "configurado": True,
            "error": f"Error leyendo historial de YouTube Music: {type(err).__name__}: {err}",
            "insertadas": 0,
        }

    ahora_utc = ahora or datetime.now(timezone.utc)
    if ahora_utc.tzinfo is None:
        ahora_utc = ahora_utc.replace(tzinfo=timezone.utc)
    hoy = ahora_utc.date()
    ahora_iso = ahora_utc.isoformat(timespec="seconds")

    # Para detectar repeticiones reales en "Today", comparamos la cabecera de hoy.
    hoy_items: list[dict[str, Any]] = []
    otros_items: list[tuple[str, date, dict[str, Any]]] = []
    for it in historial:
        if not isinstance(it, dict):
            continue
        titulo = str(it.get("title") or "").strip()
        if not titulo:
            continue
        fb = _fecha_bucket(str(it.get("played") or ""), hoy)
        if fb is None:
            continue
        tipo_b, fecha_b = fb
        if tipo_b == "today":
            hoy_items.append(it)
        else:
            otros_items.append((tipo_b, fecha_b, it))

    insertadas = 0
    prev_hoy_ids: list[str] = []
    raw_prev = _leer_estado(conn, f"hoy_firma_{hoy.isoformat()}", "")
    if raw_prev:
        try:
            prev_hoy_ids = json.loads(raw_prev)
        except ValueError:
            prev_hoy_ids = []

    curr_hoy_ids = [
        f"{it.get('videoId') or ''}:{str(it.get('title') or '').strip()}"
        for it in hoy_items
    ]
    # Encontrar cuántas canciones nuevas se añadieron al principio de "Today"
    nuevos_hoy: list[dict[str, Any]]
    if not prev_hoy_ids:
        nuevos_hoy = hoy_items
    elif curr_hoy_ids == prev_hoy_ids:
        nuevos_hoy = []
    else:
        nuevos_hoy = []
        corte = None
        max_overlap = min(len(curr_hoy_ids), len(prev_hoy_ids))
        for k in range(max_overlap, 0, -1):
            if curr_hoy_ids[-k:] == prev_hoy_ids[:k]:
                corte = len(curr_hoy_ids) - k
                break
        if corte is not None:
            nuevos_hoy = hoy_items[:corte]
        else:
            prev_set = set(prev_hoy_ids)
            nuevos_hoy = [
                it for it, sig in zip(hoy_items, curr_hoy_ids) if sig not in prev_set
            ]

    seq_base = int(_leer_estado(conn, f"hoy_seq_{hoy.isoformat()}", "0") or 0)
    with conn:
        for offset, it in enumerate(reversed(nuevos_hoy), start=1):
            vid = str(it.get("videoId") or "")
            titulo = str(it.get("title") or "").strip()
            artista = _artista_de(it)
            album = _album_de(it)
            dur = _parse_duracion_s(it)
            seq = seq_base + offset
            h = _hash_play("ytmusic_today", hoy.isoformat(), str(seq), vid, titulo, artista)
            cur = conn.execute(
                "INSERT OR IGNORE INTO musica_reproduccion "
                "(video_id, titulo, artista, album, duracion_s, escuchado_en, fuente, hash_unico, creado_en) "
                "VALUES (?, ?, ?, ?, ?, ?, 'ytmusic_history', ?, ?)",
                (vid, titulo, artista, album, dur, hoy.isoformat(), h, ahora_iso),
            )
            insertadas += cur.rowcount

        # Para "Yesterday", "This week", "Last week" y "This month", deduplicamos por bucket + fecha.
        leidos_por_bucket: dict[str, int] = {}
        for tipo_b, fecha_b, it in otros_items:
            vid = str(it.get("videoId") or "")
            titulo = str(it.get("title") or "").strip()
            artista = _artista_de(it)
            album = _album_de(it)
            dur = _parse_duracion_s(it)
            f_iso = fecha_b.isoformat()
            leidos_por_bucket[tipo_b] = leidos_por_bucket.get(tipo_b, 0) + 1
            h = _hash_play(f"ytmusic_{tipo_b}", f_iso, vid, titulo, artista)
            cur = conn.execute(
                "INSERT OR IGNORE INTO musica_reproduccion "
                "(video_id, titulo, artista, album, duracion_s, escuchado_en, fuente, hash_unico, creado_en) "
                "VALUES (?, ?, ?, ?, ?, ?, 'ytmusic_history', ?, ?)",
                (vid, titulo, artista, album, dur, f_iso, h, ahora_iso),
            )
            insertadas += cur.rowcount

        if nuevos_hoy:
            _guardar_estado(conn, f"hoy_seq_{hoy.isoformat()}", str(seq_base + len(nuevos_hoy)))
        _guardar_estado(conn, f"hoy_firma_{hoy.isoformat()}", json.dumps(curr_hoy_ids[:50]))
        _guardar_estado(conn, "ultima_sync_en", ahora_iso)

    return {
        "ok": True,
        "configurado": True,
        "insertadas": insertadas,
        "leidas_hoy": len(hoy_items),
        "leidas_otros": len(otros_items),
        "buckets": leidos_por_bucket,
        "ultima_sync_en": ahora_iso,
    }


def importar_takeout(conn: sqlite3.Connection, ruta_json: Path) -> dict[str, Any]:
    """Importa reproducciones de YouTube Music desde Google Takeout (`watch-history.json`)."""
    datos = json.loads(Path(ruta_json).read_text(encoding="utf-8"))
    if not isinstance(datos, list):
        raise ValueError("El archivo de Takeout debe contener una lista JSON.")

    ahora_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    insertadas = 0
    examinadas = 0
    with conn:
        for ev in datos:
            if not isinstance(ev, dict):
                continue
            header = str(ev.get("header") or "").strip().lower()
            title_url = str(ev.get("titleUrl") or "")
            if header != "youtube music" and "music.youtube.com" not in title_url:
                continue
            titulo = re.sub(r"^(Watched|Escuchaste|Viste)\s+", "", str(ev.get("title") or "").strip(), flags=re.I)
            if not titulo or titulo.lower().startswith("https://"):
                continue
            subs = ev.get("subtitles") or []
            artista = "Desconocido"
            if isinstance(subs, list) and subs and isinstance(subs[0], dict):
                raw_art = str(subs[0].get("name") or "").strip()
                artista = re.sub(r"\s*-\s*Topic$", "", raw_art).strip() or "Desconocido"
            ts = str(ev.get("time") or "").strip()
            fecha_iso = ts[:10] if len(ts) >= 10 else ""
            if not fecha_iso:
                continue
            vid_m = re.search(r"[?&]v=([A-Za-z0-9_-]{6,})", title_url)
            vid = vid_m.group(1) if vid_m else ""
            examinadas += 1
            h = _hash_play("takeout", ts, vid, titulo, artista)
            cur = conn.execute(
                "INSERT OR IGNORE INTO musica_reproduccion "
                "(video_id, titulo, artista, album, duracion_s, escuchado_en, fuente, hash_unico, creado_en) "
                "VALUES (?, ?, ?, '', 0, ?, 'takeout', ?, ?)",
                (vid, titulo, artista, fecha_iso, h, ahora_iso),
            )
            insertadas += cur.rowcount

    return {"ok": True, "examinadas": examinadas, "insertadas": insertadas}


def _rango_periodo(periodo: str, hoy: date) -> tuple[date, date, date, date, str]:
    per = str(periodo or "semanal").strip().lower()
    if per == "mensual":
        inicio_act = hoy.replace(day=1)
        fin_act = hoy
        fin_prev = inicio_act - timedelta(days=1)
        inicio_prev = fin_prev.replace(day=1)
        etiqueta = f"{_NOMBRES_MESES[hoy.month].capitalize()} {hoy.year}"
        return inicio_act, fin_act, inicio_prev, fin_prev, etiqueta
    if per == "mes_anterior":
        fin_act = hoy.replace(day=1) - timedelta(days=1)
        inicio_act = fin_act.replace(day=1)
        fin_prev = inicio_act - timedelta(days=1)
        inicio_prev = fin_prev.replace(day=1)
        etiqueta = f"{_NOMBRES_MESES[fin_act.month].capitalize()} {fin_act.year}"
        return inicio_act, fin_act, inicio_prev, fin_prev, etiqueta
    # semanal: últimos 7 días vs 7 días anteriores
    fin_act = hoy
    inicio_act = hoy - timedelta(days=6)
    fin_prev = inicio_act - timedelta(days=1)
    inicio_prev = fin_prev - timedelta(days=6)
    etiqueta = f"{inicio_act.strftime('%d/%m')} – {fin_act.strftime('%d/%m')}"
    return inicio_act, fin_act, inicio_prev, fin_prev, etiqueta


def generar_wrapped(
    conn: sqlite3.Connection,
    periodo: str = "semanal",
    *,
    hoy: date | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Calcula el Wrapped semanal o mensual de YouTube Music (0 tokens LLM)."""
    hoy = hoy or date.today()
    inicio_act, fin_act, inicio_prev, fin_prev, etiqueta = _rango_periodo(periodo, hoy)
    per_norm = "mensual" if str(periodo).lower() in ("mensual", "mes_anterior") else "semanal"

    filas = conn.execute(
        "SELECT video_id, titulo, artista, album, duracion_s, escuchado_en "
        "FROM musica_reproduccion "
        "WHERE substr(escuchado_en, 1, 10) BETWEEN ? AND ?",
        (inicio_act.isoformat(), fin_act.isoformat()),
    ).fetchall()

    filas_prev = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(duracion_s), 0) "
        "FROM musica_reproduccion "
        "WHERE substr(escuchado_en, 1, 10) BETWEEN ? AND ?",
        (inicio_prev.isoformat(), fin_prev.isoformat()),
    ).fetchone()
    prev_n = int(filas_prev[0] or 0) if filas_prev else 0
    prev_s = int(filas_prev[1] or 0) if filas_prev else 0

    reproducciones = len(filas)
    total_s = sum(int(r[4] or 0) for r in filas)
    minutos = int(round(total_s / 60.0))
    horas = minutos // 60
    mins_resto = minutos % 60

    cnt_canciones: Counter[tuple[str, str]] = Counter()
    cnt_artistas: Counter[str] = Counter()
    cnt_albumes: Counter[str] = Counter()
    cnt_dias: Counter[str] = Counter()

    for r in filas:
        titulo = str(r[1] or "").strip()
        artista = str(r[2] or "Desconocido").strip()
        album = str(r[3] or "").strip()
        fecha = str(r[5] or "")[:10]
        if titulo:
            cnt_canciones[(titulo, artista)] += 1
        if artista:
            cnt_artistas[artista] += 1
        if album:
            cnt_albumes[album] += 1
        if fecha:
            cnt_dias[fecha] += 1

    top_canciones = [
        {"titulo": t, "artista": a, "reproducciones": n}
        for (t, a), n in cnt_canciones.most_common(5)
    ]
    top_artistas = [
        {"artista": a, "reproducciones": n}
        for a, n in cnt_artistas.most_common(5)
    ]
    top_albumes = [
        {"album": al, "reproducciones": n}
        for al, n in cnt_albumes.most_common(3)
    ]
    dia_pico = None
    if cnt_dias:
        d_f, d_n = cnt_dias.most_common(1)[0]
        dia_pico = {"fecha": d_f, "reproducciones": d_n}

    delta_pct = round(((reproducciones - prev_n) / prev_n) * 100.0, 1) if prev_n > 0 else None
    delta_min_pct = round(((total_s - prev_s) / prev_s) * 100.0, 1) if prev_s > 0 else None

    lineas = [f"🎧 Wrapped musical {per_norm} ({etiqueta})"]
    if reproducciones == 0:
        lineas.append("Sin reproducciones registradas en este período.")
    else:
        tiempo_txt = f"{horas} h {mins_resto:02d} min" if horas else f"{minutos} min"
        lineas.append(f"• {reproducciones} reproducciones · {tiempo_txt}")
        if delta_pct is not None:
            lineas.append(f"• vs período anterior: {delta_pct:+.1f}%")
        if top_artistas:
            lineas.append("• Top artistas: " + ", ".join(f"{a['artista']} ({a['reproducciones']})" for a in top_artistas[:3]))
        if top_canciones:
            top1 = top_canciones[0]
            lineas.append(f"• Canción #1: {top1['titulo']} — {top1['artista']} ({top1['reproducciones']}×)")

    return {
        "periodo": per_norm,
        "etiqueta": etiqueta,
        "desde": inicio_act.isoformat(),
        "hasta": fin_act.isoformat(),
        "configurado": ruta_auth_ytmusic(data_dir) is not None,
        "ultima_sync_en": _leer_estado(conn, "ultima_sync_en", ""),
        "reproducciones": reproducciones,
        "duracion_s": total_s,
        "minutos": minutos,
        "horas": horas,
        "minutos_resto": mins_resto,
        "canciones_unicas": len(cnt_canciones),
        "artistas_unicos": len(cnt_artistas),
        "delta_reproducciones_pct": delta_pct,
        "delta_minutos_pct": delta_min_pct,
        "dia_pico": dia_pico,
        "top_canciones": top_canciones,
        "top_artistas": top_artistas,
        "top_albumes": top_albumes,
        "texto_resumen": "\n".join(lineas),
    }


def generar_tarjeta_wrapped_musica(datos: dict[str, Any], salida: str | Path) -> Path:
    """Genera tarjeta PNG estilo Cobalt Blue Engraving para el Wrapped de YouTube Music."""
    from PIL import Image, ImageDraw

    from core import visual_cards as vc

    ruta = Path(salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    alto = 820
    margin = 28
    img = Image.new("RGB", (vc.ANCHO, alto), vc.COBALT_FONDO)
    draw = ImageDraw.Draw(img)

    periodo = str(datos.get("periodo") or "semanal").upper()
    etiqueta = str(datos.get("etiqueta") or "")
    vc._dibujar_fondo_grabado(draw, vc.ANCHO, alto, margin)
    vc._dibujar_cabecera_grabado(
        draw,
        vc.ANCHO,
        margin,
        kicker=f"PERSONALOS · WRAPPED MUSICAL // {periodo}",
        titulo=f"YouTube Music · {etiqueta}",
        subtitulo="Reproducciones, tiempo de escucha y favoritos (0 tokens LLM)",
    )
    if not vc._pegar_emblema_victoria(img, vc.ANCHO - margin - 104, margin + 24, size=84):
        vc._dibujar_emblema_estrella(draw, vc.ANCHO - margin - 62, margin + 68)

    f_lbl = vc._fuente(13, bold=True)
    f_hero = vc._fuente(42, bold=True)
    f_kpi = vc._fuente(22, bold=True)
    f_row = vc._fuente(17)
    f_bold = vc._fuente(17, bold=True)
    f_mini = vc._fuente(14)

    x0 = margin + 28
    w_full = vc.ANCHO - 2 * margin - 56
    gap = 18

    y1 = margin + 150
    h1 = 148
    vc._dibujar_panel_grabado(draw, [x0, y1, x0 + w_full, y1 + h1], fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1)
    reps = int(datos.get("reproducciones") or 0)
    horas = int(datos.get("horas") or 0)
    mins_r = int(datos.get("minutos_resto") or 0)
    mins_tot = int(datos.get("minutos") or 0)
    tiempo_txt = f"{horas} h {mins_r:02d} min" if horas else f"{mins_tot} min"
    draw.text((x0 + 24, y1 + 16), "01 · RESUMEN DE ESCUCHA", fill=vc.COBALT_CIELO_AZUL, font=f_lbl)
    draw.text((x0 + 24, y1 + 42), f"{reps}", fill=vc.COBALT_SOL, font=f_hero)
    draw.text((x0 + 24, y1 + 96), "reproducciones registradas", fill=vc.COBALT_MUTED, font=f_mini)

    x_mid = x0 + int(w_full * 0.34)
    draw.line([(x_mid - 16, y1 + 26), (x_mid - 16, y1 + h1 - 24)], fill=vc.COBALT_BORDE_SUAVE, width=1)
    draw.text((x_mid, y1 + 46), tiempo_txt if mins_tot > 0 else "—", fill=vc.COBALT_TEXTO, font=f_kpi)
    draw.text((x_mid, y1 + 78), f"{int(datos.get('canciones_unicas') or 0)} canciones · {int(datos.get('artistas_unicos') or 0)} artistas", fill=vc.COBALT_MUTED, font=f_mini)

    delta_pct = datos.get("delta_reproducciones_pct")
    if delta_pct is not None:
        dp_val = float(delta_pct)
        col_d = vc.COBALT_POSITIVO if dp_val >= 0 else vc.COBALT_NEGATIVO
        pref = "+" if dp_val > 0 else ""
        draw.text((x_mid, y1 + 104), f"vs anterior: {pref}{dp_val:.1f}%".replace(".", ","), fill=col_d, font=f_bold)
    elif datos.get("dia_pico"):
        dp = datos["dia_pico"]
        draw.text((x_mid, y1 + 104), f"Día pico: {dp['fecha']} ({dp['reproducciones']}×)", fill=vc.COBALT_CIELO_AZUL, font=f_mini)

    y2 = y1 + h1 + 18
    h2 = alto - y2 - margin - 54
    col_w = (w_full - gap) // 2

    vc._dibujar_panel_grabado(draw, [x0, y2, x0 + col_w, y2 + h2], fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1)
    draw.text((x0 + 22, y2 + 16), "02 · TOP ARTISTAS", fill=vc.COBALT_CIELO_AZUL, font=f_lbl)
    artistas = datos.get("top_artistas") or []
    max_a = max((int(a.get("reproducciones") or 1) for a in artistas), default=1) or 1
    ry = y2 + 54
    for idx, art in enumerate(artistas[:5], start=1):
        nombre = vc._recortar(draw, f"{idx}. {art.get('artista', '—')}", f_bold, col_w - 110)
        n = int(art.get("reproducciones") or 0)
        draw.text((x0 + 22, ry), nombre, fill=vc.COBALT_TEXTO, font=f_bold)
        n_txt = f"{n}×"
        nw = draw.textlength(n_txt, font=f_mini)
        draw.text((x0 + col_w - 22 - nw, ry + 2), n_txt, fill=vc.COBALT_SOL, font=f_mini)
        bar_w = col_w - 44
        fill_w = max(8, int(bar_w * (n / max_a)))
        draw.rounded_rectangle([x0 + 22, ry + 28, x0 + 22 + bar_w, ry + 36], radius=4, fill=(32, 54, 108))
        draw.rounded_rectangle([x0 + 22, ry + 28, x0 + 22 + fill_w, ry + 36], radius=4, fill=vc.COBALT_CIELO_AZUL)
        ry += 62
    if not artistas:
        draw.text((x0 + 22, ry + 20), "Sin datos todavía.", fill=vc.COBALT_MUTED, font=f_row)

    xr = x0 + col_w + gap
    vc._dibujar_panel_grabado(draw, [xr, y2, xr + col_w, y2 + h2], fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1)
    draw.text((xr + 22, y2 + 16), "03 · TOP CANCIONES", fill=vc.COBALT_CIELO_AZUL, font=f_lbl)
    canciones = datos.get("top_canciones") or []
    ry = y2 + 54
    for idx, c in enumerate(canciones[:5], start=1):
        tit = vc._recortar(draw, f"{idx}. {c.get('titulo', '—')}", f_bold, col_w - 90)
        sub = vc._recortar(draw, str(c.get("artista", "—")), f_mini, col_w - 90)
        n = int(c.get("reproducciones") or 0)
        draw.text((xr + 22, ry), tit, fill=vc.COBALT_TEXTO, font=f_bold)
        draw.text((xr + 22, ry + 24), sub, fill=vc.COBALT_MUTED, font=f_mini)
        n_txt = f"{n}×"
        nw = draw.textlength(n_txt, font=f_mini)
        draw.text((xr + col_w - 22 - nw, ry + 8), n_txt, fill=vc.COBALT_SOL, font=f_mini)
        ry += 62
    if not canciones:
        draw.text((xr + 22, ry + 20), "Sin datos todavía.", fill=vc.COBALT_MUTED, font=f_row)

    vc._dibujar_pie_grabado(draw, vc.ANCHO, alto, margin, f"WRAPPED {periodo}")
    img.save(str(ruta), "PNG")
    return ruta
