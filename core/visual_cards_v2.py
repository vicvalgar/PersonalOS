"""Tarjetas visuales v2 (Engraving / Risograph Edition) para VictorIA en Telegram.

Complementa `core/visual_cards.py` con láminas orientadas a datos y cercanía:
  - `generar_tarjeta_manana`: Clima de hoy + barras horarias de lluvia + mini-3d + Agenda + alertas no-trading.
  - `generar_tarjeta_analisis_v2`: Hero de cartera + área de evolución + divergente 7d% + matriz de señales.
  - `generar_tarjeta_movers`: 2×2 gráficas de precio reales (30–45d + SMA20) para las 4 posiciones clave.
  - `generar_tarjeta_postal`: Postal artística Engraving para fechas señaladas, cumpleaños, Semana Santa,
    Feria de Abril de Sevilla y días de partido del FC Barcelona.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from pathlib import Path
import re
from typing import Any

from PIL import Image, ImageDraw

from core import pulsos as _pulsos_tz
from core import visual_cards as vc

_DIAS_CORTOS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
_RE_PREFIJO_CAT = re.compile(r"^\s*\[([^\[\]]{1,24})\]\s*")


def _ahora_madrid() -> datetime:
    fn = getattr(vc, "_ahora_madrid", None)
    return fn() if callable(fn) else _pulsos_tz.ahora_madrid()


def _parsear_fecha_agenda(raw: str) -> tuple[datetime | None, bool]:
    fn = getattr(vc, "_parsear_fecha_agenda", None)
    if callable(fn):
        return fn(raw)
    txt = str(raw or "").strip().replace(" ", "T")
    if not txt:
        return None, False
    if len(txt) == 10:
        try:
            return datetime.strptime(txt, "%Y-%m-%d"), True
        except ValueError:
            return None, False
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            dt_val = datetime.strptime(txt[:len(fmt) + 2], fmt)
            return dt_val, (dt_val.hour == 23 and dt_val.minute == 59)
        except ValueError:
            continue
    try:
        return datetime.strptime(txt[:10], "%Y-%m-%d"), True
    except ValueError:
        return None, False


def _limpiar_titulo_categoria_card(titulo: str, categoria: str) -> tuple[str, str]:
    fn = getattr(vc, "_limpiar_titulo_categoria_card", None)
    if callable(fn):
        return fn(titulo, categoria)
    tit = str(titulo or "").strip() or "Sin título"
    cat = str(categoria or "").strip()
    m = _RE_PREFIJO_CAT.match(tit)
    if m:
        if not cat or cat.upper() == "GCAL":
            cat = m.group(1).strip()
        resto = tit[m.end():].strip()
        if resto:
            tit = resto
    return tit, cat


def _etiqueta_agenda(r: dict, hoy_date, es_hoy: bool) -> str:
    fn = getattr(vc, "_etiqueta_agenda", None)
    if callable(fn):
        return fn(r, hoy_date, es_hoy)
    vence = str(r.get("vence_en") or "")
    dt_v, es_todo_parsed = _parsear_fecha_agenda(vence)
    es_todo = bool(r.get("todo_el_dia")) or es_todo_parsed
    if dt_v is None:
        return "Todo el día" if es_todo else ""
    if es_hoy:
        return "Todo el día" if es_todo else dt_v.strftime("%H:%M")
    dif = (dt_v.date() - hoy_date).days
    dia_corto = (
        "Mañana" if dif == 1 else ("Ayer" if dif == -1 else f"{_DIAS_CORTOS[dt_v.weekday()].capitalize()} {dt_v.day}")
    )
    return f"{dia_corto} · Todo" if es_todo else f"{dia_corto} · {dt_v.strftime('%H:%M')}"

# Acentos temáticos extra sobre la paleta Engraving base
GARNET_BARCA = (165, 0, 68)
GOLD_BARCA = (237, 187, 0)
CORAL_FERIA = (242, 92, 92)
VERDE_FERIA = (82, 204, 148)
PURPURA_SEMANA_SANTA = (154, 102, 224)


def _fmt_pct(val: float | None, *, signo_siempre: bool = True, dec: int = 1) -> str:
    if val is None:
        return "—"
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "—"
    pref = "+" if (signo_siempre and num > 0) else ""
    return f"{pref}{num:.{dec}f}%".replace(".", ",")


def _fmt_num(val: float | None, dec: int = 2) -> str:
    if val is None:
        return "—"
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "—"
    if abs(num) >= 1000:
        return f"{num:,.0f}".replace(",", ".")
    return f"{num:.{dec}f}".replace(".", ",")


def _envolver_texto(draw: ImageDraw.Draw, texto: str, fuente, ancho_max: float, max_lineas: int = 2) -> list[str]:
    """Envuelve texto en hasta `max_lineas` líneas respetando `ancho_max`."""
    palabras = " ".join(str(texto or "").split()).split(" ")
    if not palabras or palabras == [""]:
        return []
    lineas: list[str] = []
    actual = ""
    for pal in palabras:
        prueba = f"{actual} {pal}".strip()
        if draw.textlength(prueba, font=fuente) <= ancho_max:
            actual = prueba
        else:
            if actual:
                lineas.append(actual)
            actual = pal
            if len(lineas) == max_lineas - 1:
                break
    usado = sum(len(ln.split()) for ln in lineas)
    resto = " ".join(palabras[usado:]).strip()
    if resto:
        lineas.append(vc._recortar(draw, resto, fuente, ancho_max))
    return lineas[:max_lineas]


def _dibujar_icono_clima_mini(draw: ImageDraw.Draw, desc: str, cx: int, cy: int, escala: float = 1.0) -> None:
    d_low = str(desc or "").lower()
    if "tormenta" in d_low:
        vc._dibujar_nube_o_lluvia(draw, cx - int(12 * escala), cy - int(6 * escala), llueve=True, truena=True)
    elif "nieve" in d_low or "nevad" in d_low:
        vc._dibujar_nube_o_lluvia(draw, cx - int(12 * escala), cy - int(6 * escala), nieva=True)
    elif "lluvia" in d_low or "chubasco" in d_low or "llovizna" in d_low:
        vc._dibujar_nube_o_lluvia(draw, cx - int(12 * escala), cy - int(4 * escala), llueve=True)
    elif "nube" in d_low or "nublado" in d_low or "niebla" in d_low:
        vc._dibujar_sol(draw, cx - int(10 * escala), cy - int(10 * escala), radio=max(7, int(11 * escala)), rayos=False)
        vc._dibujar_nube_o_lluvia(draw, cx - int(2 * escala), cy, llueve=False)
    else:
        vc._dibujar_sol(draw, cx, cy, radio=max(9, int(16 * escala)), rayos=True)


def _dibujar_grafica_linea(
    img: Image.Image,
    draw: ImageDraw.Draw,
    box: tuple[int, int, int, int],
    valores: list[float],
    fechas: list[str] | None = None,
    *,
    color_linea=vc.COBALT_POSITIVO,
    color_area_rgba=(120, 236, 178, 42),
    sma: list[float | None] | None = None,
    linea_base: float | None = None,
    fmt_y=None,
) -> None:
    """Dibuja una gráfica limpia de línea + área translúcida + SMA opcional."""
    x1, y1, x2, y2 = box
    w = max(10, x2 - x1)
    h = max(10, y2 - y1)
    limpios = [float(v) for v in valores]
    if len(limpios) < 2:
        f_vac = vc._fuente(14)
        draw.text((x1 + 12, y1 + h // 2 - 8), "Histórico insuficiente", fill=vc.COBALT_MUTED, font=f_vac)
        return

    todos = list(limpios)
    if sma:
        todos.extend(float(v) for v in sma if v is not None)
    if linea_base is not None:
        todos.append(float(linea_base))

    vmin = min(todos)
    vmax = max(todos)
    rango = vmax - vmin
    if rango <= 0:
        pad = abs(vmin) * 0.02 if vmin != 0 else 1.0
    else:
        pad = rango * 0.12
    lo = vmin - pad
    hi = vmax + pad
    span = hi - lo if hi != lo else 1.0

    # Gridlines horizontales sutiles
    pad_l, pad_r, pad_t, pad_b = 6, 56 if fmt_y else 6, 8, 20 if fechas else 8
    gx1, gy1 = x1 + pad_l, y1 + pad_t
    gx2, gy2 = x2 - pad_r, y2 - pad_b
    gw, gh = max(10, gx2 - gx1), max(10, gy2 - gy1)

    for k in range(3):
        gy = gy1 + int(gh * k / 2)
        draw.line([(gx1, gy), (gx2, gy)], fill=vc.COBALT_HATCH, width=1)

    def _xy(idx: int, val: float) -> tuple[int, int]:
        px = gx1 + int(gw * idx / (len(limpios) - 1))
        py = gy2 - int(gh * (val - lo) / span)
        return px, max(gy1, min(gy2, py))

    # Línea de referencia discontinua (inicio o coste)
    if linea_base is not None:
        _, by = _xy(0, float(linea_base))
        for bx in range(gx1, gx2, 10):
            draw.line([(bx, by), (min(gx2, bx + 5), by)], fill=vc.COBALT_BORDE_SUAVE, width=1)

    pts = [_xy(i, v) for i, v in enumerate(limpios)]

    # Área translúcida bajo la curva
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    poly = pts + [(pts[-1][0], gy2), (pts[0][0], gy2)]
    odraw.polygon(poly, fill=color_area_rgba)
    img.paste(Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB"))
    # Re-attach draw? Better: draw onto img via a fresh Draw caller doesn't lose ref?
    # Note: img.paste mutates img in place, so caller's `draw` stays valid!

    # SMA20 discontinua si existe
    if sma and len(sma) == len(limpios):
        seg: list[tuple[int, int]] = []
        for i, sv in enumerate(sma):
            if sv is None:
                continue
            seg.append(_xy(i, float(sv)))
        for idx in range(0, len(seg) - 1, 2):
            draw.line([seg[idx], seg[idx + 1]], fill=vc.COBALT_CIELO_AZUL, width=2)

    # Línea principal + punto final
    draw.line(pts, fill=color_linea, width=3)
    lx, ly = pts[-1]
    draw.ellipse([lx - 4, ly - 4, lx + 4, ly + 4], fill=color_linea, outline=vc.COBALT_FONDO, width=1)

    # Etiquetas eje Y (máx / mín)
    f_ax = vc._fuente(11, bold=False)
    if fmt_y:
        draw.text((gx2 + 6, gy1 - 5), fmt_y(vmax), fill=vc.COBALT_MUTED, font=f_ax)
        draw.text((gx2 + 6, gy2 - 8), fmt_y(vmin), fill=vc.COBALT_MUTED, font=f_ax)

    # Etiquetas eje X (fecha inicio / fin)
    if fechas and len(fechas) >= 2:
        f_ini = str(fechas[0])[5:10] if len(str(fechas[0])) >= 10 else str(fechas[0])
        f_fin = str(fechas[-1])[5:10] if len(str(fechas[-1])) >= 10 else str(fechas[-1])
        draw.text((gx1, gy2 + 4), f_ini, fill=vc.COBALT_MUTED, font=f_ax)
        fw = draw.textlength(f_fin, font=f_ax)
        draw.text((gx2 - fw, gy2 + 4), f_fin, fill=vc.COBALT_MUTED, font=f_ax)


# ---------------------------------------------------------------------------
# 1. Tarjeta Unificada de la Mañana (Clima + Barras Horarias + Agenda)
# ---------------------------------------------------------------------------

def generar_tarjeta_manana(
    datos_clima: dict,
    recordatorios: list[dict],
    alertas_no_trading: list[dict] | None,
    ruta_salida: Path | str,
    *,
    ahora: datetime | None = None,
) -> Path:
    """Lámina compacta matutina (08:00): clima de hoy + barras horarias + agenda + avisos no-trading."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    hoy_dt = (ahora or _ahora_madrid()).replace(tzinfo=None)
    hoy_date = hoy_dt.date()
    hoy_iso = hoy_date.isoformat()
    dia_txt = f"{vc.DIAS_SEMANA[hoy_dt.weekday()].capitalize()}, {hoy_dt.day} de {vc.MESES[hoy_dt.month - 1]}"

    alto = 740
    img = Image.new("RGB", (vc.ANCHO, alto), vc.COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    vc._dibujar_fondo_grabado(draw, vc.ANCHO, alto, margin)
    vc._dibujar_cabecera_grabado(
        draw, vc.ANCHO, margin,
        kicker="VICTORIA · PARTE DE LA MAÑANA",
        titulo="Hoy en un Vistazo",
        subtitulo=f"{dia_txt} · {(datos_clima or {}).get('lugar') or 'Local'}",
    )
    if not vc._pegar_emblema_victoria(img, vc.ANCHO - margin - 104, margin + 24, size=84):
        vc._dibujar_sol(draw, vc.ANCHO - margin - 62, margin + 68, radio=24, rayos=True)

    f_tag = vc._fuente(13, bold=True)
    f_sec = vc._fuente(19, bold=True, serif=True)
    f_hero = vc._fuente(48, bold=True)
    f_med = vc._fuente(17, bold=True)
    f_row = vc._fuente(15, bold=False)
    f_mini = vc._fuente(12, bold=False)
    f_hora = vc._fuente(14, bold=True)

    x0 = margin + 28
    w_full = vc.ANCHO - 2 * margin - 56
    gap = 16

    # --- Zona superior: Clima hoy (izq 62%) + mini Mañana/Pasado (der 38%) ---
    y_cl = margin + 150
    h_cl = 212
    w_hoy = int(w_full * 0.61)
    w_prox = w_full - w_hoy - gap
    x_prox = x0 + w_hoy + gap

    dias = (datos_clima or {}).get("dias") or []
    vc._dibujar_panel_grabado(
        draw, [x0, y_cl, x0 + w_hoy, y_cl + h_cl],
        fill=vc.COBALT_PANEL_HI, outline=vc.COBALT_BORDE, width=2,
    )
    if dias:
        d0 = dias[0]
        tmax = round(vc._get(d0, "t_max", 0) or 0)
        tmin = round(vc._get(d0, "t_min", 0) or 0)
        desc = str(vc._get(d0, "descripcion", "Sin dato") or "Sin dato")
        lluvia = vc._get(d0, "prob_lluvia", None)
        viento = round(vc._get(d0, "viento_kmh", 0) or 0)

        draw.text((x0 + 20, y_cl + 14), "CLIMA HOY", fill=vc.COBALT_SOL, font=f_tag)
        # Pastilla de cuidado si lluvia >= 50% o viento >= 40 km/h
        pill_x = x0 + 114
        if lluvia is not None and int(lluvia) >= 50:
            pw = 128
            draw.rectangle([pill_x, y_cl + 11, pill_x + pw, y_cl + 31], fill=vc.COBALT_CIELO_AZUL)
            draw.text((pill_x + 10, y_cl + 14), "COGE PARAGUAS", fill=vc.COBALT_FONDO, font=vc._fuente(11, bold=True))
        elif viento >= 40:
            pw = 104
            draw.rectangle([pill_x, y_cl + 11, pill_x + pw, y_cl + 31], fill=vc.COBALT_SOL)
            draw.text((pill_x + 10, y_cl + 14), "OJO VIENTO", fill=vc.COBALT_FONDO, font=vc._fuente(11, bold=True))

        draw.text((x0 + 20, y_cl + 38), f"{tmax}°", fill=vc.COBALT_SOL, font=f_hero)
        draw.text((x0 + 118, y_cl + 48), f"/ {tmin}°", fill=vc.COBALT_MUTED, font=vc._fuente(28, bold=False))
        draw.text((x0 + 20, y_cl + 96), vc._recortar(draw, desc, f_med, w_hoy - 140), fill=vc.COBALT_TEXTO, font=f_med)
        draw.text(
            (x0 + 20, y_cl + 122),
            f"Lluvia: {'—' if lluvia is None else f'{lluvia}%'}   ·   Viento: {viento} km/h",
            fill=vc.COBALT_MUTED,
            font=f_row,
        )
        _dibujar_icono_clima_mini(draw, desc, x0 + w_hoy - 64, y_cl + 68, escala=1.15)

        # Mini-gráfica horaria de probabilidad de lluvia (08h–22h)
        horas = vc._get(d0, "horas", ()) or ()
        franja = [h for h in horas if vc._get(h, "hora", -1) in range(8, 23)]
        if franja:
            bx0 = x0 + 20
            by_base = y_cl + h_cl - 28
            bh_max = 32
            bw_step = max(14, (w_hoy - 40) // len(franja))
            max_p_h = max(int(vc._get(h, "prob_lluvia", 0) or 0) for h in franja)
            draw.text((bx0, by_base - bh_max - 15), f"PROBABILIDAD LLUVIA / HORA (máx {max_p_h}%)", fill=vc.COBALT_MUTED, font=vc._fuente(10, bold=True))
            draw.line([(bx0, by_base), (bx0 + bw_step * len(franja), by_base)], fill=vc.COBALT_BORDE_SUAVE, width=1)
            for idx, h in enumerate(franja):
                prob = int(vc._get(h, "prob_lluvia", 0) or 0)
                hh = int(vc._get(h, "hora", 0) or 0)
                px = bx0 + idx * bw_step
                bar_h = max(2, int(bh_max * min(100, prob) / 100.0))
                col_b = vc.COBALT_CIELO_AZUL if prob >= 50 else (vc.COBALT_ACENTO if prob >= 25 else vc.COBALT_HATCH)
                draw.rectangle([px + 2, by_base - bar_h, px + bw_step - 4, by_base - 1], fill=col_b)
                if hh in (8, 12, 16, 20, 22):
                    draw.text((px + 1, by_base + 5), f"{hh}h", fill=vc.COBALT_MUTED, font=vc._fuente(10))
        else:
            draw.text((x0 + 20, y_cl + 162), "Sin detalle horario en caché.", fill=vc.COBALT_MUTED, font=f_mini)
    else:
        draw.text((x0 + 20, y_cl + 78), "Sin datos meteorológicos.", fill=vc.COBALT_MUTED, font=f_med)

    # Mañana / Pasado Mañana compactos
    mini_h = (h_cl - 12) // 2
    for idx, etiq in enumerate(("MAÑANA", "PASADO")):
        my = y_cl + idx * (mini_h + 12)
        vc._dibujar_panel_grabado(
            draw, [x_prox, my, x_prox + w_prox, my + mini_h],
            fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1, esquinas=False,
        )
        if len(dias) > idx + 1:
            di = dias[idx + 1]
            nombre_d = str(vc._get(di, "dia_semana", "") or "").capitalize()
            tmax_i = round(vc._get(di, "t_max", 0) or 0)
            tmin_i = round(vc._get(di, "t_min", 0) or 0)
            desc_i = str(vc._get(di, "descripcion", "—") or "—")
            ll_i = vc._get(di, "prob_lluvia", None)
            draw.text((x_prox + 16, my + 12), f"{etiq} · {nombre_d.upper()}", fill=vc.COBALT_CIELO_AZUL, font=vc._fuente(12, bold=True))
            draw.text((x_prox + 16, my + 34), f"{tmax_i}° / {tmin_i}°", fill=vc.COBALT_TEXTO, font=vc._fuente(26, bold=True))
            ll_s = "—" if ll_i is None else f"{ll_i}%"
            draw.text((x_prox + 16, my + 68), vc._recortar(draw, f"{desc_i} · {ll_s} lluvia", f_mini, w_prox - 84), fill=vc.COBALT_MUTED, font=f_mini)
            _dibujar_icono_clima_mini(draw, desc_i, x_prox + w_prox - 44, my + 48, escala=0.72)
        else:
            draw.text((x_prox + 16, my + 36), f"{etiq}: sin dato", fill=vc.COBALT_MUTED, font=f_row)

    # --- Zona inferior: Agenda ---
    atrasados, de_hoy, proximos = [], [], []
    for r in recordatorios or []:
        if not isinstance(r, dict):
            continue
        vence = str(r.get("vence_en") or "")
        fin_raw = str(r.get("fin") or "")
        dt_v, es_todo_parsed = _parsear_fecha_agenda(vence)
        es_todo = bool(r.get("todo_el_dia")) or es_todo_parsed
        es_gcal = str(r.get("fuente") or "").lower() == "gcal"
        fecha = dt_v.date().isoformat() if dt_v is not None else vence[:10]
        if es_gcal and dt_v is not None:
            if es_todo and dt_v.date() < hoy_date:
                continue
            if not es_todo:
                dt_fin, _ = _parsear_fecha_agenda(fin_raw)
                limite = dt_fin if dt_fin is not None else (dt_v + timedelta(minutes=30))
                if limite <= hoy_dt:
                    continue
        if not fecha:
            proximos.append(r)
        elif fecha < hoy_iso:
            atrasados.append(r)
        elif fecha == hoy_iso:
            de_hoy.append(r)
        else:
            proximos.append(r)

    if isinstance(alertas_no_trading, dict):
        lista_al_raw = alertas_no_trading.get("alertas") or []
    else:
        lista_al_raw = alertas_no_trading or []
    alertas_limpias = [
        a for a in lista_al_raw
        if isinstance(a, dict)
        and str(a.get("modulo") or "").lower() not in ("trading", "markets")
        and a.get("severidad") in ("alta", "media")
    ]
    h_alerta = 44 if alertas_limpias else 0
    y_ag = y_cl + h_cl + 16
    h_ag = alto - y_ag - margin - 50 - (h_alerta + 10 if h_alerta else 0)

    vc._dibujar_panel_grabado(
        draw, [x0, y_ag, x0 + w_full, y_ag + h_ag],
        fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1,
    )
    n_tot = len(de_hoy) + len(atrasados) + len(proximos)
    draw.text((x0 + 20, y_ag + 14), f"AGENDA Y RECORDATORIOS ({n_tot})", fill=vc.COBALT_TEXTO, font=f_sec)
    draw.line([(x0 + 20, y_ag + 44), (x0 + w_full - 20, y_ag + 44)], fill=vc.COBALT_BORDE_SUAVE, width=1)

    y_cur = y_ag + 54
    max_y = y_ag + h_ag - 14
    pintados = 0
    for sec_nom, items, col_a, es_hoy in (
        ("HOY", de_hoy, vc.COBALT_SOL, True),
        ("ATRASADOS", atrasados, vc.COBALT_NEGATIVO, False),
        ("PRÓXIMOS DÍAS", proximos, vc.COBALT_CIELO_AZUL, False),
    ):
        if not items or y_cur + 44 > max_y:
            continue
        draw.text((x0 + 20, y_cur), sec_nom, fill=col_a, font=vc._fuente(12, bold=True))
        y_cur += 20
        for r in items:
            if y_cur + 30 > max_y:
                break
            etiqueta = _etiqueta_agenda(r, hoy_date, es_hoy)
            tit, cat = _limpiar_titulo_categoria_card(r.get("titulo") or "Sin título", r.get("categoria") or "")
            draw.ellipse([x0 + 180, y_cur + 6, x0 + 188, y_cur + 14], fill=col_a if es_hoy else None, outline=col_a, width=2)
            draw.text((x0 + 20, y_cur), vc._recortar(draw, etiqueta, f_hora, 152), fill=col_a if es_hoy else vc.COBALT_MUTED, font=f_hora)
            draw.text((x0 + 200, y_cur - 1), vc._recortar(draw, tit, f_row, w_full - (340 if cat else 224)), fill=vc.COBALT_TEXTO, font=f_row)
            if cat:
                cw = draw.textlength(cat, font=f_mini)
                draw.text((x0 + w_full - 20 - cw, y_cur + 2), cat, fill=vc.COBALT_MUTED, font=f_mini)
            draw.line([(x0 + 20, y_cur + 24), (x0 + w_full - 20, y_cur + 24)], fill=vc.COBALT_HATCH, width=1)
            y_cur += 29
            pintados += 1
        y_cur += 6

    if pintados == 0:
        draw.text((x0 + 20, y_ag + 74), "Día despejado — nada pendiente en calendario ni recordatorios.", fill=vc.COBALT_MUTED, font=f_med)

    # Banda discreta de alertas NO-trading
    if alertas_limpias:
        y_b = y_ag + h_ag + 10
        vc._dibujar_panel_grabado(
            draw, [x0, y_b, x0 + w_full, y_b + h_alerta],
            fill=vc.COBALT_PANEL_HI, outline=vc.COBALT_SOL, width=1, esquinas=False,
        )
        resumen_al = " · ".join(str(a.get("titulo") or "") for a in alertas_limpias[:2])
        draw.text((x0 + 18, y_b + 13), vc._recortar(draw, f"AVISO: {resumen_al}", f_row, w_full - 36), fill=vc.COBALT_SOL, font=f_row)

    vc._dibujar_pie_grabado(draw, vc.ANCHO, alto, margin, "LÁMINA MATUTINA")
    img.save(str(ruta), "PNG")
    return ruta


# ---------------------------------------------------------------------------
# 2. Tarjeta de Pulso de Mercado (Hero + Área Evolución + Divergente 7d + Señales)
# ---------------------------------------------------------------------------

def _es_polvo(pos: dict[str, Any]) -> bool:
    """True si la posición es residual (< 1 €) y no debe ocupar espacio visual."""
    if pos.get("referencia") or pos.get("clase_analisis") == "referencia":
        return False
    val = pos.get("valor_eur")
    if val is None:
        return False
    try:
        return float(val) < 1.0
    except (TypeError, ValueError):
        return False


def generar_tarjeta_analisis_v2(datos_analisis: dict, ruta_salida: Path | str) -> Path:
    """Panel visual de mercados: Hero + Evolución + Divergente 7d% + Fichas de acción."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    datos = datos_analisis or {}
    posiciones_raw = list(datos.get("posiciones") or [])
    posiciones = [p for p in posiciones_raw if not _es_polvo(p)]
    referencias = [p for p in posiciones if p.get("referencia") or p.get("clase_analisis") == "referencia"]
    activas = [p for p in posiciones if not (p.get("referencia") or p.get("clase_analisis") == "referencia")]

    comprar = [p for p in activas if str(p.get("veredicto") or "").lower() == "comprar"]
    vender = [p for p in activas if str(p.get("veredicto") or "").lower() == "vender"]
    mantener = [p for p in activas if str(p.get("veredicto") or "").lower() not in ("comprar", "vender")]
    cambios = [p for p in activas if p.get("cambio_veredicto")]

    cart = datos.get("cartera_resumen") or {}
    total_eur = cart.get("total_eur")
    pnl_eur = cart.get("pnl_eur")
    pnl_pct = cart.get("pnl_pct")
    ret_dia = datos.get("retorno_dia_pct")
    evo_pts = list(datos.get("evolucion_cartera") or [])

    creado = str(datos.get("creado") or "")[:10]
    modelo = str(datos.get("modelo") or "").strip()
    sub_parts = [x for x in (f"Corrida {creado}" if creado else "", modelo, f"{len(activas)} activos") if x]

    alto = 960
    img = Image.new("RGB", (vc.ANCHO, alto), vc.COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    vc._dibujar_fondo_grabado(draw, vc.ANCHO, alto, margin)
    vc._dibujar_cabecera_grabado(
        draw, vc.ANCHO, margin,
        kicker="VICTORIA · PULSO DE MERCADO // DATOS Y SEÑALES",
        titulo="Pulso de Mercado",
        subtitulo=" · ".join(sub_parts) or "Resumen diario de cartera y consejo",
    )
    if not vc._pegar_emblema_victoria(img, vc.ANCHO - margin - 104, margin + 24, size=84):
        vc._dibujar_emblema_cartera(draw, vc.ANCHO - margin - 62, margin + 68)

    x0 = margin + 28
    w_full = vc.ANCHO - 2 * margin - 56
    gap = 16

    f_lbl = vc._fuente(12, bold=True)
    f_hero = vc._fuente(40, bold=True)
    f_kpi = vc._fuente(22, bold=True)
    f_sec = vc._fuente(18, bold=True, serif=True)
    f_row = vc._fuente(14, bold=False)
    f_bold = vc._fuente(14, bold=True)
    f_mini = vc._fuente(12, bold=False)

    # --- ROW 1: Hero Cartera (izq 46%) + Evolución (der 54%) ---
    y1 = margin + 150
    h1 = 186
    w_hero = int(w_full * 0.45)
    w_evo = w_full - w_hero - gap
    x_evo = x0 + w_hero + gap

    vc._dibujar_panel_grabado(draw, [x0, y1, x0 + w_hero, y1 + h1], fill=vc.COBALT_PANEL_HI, outline=vc.COBALT_BORDE, width=2)
    draw.text((x0 + 20, y1 + 14), "PATRIMONIO TOTAL", fill=vc.COBALT_MUTED, font=f_lbl)
    draw.text((x0 + 20, y1 + 32), vc._fmt_eur(total_eur), fill=vc.COBALT_SOL, font=f_hero)

    if pnl_eur is not None:
        col_pnl = vc.COBALT_POSITIVO if float(pnl_eur) >= 0 else vc.COBALT_NEGATIVO
        sig = "+" if float(pnl_eur) >= 0 else ""
        pct_s = f" ({_fmt_pct(pnl_pct)})" if pnl_pct is not None else ""
        draw.text((x0 + 20, y1 + 84), f"P&L: {sig}{vc._fmt_eur(pnl_eur)}{pct_s}", fill=col_pnl, font=f_kpi)
    if ret_dia is not None:
        col_d = vc.COBALT_POSITIVO if float(ret_dia) >= 0 else vc.COBALT_NEGATIVO
        draw.text((x0 + 20, y1 + 114), f"Última sesión: {_fmt_pct(ret_dia)}", fill=col_d, font=f_bold)

    # Pills de veredicto abajo en el hero
    py_pill = y1 + 144
    pills = [
        (f"C: {len(comprar)}", vc.COBALT_POSITIVO),
        (f"M: {len(mantener)}", vc.COBALT_SOL),
        (f"V: {len(vender)}", vc.COBALT_NEGATIVO),
    ]
    px_p = x0 + 20
    for txt_p, col_p in pills:
        pw_p = 74
        draw.rectangle([px_p, py_pill, px_p + pw_p, py_pill + 26], fill=vc.COBALT_FONDO, outline=col_p, width=2)
        tw = draw.textlength(txt_p, font=f_bold)
        draw.text((px_p + (pw_p - tw) / 2, py_pill + 5), txt_p, fill=col_p, font=f_bold)
        px_p += pw_p + 10
    if cambios:
        draw.text((px_p + 4, py_pill + 6), f"{len(cambios)} cambio(s)", fill=vc.COBALT_CIELO_AZUL, font=f_mini)

    # Gráfica Evolución Bolsa (accion + materia, aislada de fondos/aportaciones)
    vc._dibujar_panel_grabado(draw, [x_evo, y1, x_evo + w_evo, y1 + h1], fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1)
    draw.text((x_evo + 18, y1 + 12), f"EVOLUCIÓN BOLSA ({len(evo_pts)} DÍAS)" if evo_pts else "EVOLUCIÓN BOLSA", fill=vc.COBALT_CIELO_AZUL, font=f_lbl)
    if len(evo_pts) >= 2:
        vals_e = [float(pt["valor"]) for pt in evo_pts if pt.get("valor") is not None]
        fecs_e = [str(pt.get("fecha") or "") for pt in evo_pts if pt.get("valor") is not None]
        if len(vals_e) >= 2:
            sube = vals_e[-1] >= vals_e[0]
            delta_p = ((vals_e[-1] - vals_e[0]) / vals_e[0] * 100.0) if vals_e[0] else 0.0
            dw_lbl = _fmt_pct(delta_p)
            tw_d = draw.textlength(dw_lbl, font=f_bold)
            draw.text((x_evo + w_evo - 18 - tw_d, y1 + 12), dw_lbl, fill=vc.COBALT_POSITIVO if sube else vc.COBALT_NEGATIVO, font=f_bold)
            _dibujar_grafica_linea(
                img, draw,
                (x_evo + 12, y1 + 34, x_evo + w_evo - 10, y1 + h1 - 10),
                vals_e, fecs_e,
                color_linea=vc.COBALT_POSITIVO if sube else vc.COBALT_NEGATIVO,
                color_area_rgba=(120, 236, 178, 38) if sube else (255, 118, 118, 38),
                linea_base=vals_e[0],
                fmt_y=lambda v: f"{v:,.0f}€".replace(",", "."),
            )
    else:
        draw.text((x_evo + 18, y1 + 82), "Aún recopilando histórico diario.", fill=vc.COBALT_MUTED, font=f_row)

    # --- ROW 2: Gráfica horizontal divergente Variación 7 días (%) ---
    y2 = y1 + h1 + 16
    h2 = 250
    vc._dibujar_panel_grabado(draw, [x0, y2, x0 + w_full, y2 + h2], fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1)
    draw.text((x0 + 20, y2 + 12), "VARIACIÓN 7 DÍAS (%) · TOP MOVERS", fill=vc.COBALT_CIELO_AZUL, font=f_lbl)
    lx_leg = x0 + w_full - 216
    f_leg = vc._fuente(11)
    for col_dot, lbl_dot in ((vc.COBALT_POSITIVO, "Compra"), (vc.COBALT_SOL, "Manten"), (vc.COBALT_NEGATIVO, "Venta")):
        draw.ellipse([lx_leg, y2 + 15, lx_leg + 7, y2 + 22], fill=col_dot)
        draw.text((lx_leg + 11, y2 + 12), lbl_dot, fill=vc.COBALT_MUTED, font=f_leg)
        lx_leg += int(draw.textlength(lbl_dot, font=f_leg)) + 24

    movers = [p for p in positions_with_var7(activas + referencias)]
    movers.sort(key=lambda p: float(p["var_7d_pct"]), reverse=True)
    if len(movers) > 10:
        # Top 5 subidas + Top 5 bajadas
        movers = movers[:5] + movers[-5:]
        movers.sort(key=lambda p: float(p["var_7d_pct"]), reverse=True)

    if movers:
        max_abs = max(max(abs(float(p["var_7d_pct"])) for p in movers), 1.0)
        x_label = x0 + 20
        x_center = x0 + 135 + (w_full - 220) // 2
        half_w = (w_full - 220) // 2 - 48
        y_m0 = y2 + 40
        row_step = min(20, max(16, (h2 - 52) // max(len(movers), 1)))

        draw.line([(x_center, y_m0 - 4), (x_center, y_m0 + row_step * len(movers))], fill=vc.COBALT_BORDE_SUAVE, width=1)
        for idx, p in enumerate(movers):
            ry = y_m0 + idx * row_step
            tk = str(p.get("ticker") or p.get("instrumento") or "—")
            v7 = float(p["var_7d_pct"])
            ver = str(p.get("veredicto") or "").lower()
            col_ver = vc.COBALT_POSITIVO if ver == "comprar" else (vc.COBALT_NEGATIVO if ver == "vender" else vc.COBALT_SOL)
            col_bar = vc.COBALT_POSITIVO if v7 >= 0 else vc.COBALT_NEGATIVO

            draw.ellipse([x_label, ry + 4, x_label + 7, ry + 11], fill=col_ver)
            draw.text((x_label + 13, ry), vc._recortar(draw, tk, f_bold, 88), fill=vc.COBALT_TEXTO, font=f_bold)

            bar_len = max(3, int(half_w * abs(v7) / max_abs))
            if v7 >= 0:
                draw.rectangle([x_center + 1, ry + 3, x_center + bar_len, ry + row_step - 5], fill=col_bar)
                draw.text((x_center + bar_len + 6, ry), _fmt_pct(v7), fill=col_bar, font=f_mini)
            else:
                draw.rectangle([x_center - bar_len, ry + 3, x_center - 1, ry + row_step - 5], fill=col_bar)
                lbl_v = _fmt_pct(v7)
                lw = draw.textlength(lbl_v, font=f_mini)
                draw.text((x_center - bar_len - lw - 6, ry), lbl_v, fill=col_bar, font=f_mini)

            # Peso % a la derecha
            peso = p.get("peso_pct")
            if peso is not None:
                ps = f"{float(peso):.1f}%"
                pw = draw.textlength(ps, font=f_mini)
                draw.text((x0 + w_full - 20 - pw, ry), ps, fill=vc.COBALT_MUTED, font=f_mini)
    else:
        draw.text((x0 + 20, y2 + 110), "Sin histórico de 7 días suficiente todavía.", fill=vc.COBALT_MUTED, font=f_row)

    # --- ROW 3: Señales accionables (COMPRA / VENTA) + Foco ---
    y3 = y2 + h2 + 16
    h3 = alto - y3 - margin - 100
    vc._dibujar_panel_grabado(draw, [x0, y3, x0 + w_full, y3 + h3], fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1)
    draw.text((x0 + 20, y3 + 12), "FOCO DEL DÍA · SEÑALES ACTIVAS Y CAMBIOS", fill=vc.COBALT_SOL, font=f_lbl)
    draw.line([(x0 + 20, y3 + 34), (x0 + w_full - 20, y3 + 34)], fill=vc.COBALT_BORDE_SUAVE, width=1)

    foco = list(cambios)
    for p in comprar + vender:
        if p not in foco:
            foco.append(p)
    foco.sort(key=lambda p: (
        0 if p.get("cambio_veredicto") else 1,
        0 if str(p.get("veredicto") or "").lower() == "vender" else 1,
        -abs(float(p.get("var_7d_pct") or 0.0)),
    ))

    yf = y3 + 44
    max_yf = y3 + h3 - 10
    if foco:
        for p in foco[:5]:
            if yf + 30 > max_yf:
                break
            tk = str(p.get("ticker") or p.get("instrumento") or "—")
            ver = str(p.get("veredicto") or "").lower()
            if ver == "comprar":
                badge, col_b = "COMPRA", vc.COBALT_POSITIVO
            elif ver == "vender":
                badge, col_b = "VENTA", vc.COBALT_NEGATIVO
            else:
                badge, col_b = "MANTEN", vc.COBALT_SOL

            draw.rectangle([x0 + 20, yf + 2, x0 + 96, yf + 22], fill=vc.COBALT_FONDO, outline=col_b, width=1)
            bw = draw.textlength(badge, font=vc._fuente(11, bold=True))
            draw.text((x0 + 20 + (76 - bw) / 2, yf + 5), badge, fill=col_b, font=vc._fuente(11, bold=True))

            v7_txt = _fmt_pct(p.get("var_7d_pct")) if p.get("var_7d_pct") is not None else ""
            cambio_txt = f" ({p['veredicto_anterior']}→)" if p.get("cambio_veredicto") and p.get("veredicto_anterior") else ""
            tit_tk = f"{tk}{cambio_txt}"
            draw.text((x0 + 108, yf + 3), vc._recortar(draw, tit_tk, f_bold, 155), fill=vc.COBALT_TEXTO, font=f_bold)
            if v7_txt:
                col_7 = vc.COBALT_POSITIVO if float(p.get("var_7d_pct") or 0) >= 0 else vc.COBALT_NEGATIVO
                draw.text((x0 + 266, yf + 3), v7_txt, fill=col_7, font=f_bold)

            mot = str(p.get("motivo") or p.get("error") or "").strip()
            draw.text((x0 + 340, yf + 4), vc._recortar(draw, mot, f_row, w_full - 360), fill=vc.COBALT_MUTED, font=f_row)
            draw.line([(x0 + 20, yf + 27), (x0 + w_full - 20, yf + 27)], fill=vc.COBALT_HATCH, width=1)
            yf += 32
    else:
        draw.text((x0 + 20, y3 + 68), "Sin señales activas de compra/venta hoy: todas en mantener.", fill=vc.COBALT_MUTED, font=f_row)

    # --- FOOTER BAND: Estables + Ref Cripto ---
    y_foot = y3 + h3 + 10
    h_foot = 40
    vc._dibujar_panel_grabado(draw, [x0, y_foot, x0 + w_full, y_foot + h_foot], fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1, esquinas=False)
    est_parts = []
    for p in mantener[:7]:
        tk = str(p.get("ticker") or p.get("instrumento") or "")
        v7 = _fmt_pct(p.get("var_7d_pct")) if p.get("var_7d_pct") is not None else ""
        est_parts.append(f"{tk} {v7}".strip())
    ref_parts = []
    for p in referencias[:3]:
        tk = str(p.get("ticker") or p.get("instrumento") or "").replace("-USD", "")
        v7 = _fmt_pct(p.get("var_7d_pct")) if p.get("var_7d_pct") is not None else ""
        ref_parts.append(f"{tk} {v7}".strip())
    linea_est = "MANTENER: " + (" · ".join(est_parts) if est_parts else "—")
    if ref_parts:
        linea_est += "   |   CRIPTO: " + " · ".join(ref_parts)
    draw.text((x0 + 18, y_foot + 12), vc._recortar(draw, linea_est, f_mini, w_full - 36), fill=vc.COBALT_MUTED, font=f_mini)

    vc._dibujar_pie_grabado(draw, vc.ANCHO, alto, margin, "PULSO DE MERCADO")
    img.save(str(ruta), "PNG")
    return ruta


def positions_with_var7(posiciones: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [p for p in posiciones if p.get("var_7d_pct") is not None]


# ---------------------------------------------------------------------------
# 3. Tarjeta 2×2 de Gráficas de Posiciones Clave (`card_movers.png`)
# ---------------------------------------------------------------------------

def seleccionar_posiciones_grafica(posiciones: list[dict[str, Any]], maximo: int = 4) -> list[dict[str, Any]]:
    """Elige las 4 posiciones más relevantes con serie histórica (>= 5 puntos)."""
    candidatas = [
        p for p in posiciones
        if not _es_polvo(p) and len(p.get("serie_precios") or []) >= 5
    ]

    def _prioridad(p: dict[str, Any]):
        es_ref = 1 if (p.get("referencia") or p.get("clase_analisis") == "referencia") else 0
        cambio = 0 if p.get("cambio_veredicto") else 1
        ver = str(p.get("veredicto") or "").lower()
        accionable = 0 if ver in ("comprar", "vender") else 1
        mag_7d = abs(float(p.get("var_7d_pct") or 0.0))
        return (es_ref, cambio, accionable, -mag_7d)

    candidatas.sort(key=_prioridad)
    return candidatas[:maximo]


def generar_tarjeta_movers(datos_analisis: dict, ruta_salida: Path | str) -> Path:
    """Cuadrícula 2×2 de gráficas reales (precio + SMA20) para las 4 posiciones clave."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    datos = datos_analisis or {}
    elegidas = seleccionar_posiciones_grafica(list(datos.get("posiciones") or []), maximo=4)
    creado = str(datos.get("creado") or "")[:10]

    alto = 804
    img = Image.new("RGB", (vc.ANCHO, alto), vc.COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    vc._dibujar_fondo_grabado(draw, vc.ANCHO, alto, margin)
    vc._dibujar_cabecera_grabado(
        draw, vc.ANCHO, margin,
        kicker="VICTORIA · GRÁFICAS DE POSICIONES CLAVE",
        titulo="Movimientos y Señales",
        subtitulo=f"Evolución de precio + SMA20 (línea azul discontinua) · {creado or 'última corrida'}",
    )
    if not vc._pegar_emblema_victoria(img, vc.ANCHO - margin - 104, margin + 24, size=84):
        vc._dibujar_emblema_estrella(draw, vc.ANCHO - margin - 62, margin + 68)

    x0 = margin + 28
    w_full = vc.ANCHO - 2 * margin - 56
    gap = 16
    col_w = (w_full - gap) // 2
    row_h = 256
    y_top = margin + 150

    f_tk = vc._fuente(22, bold=True, serif=True)
    f_badge = vc._fuente(11, bold=True)
    f_price = vc._fuente(20, bold=True)
    f_stat = vc._fuente(13, bold=True)
    f_mot = vc._fuente(12, bold=False)

    if not elegidas:
        vc._dibujar_panel_grabado(draw, [x0, y_top, x0 + w_full, y_top + 200], fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1)
        draw.text((x0 + 28, y_top + 76), "Sin histórico suficiente para pintar gráficas todavía.", fill=vc.COBALT_TEXTO, font=vc._fuente(20, bold=True, serif=True))
    else:
        for idx, p in enumerate(elegidas[:4]):
            col = idx % 2
            row = idx // 2
            px = x0 + col * (col_w + gap)
            py = y_top + row * (row_h + gap)

            ver = str(p.get("veredicto") or "mantener").lower()
            if ver == "comprar":
                badge, col_b, rgba_b = "COMPRA", vc.COBALT_POSITIVO, (120, 236, 178, 38)
            elif ver == "vender":
                badge, col_b, rgba_b = "VENTA", vc.COBALT_NEGATIVO, (255, 118, 118, 38)
            else:
                badge, col_b, rgba_b = "MANTEN", vc.COBALT_SOL, (255, 212, 48, 32)

            vc._dibujar_panel_grabado(
                draw, [px, py, px + col_w, py + row_h],
                fill=vc.COBALT_PANEL_HI if p.get("cambio_veredicto") else vc.COBALT_PANEL,
                outline=col_b, width=2 if p.get("cambio_veredicto") else 1,
                esquinas=False,
            )

            tk = str(p.get("ticker") or p.get("instrumento") or "—")
            draw.text((px + 16, py + 12), tk, fill=vc.COBALT_TEXTO, font=f_tk)

            bx = px + 16 + int(draw.textlength(tk, font=f_tk)) + 10
            draw.rectangle([bx, py + 15, bx + 68, py + 34], fill=vc.COBALT_FONDO, outline=col_b, width=1)
            bw = draw.textlength(badge, font=f_badge)
            draw.text((bx + (68 - bw) / 2, py + 18), badge, fill=col_b, font=f_badge)
            if p.get("cambio_veredicto"):
                draw.text((bx + 76, py + 18), "CAMBIO", fill=vc.COBALT_CIELO_AZUL, font=f_badge)

            mon = str(p.get("moneda") or "").upper()
            sim = "$" if mon == "USD" else ("€" if mon == "EUR" else "")
            precio_u = p.get("ultimo_precio")
            p_str = f"{_fmt_num(precio_u)} {sim}".strip() if precio_u is not None else "—"
            pw = draw.textlength(p_str, font=f_price)
            draw.text((px + col_w - 16 - pw, py + 12), p_str, fill=vc.COBALT_SOL, font=f_price)

            # Línea de métricas compacta
            v7 = p.get("var_7d_pct")
            v30 = p.get("var_30d_pct")
            pnl = p.get("pnl_pct")
            parts = []
            if v7 is not None:
                parts.append(f"7d: {_fmt_pct(v7)}")
            if v30 is not None:
                parts.append(f"30d: {_fmt_pct(v30)}")
            if pnl is not None:
                parts.append(f"P&L: {_fmt_pct(pnl)}")
            draw.text((px + 16, py + 42), "   ·   ".join(parts) or "Sin variaciones", fill=vc.COBALT_MUTED, font=f_stat)

            # Gráfica de precio + SMA20
            serie = list(p.get("serie_precios") or [])
            vals = [float(s["precio"]) for s in serie if s.get("precio") is not None]
            fecs = [str(s.get("fecha") or "") for s in serie if s.get("precio") is not None]
            sma_vals: list[float | None] = []
            for i in range(len(vals)):
                if i >= 19:
                    sma_vals.append(sum(vals[i - 19:i + 1]) / 20.0)
                else:
                    sma_vals.append(None)

            _dibujar_grafica_linea(
                img, draw,
                (px + 10, py + 64, px + col_w - 10, py + row_h - 46),
                vals, fecs,
                color_linea=col_b,
                color_area_rgba=rgba_b,
                sma=sma_vals,
                fmt_y=lambda v: _fmt_num(v, 1 if v >= 10 else 2),
            )

            # Motivo conciso en 2 líneas max
            draw.line([(px + 16, py + row_h - 40), (px + col_w - 16, py + row_h - 40)], fill=vc.COBALT_HATCH, width=1)
            mot = str(p.get("motivo") or p.get("error") or "").strip()
            lineas_m = _envolver_texto(draw, mot, f_mot, col_w - 32, max_lineas=2)
            for li, ltxt in enumerate(lineas_m):
                draw.text((px + 16, py + row_h - 35 + li * 15), ltxt, fill=vc.COBALT_MUTED, font=f_mot)

    vc._dibujar_pie_grabado(draw, vc.ANCHO, alto, margin, "LÁMINA DE GRÁFICAS")
    img.save(str(ruta), "PNG")
    return ruta


# ---------------------------------------------------------------------------
# 4. Postal Especial Engraving / Risograph (`card_postal.png`)
# ---------------------------------------------------------------------------

def _dibujar_motivo_postal(draw: ImageDraw.Draw, tema: str, cx: int, cy: int, color_prim, color_sec) -> None:
    t = (tema or "navidad").lower()
    if t == "navidad":
        # Copo / estrella de ocho puntas grabada
        for ang in range(0, 360, 45):
            rad = math.radians(ang)
            largo = 66 if ang % 90 == 0 else 46
            x2 = cx + int(largo * math.cos(rad))
            y2 = cy + int(largo * math.sin(rad))
            draw.line([(cx, cy), (x2, y2)], fill=color_prim, width=3 if ang % 90 == 0 else 2)
            if ang % 90 == 0:
                for off in (-24, 24):
                    rad_b = math.radians(ang + off)
                    bx = cx + int(38 * math.cos(rad))
                    by = cy + int(38 * math.sin(rad))
                    draw.line([(bx, by), (bx + int(16 * math.cos(rad_b)), by + int(16 * math.sin(rad_b)))], fill=color_sec, width=2)
        draw.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], fill=vc.COBALT_SOL, outline=vc.COBALT_TEXTO, width=2)
    elif t == "ano_nuevo":
        # Estallido de fuegos artificiales en grabado radial
        for ang in range(0, 360, 15):
            rad = math.radians(ang)
            r0 = 18 if ang % 30 == 0 else 26
            r1 = 68 if ang % 30 == 0 else 48
            draw.line(
                [(cx + int(r0 * math.cos(rad)), cy + int(r0 * math.sin(rad))),
                 (cx + int(r1 * math.cos(rad)), cy + int(r1 * math.sin(rad)))],
                fill=color_prim if ang % 30 == 0 else color_sec,
                width=2,
            )
            if ang % 30 == 0:
                dx = cx + int((r1 + 7) * math.cos(rad))
                dy = cy + int((r1 + 7) * math.sin(rad))
                draw.ellipse([dx - 3, dy - 3, dx + 3, dy + 3], fill=vc.COBALT_TEXTO)
    elif t == "reyes":
        # Tres estrellas de Oriente
        for ox, oy, r in ((-48, 8, 18), (0, -18, 28), (48, 8, 18)):
            sx, sy = cx + ox, cy + oy
            draw.polygon(
                [(sx, sy - r), (sx + r * 0.28, sy - r * 0.28), (sx + r, sy),
                 (sx + r * 0.28, sy + r * 0.28), (sx, sy + r), (sx - r * 0.28, sy + r * 0.28),
                 (sx - r, sy), (sx - r * 0.28, sy - r * 0.28)],
                fill=color_prim if ox == 0 else color_sec, outline=vc.COBALT_TEXTO,
            )
    elif t == "feria":
        # Arco de farolillos sevillanos geométricos
        for ox, oy, col in ((-54, 16, CORAL_FERIA), (-27, -14, vc.COBALT_TEXTO), (0, -24, CORAL_FERIA), (27, -14, VERDE_FERIA), (54, 16, CORAL_FERIA)):
            lx, ly = cx + ox, cy + oy
            draw.line([(lx, ly - 24), (lx, ly - 12)], fill=vc.COBALT_SOL, width=2)
            draw.ellipse([lx - 13, ly - 12, lx + 13, ly + 14], fill=col, outline=vc.COBALT_TEXTO, width=2)
            draw.line([(lx, ly + 14), (lx, ly + 22)], fill=vc.COBALT_SOL, width=2)
    elif t == "semana_santa":
        # Farol geométrico / estrella cálida de grabado
        draw.polygon([(cx, cy - 52), (cx + 28, cy - 10), (cx + 20, cy + 44), (cx - 20, cy + 44), (cx - 28, cy - 10)],
                     outline=vc.COBALT_SOL, fill=vc.COBALT_PANEL_HI, width=2)
        draw.ellipse([cx - 10, cy - 4, cx + 10, cy + 20], fill=vc.COBALT_SOL)
        draw.line([(cx, cy - 64), (cx, cy - 52)], fill=vc.COBALT_TEXTO, width=2)
        draw.line([(cx - 16, cy - 58), (cx + 16, cy - 58)], fill=vc.COBALT_TEXTO, width=2)
    elif t == "barca":
        # Escudo minimalista blaugrana en grabado
        draw.rectangle([cx - 56, cy - 48, cx + 56, cy + 48], fill=vc.COBALT_PANEL_HI, outline=GOLD_BARCA, width=3)
        for i in range(5):
            bx = cx - 48 + i * 20
            col_s = GARNET_BARCA if i % 2 == 0 else vc.COBALT_ACENTO
            draw.rectangle([bx, cy - 40, bx + 16, cy + 40], fill=col_s)
        draw.ellipse([cx - 18, cy - 18, cx + 18, cy + 18], fill=GOLD_BARCA, outline=vc.COBALT_FONDO, width=3)
    else:
        # Cumpleaños / celebración: anillos y destellos
        draw.ellipse([cx - 54, cy - 54, cx + 54, cy + 54], outline=color_sec, width=2)
        draw.ellipse([cx - 34, cy - 34, cx + 34, cy + 34], outline=color_prim, width=2)
        for ang in range(0, 360, 45):
            rad = math.radians(ang)
            dx = cx + int(44 * math.cos(rad))
            dy = cy + int(44 * math.sin(rad))
            draw.ellipse([dx - 4, dy - 4, dx + 4, dy + 4], fill=color_prim if ang % 90 == 0 else vc.COBALT_TEXTO)
        draw.polygon([(cx, cy - 18), (cx + 5, cy - 5), (cx + 18, cy), (cx + 5, cy + 5),
                      (cx, cy + 18), (cx - 5, cy + 5), (cx - 18, cy), (cx - 5, cy - 5)], fill=color_prim)


def generar_tarjeta_postal(datos_postal: dict, ruta_salida: Path | str) -> Path:
    """Genera una postal artística Engraving / Risograph para ocasiones especiales o partido del Barça."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    datos = datos_postal or {}
    tema = str(datos.get("tema") or "navidad").lower()
    titulo = str(datos.get("titulo") or "¡Feliz día!").strip()
    mensaje = str(datos.get("mensaje") or "").strip()
    subtitulo = str(datos.get("subtitulo") or "").strip()

    paletas = {
        "navidad": ("EDICIÓN NAVIDAD", vc.COBALT_SOL, vc.COBALT_CIELO_AZUL, vc.COBALT_PANEL_HI),
        "ano_nuevo": ("AÑO NUEVO", vc.COBALT_SOL, vc.COBALT_CIELO_AZUL, vc.COBALT_PANEL_HI),
        "reyes": ("DÍA DE REYES", vc.COBALT_SOL, vc.COBALT_CIELO_AZUL, vc.COBALT_PANEL_HI),
        "semana_santa": ("SEMANA SANTA · SEVILLA", vc.COBALT_SOL, PURPURA_SEMANA_SANTA, vc.COBALT_PANEL_HI),
        "feria": ("FERIA DE ABRIL · SEVILLA", CORAL_FERIA, VERDE_FERIA, (22, 16, 26)),
        "cumpleanos": ("DÍA ESPECIAL", vc.COBALT_SOL, vc.COBALT_POSITIVO, vc.COBALT_PANEL_HI),
        "barca": ("DÍA DE PARTIDO · FC BARCELONA", GOLD_BARCA, GARNET_BARCA, (10, 18, 52)),
    }
    kicker, c_prim, c_sec, c_panel = paletas.get(tema, paletas["cumpleanos"])

    alto = 620
    img = Image.new("RGB", (vc.ANCHO, alto), vc.COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    vc._dibujar_fondo_grabado(draw, vc.ANCHO, alto, margin)

    x0 = margin + 40
    y0 = margin + 40
    w_in = vc.ANCHO - 2 * (margin + 40)
    h_in = alto - 2 * (margin + 40) - 24
    vc._dibujar_panel_grabado(draw, [x0, y0, x0 + w_in, y0 + h_in], fill=c_panel, outline=c_prim, width=2)

    # Kicker centrado
    f_k = vc._fuente(14, bold=True)
    kw = draw.textlength(kicker, font=f_k)
    draw.text((vc.ANCHO // 2 - kw / 2, y0 + 26), kicker, fill=c_prim, font=f_k)

    # Motivo central
    _dibujar_motivo_postal(draw, tema, vc.ANCHO // 2, y0 + 136, c_prim, c_sec)

    # Título centrado
    f_tit = vc._fuente(38, bold=True, serif=True)
    tit_c = vc._recortar(draw, titulo, f_tit, w_in - 64)
    tw = draw.textlength(tit_c, font=f_tit)
    draw.text((vc.ANCHO // 2 - tw / 2, y0 + 232), tit_c, fill=vc.COBALT_TEXTO, font=f_tit)

    # Línea ornamental
    draw.line([(vc.ANCHO // 2 - 90, y0 + 288), (vc.ANCHO // 2 + 90, y0 + 288)], fill=c_prim, width=2)

    # Mensaje centrado (hasta 3 líneas)
    f_msg = vc._fuente(20, bold=False)
    if mensaje:
        lineas = _envolver_texto(draw, mensaje, f_msg, w_in - 110, max_lineas=3)
        ym = y0 + 312
        for ln in lineas:
            lw = draw.textlength(ln, font=f_msg)
            draw.text((vc.ANCHO // 2 - lw / 2, ym), ln, fill=vc.COBALT_TEXTO, font=f_msg)
            ym += 30

    if subtitulo:
        f_sub = vc._fuente(15, bold=True)
        sw = draw.textlength(subtitulo, font=f_sub)
        col_sub = c_prim if tema == "barca" else c_sec
        draw.text((vc.ANCHO // 2 - sw / 2, y0 + h_in - 42), subtitulo, fill=col_sub, font=f_sub)

    # Emblema pequeño arriba a la derecha
    vc._pegar_emblema_victoria(img, x0 + w_in - 74, y0 + 16, size=56)

    vc._dibujar_pie_grabado(draw, vc.ANCHO, alto, margin, "POSTAL DE VICTORIA")
    img.save(str(ruta), "PNG")
    return ruta


# ---------------------------------------------------------------------------
# 5. Wrapped Mensual Engraving (`card_wrapped.png`)
# ---------------------------------------------------------------------------

def generar_tarjeta_wrapped(datos_wrapped: dict, ruta_salida: Path | str) -> Path:
    """Lámina mensual de datos: Finanzas + Cartera (curva + mejor/peor + scorecard) + Cerebro."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    datos = datos_wrapped or {}
    mes = str(datos.get("mes") or datetime.now().strftime("%Y-%m"))
    try:
        anio_n, mes_n = int(mes[:4]), int(mes[5:7])
        mes_tit = f"{vc.MESES[mes_n - 1].capitalize()} {anio_n}"
    except Exception:
        mes_tit = mes

    fin = datos.get("finanzas") or {}
    cart = datos.get("cartera") or {}
    cer = datos.get("cerebro") or {}

    alto = 920
    img = Image.new("RGB", (vc.ANCHO, alto), vc.COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    vc._dibujar_fondo_grabado(draw, vc.ANCHO, alto, margin)
    vc._dibujar_cabecera_grabado(
        draw, vc.ANCHO, margin,
        kicker="VICTORIA · WRAPPED MENSUAL // TUS DATOS",
        titulo=f"Resumen de {mes_tit}",
        subtitulo="Economía personal · Cartera y señales · Segundo Cerebro y actividad",
    )
    if not vc._pegar_emblema_victoria(img, vc.ANCHO - margin - 104, margin + 24, size=84):
        vc._dibujar_emblema_estrella(draw, vc.ANCHO - margin - 62, margin + 68)

    x0 = margin + 28
    w_full = vc.ANCHO - 2 * margin - 56
    gap = 16

    f_lbl = vc._fuente(12, bold=True)
    f_hero = vc._fuente(36, bold=True)
    f_kpi = vc._fuente(22, bold=True)
    f_sec = vc._fuente(18, bold=True, serif=True)
    f_row = vc._fuente(14, bold=False)
    f_bold = vc._fuente(14, bold=True)
    f_mini = vc._fuente(12, bold=False)

    # --- BLOQUE 1: AVARICIA (Gastos + Delta + Top 4 Categorías) ---
    y1 = margin + 150
    h1 = 236
    w_f_izq = int(w_full * 0.42)
    w_f_der = w_full - w_f_izq - gap
    x_f_der = x0 + w_f_izq + gap

    vc._dibujar_panel_grabado(draw, [x0, y1, x0 + w_f_izq, y1 + h1], fill=vc.COBALT_PANEL_HI, outline=vc.COBALT_BORDE, width=2)
    draw.text((x0 + 20, y1 + 14), "01 · AVARICIA (MES)", fill=vc.COBALT_SOL, font=f_lbl)
    draw.text((x0 + 20, y1 + 36), vc._fmt_eur(fin.get("gasto_eur") or 0), fill=vc.COBALT_TEXTO, font=f_hero)
    delta = fin.get("delta_gasto_pct")
    if delta is not None:
        col_d = vc.COBALT_NEGATIVO if float(delta) > 0 else vc.COBALT_POSITIVO
        draw.text((x0 + 20, y1 + 84), f"vs mes anterior: {_fmt_pct(delta)}", fill=col_d, font=f_bold)
    bal = float(fin.get("balance_eur") or 0)
    col_b = vc.COBALT_POSITIVO if bal >= 0 else vc.COBALT_NEGATIVO
    draw.text((x0 + 20, y1 + 114), f"Ingresos: {vc._fmt_eur(fin.get('ingreso_eur') or 0)}", fill=vc.COBALT_MUTED, font=f_row)
    draw.text((x0 + 20, y1 + 138), f"Balance neto: {'+' if bal > 0 else ''}{vc._fmt_eur(bal)}", fill=col_b, font=f_bold)
    draw.text((x0 + 20, y1 + 184), f"{int(fin.get('movimientos') or 0)} movimiento(s) registrados", fill=vc.COBALT_MUTED, font=f_mini)

    vc._dibujar_panel_grabado(draw, [x_f_der, y1, x_f_der + w_f_der, y1 + h1], fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1)
    draw.text((x_f_der + 20, y1 + 14), "TOP CATEGORÍAS DE GASTO", fill=vc.COBALT_CIELO_AZUL, font=f_lbl)
    cats = fin.get("top_categorias") or []
    if cats:
        max_c = max(float(c.get("eur") or 0) for c in cats) or 1.0
        yc = y1 + 48
        for idx, c in enumerate(cats[:4]):
            nom = str(c.get("nombre") or "—")
            eur = float(c.get("eur") or 0)
            draw.text((x_f_der + 20, yc), vc._recortar(draw, nom, f_bold, 190), fill=vc.COBALT_TEXTO, font=f_bold)
            es = vc._fmt_eur(eur)
            ew = draw.textlength(es, font=f_bold)
            draw.text((x_f_der + w_f_der - 20 - ew, yc), es, fill=vc.COBALT_SOL if idx == 0 else vc.COBALT_MUTED, font=f_bold)
            vc._dibujar_barra_grabado(
                draw, x_f_der + 20, yc + 22, w_f_der - 40, 10, eur / max_c,
                color_fill=vc.COBALT_ACENTO if idx == 0 else vc.COBALT_CIELO_AZUL,
            )
            yc += 44
    else:
        draw.text((x_f_der + 20, y1 + 96), "Sin gastos categorizados este mes.", fill=vc.COBALT_MUTED, font=f_row)

    # --- BLOQUE 2: CARTERA Y TRADING (Curva + Mejor/Peor + Scorecard) ---
    y2 = y1 + h1 + 16
    h2 = 276
    vc._dibujar_panel_grabado(draw, [x0, y2, x0 + w_full, y2 + h2], fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1)
    draw.text((x0 + 20, y2 + 14), "02 · CARTERA Y ASESOR FINANCIERO", fill=vc.COBALT_CIELO_AZUL, font=f_lbl)

    w_c_izq = int(w_full * 0.44)
    if cart.get("total_eur") is not None:
        draw.text((x0 + 20, y2 + 40), vc._fmt_eur(cart["total_eur"]), fill=vc.COBALT_SOL, font=f_hero)
        pnl_e = cart.get("pnl_eur")
        pnl_p = cart.get("pnl_pct")
        if pnl_e is not None:
            col_p = vc.COBALT_POSITIVO if float(pnl_e) >= 0 else vc.COBALT_NEGATIVO
            sig = "+" if float(pnl_e) >= 0 else ""
            draw.text((x0 + 20, y2 + 88), f"P&L latente: {sig}{vc._fmt_eur(pnl_e)} ({_fmt_pct(pnl_p)})", fill=col_p, font=f_bold)
    else:
        draw.text((x0 + 20, y2 + 52), "Sin cartera valorada", fill=vc.COBALT_MUTED, font=f_kpi)

    mej = cart.get("mejor_activo")
    peo = cart.get("peor_activo")
    if mej:
        draw.text((x0 + 20, y2 + 132), f"Mejor del mes: {mej['ticker']} ({_fmt_pct(mej['var_pct'])})", fill=vc.COBALT_POSITIVO, font=f_bold)
    if peo:
        draw.text((x0 + 20, y2 + 158), f"Peor del mes:  {peo['ticker']} ({_fmt_pct(peo['var_pct'])})", fill=vc.COBALT_NEGATIVO, font=f_bold)
    sc_p = cart.get("scorecard_pct")
    sc_n = int(cart.get("scorecard_eval") or 0)
    sc_txt = f"Acierto Asesor: {_fmt_pct(sc_p, signo_siempre=False)} ({sc_n} eval.)" if sc_p is not None else "Acierto Asesor: sin datos"
    draw.text((x0 + 20, y2 + 196), sc_txt, fill=vc.COBALT_TEXTO, font=f_row)

    # Curva derecha del mes
    curva = cart.get("curva_mes") or []
    cx_g = x0 + w_c_izq + 10
    draw.line([(cx_g - 10, y2 + 38), (cx_g - 10, y2 + h2 - 18)], fill=vc.COBALT_BORDE_SUAVE, width=1)
    var_m = cart.get("var_mes_pct")
    lbl_curva = f"EVOLUCIÓN BOLSA DEL MES ({_fmt_pct(var_m)})" if var_m is not None else "EVOLUCIÓN BOLSA DEL MES"
    draw.text((cx_g + 10, y2 + 14), lbl_curva, fill=vc.COBALT_MUTED, font=f_lbl)
    if len(curva) >= 2:
        vals = [float(p["valor"]) for p in curva]
        fecs = [str(p["fecha"]) for p in curva]
        sube = vals[-1] >= vals[0]
        _dibujar_grafica_linea(
            img, draw,
            (cx_g + 8, y2 + 40, x0 + w_full - 14, y2 + h2 - 16),
            vals, fecs,
            color_linea=vc.COBALT_POSITIVO if sube else vc.COBALT_NEGATIVO,
            color_area_rgba=(120, 236, 178, 38) if sube else (255, 118, 118, 38),
            linea_base=vals[0],
            fmt_y=lambda v: f"{v:,.0f}€".replace(",", "."),
        )
    else:
        draw.text((cx_g + 16, y2 + 120), "Histórico del mes insuficiente.", fill=vc.COBALT_MUTED, font=f_row)

    # --- BLOQUE 3: CEREBRO Y HÁBITOS ---
    y3 = y2 + h2 + 16
    h3 = alto - y3 - margin - 52
    col3_w = (w_full - 2 * gap) // 3
    tarjetas_3 = [
        ("NOTAS OBSIDIAN", str(int(cer.get("notas_total") or 0)), f"+{int(cer.get('notas_mes') or 0)} actualizadas este mes", vc.COBALT_CIELO_AZUL),
        ("CHATS CONTIGO", str(int(cer.get("mensajes_usuario") or 0)), "Mensajes enviados en Telegram", vc.COBALT_SOL),
        ("CARTERA MES", _fmt_pct(cart.get("var_mes_pct")) if cart.get("var_mes_pct") is not None else "—", "Retorno en renta variable/mat.", vc.COBALT_POSITIVO),
    ]
    for idx, (tit3, val3, sub3, col3) in enumerate(tarjetas_3):
        tx = x0 + idx * (col3_w + gap)
        vc._dibujar_panel_grabado(draw, [tx, y3, tx + col3_w, y3 + h3], fill=vc.COBALT_PANEL, outline=vc.COBALT_BORDE_SUAVE, width=1, esquinas=False)
        draw.text((tx + 18, y3 + 14), tit3, fill=vc.COBALT_MUTED, font=f_lbl)
        draw.text((tx + 18, y3 + 40), val3, fill=col3, font=f_hero)
        draw.text((tx + 18, y3 + 96), vc._recortar(draw, sub3, f_mini, col3_w - 36), fill=vc.COBALT_MUTED, font=f_mini)

    vc._dibujar_pie_grabado(draw, vc.ANCHO, alto, margin, "WRAPPED MENSUAL")
    img.save(str(ruta), "PNG")
    return ruta
