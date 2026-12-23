"""Generación visual de tarjetas tipo infografía para Telegram Móvil (VictorIA).

Estética unificada: **Engraving / Risograph Edition**
- Papel negro tinta profundo (#07070A), blanco tiza (#F4F4EE) y azul cobalto eléctrico (#1C48FF).
- Marcos rectos de plancha de grabado, cenefa ajedrezada (*checkerboard*), textura scanline,
  barra de calibración espectral (cian-amarillo-naranja-rojo) y emblema grabado de VictorIA.
"""

from __future__ import annotations

import math
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ANCHO = 960
ALTO_CLIMA_3DIAS = 640
ALTO_CARTERA = 660
ALTO_FINANZAS = 660
ALTO_DEUDAS = 660
ALTO_LECTURAS = 660
ALTO_AGENDA = 640
ALTO_ANALISIS = 660
ALTO_RESUMEN = 780

# Paleta "Engraving / Risograph Edition"
COBALT_FONDO = (7, 7, 10)           # Negro tinta profundo
COBALT_HATCH = (22, 24, 32)         # Trama / scanline sutil
COBALT_PANEL = (12, 13, 18)         # Panel grabado oscuro
COBALT_PANEL_HI = (14, 24, 78)      # Panel destacado con baño cobalto eléctrico
COBALT_BORDE = (232, 232, 224)      # Línea blanca nítida de plancha
COBALT_BORDE_SUAVE = (68, 72, 86)   # Hairline gris grabado
COBALT_TEXTO = (244, 244, 238)      # Blanco tiza
COBALT_MUTED = (164, 168, 182)      # Gris claro legible
COBALT_ACENTO = (28, 72, 255)       # Azul cobalto eléctrico (#1C48FF)
COBALT_SOL = (255, 212, 48)         # Acento dorado puntual para el dato clave / sol
COBALT_SOL_LIGHT = (255, 236, 140)  # Amarillo suave
COBALT_CIELO_AZUL = (96, 178, 255)  # Cian / lluvia / secundario
COBALT_POSITIVO = (120, 236, 178)   # Verde menta serigráfico (ganancias)
COBALT_NEGATIVO = (255, 118, 118)   # Coral serigráfico (gastos / pérdidas)

EMBLEMA_RUTA = Path(__file__).resolve().parent / "assets" / "victoria_engraving.png"

MESES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")

RUTAS_SANS_BOLD = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]
RUTAS_SANS_REG = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
]
RUTAS_SERIF_BOLD = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "C:/Windows/Fonts/georgiab.ttf",
    "C:/Windows/Fonts/timesbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
RUTAS_SERIF_REG = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "C:/Windows/Fonts/georgia.ttf",
    "C:/Windows/Fonts/times.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _fuente(tam: int, bold: bool = False, serif: bool = False) -> ImageFont.ImageFont:
    """Busca una fuente del sistema (serif para grabado, sans para datos)."""
    if serif:
        rutas = RUTAS_SERIF_BOLD if bold else RUTAS_SERIF_REG
    else:
        rutas = RUTAS_SANS_BOLD if bold else RUTAS_SANS_REG
    for ruta in rutas:
        if os.path.exists(ruta):
            try:
                return ImageFont.truetype(ruta, tam)
            except OSError:
                continue
    try:
        return ImageFont.load_default(tam)
    except TypeError:
        return ImageFont.load_default()


def _recortar(draw: ImageDraw.Draw, texto: str, fuente, ancho_max: float) -> str:
    """Recorta texto con '…' si excede ancho_max píxeles."""
    texto = " ".join(str(texto or "").split())
    if not texto:
        return ""
    if draw.textlength(texto, font=fuente) <= ancho_max:
        return texto
    lo, hi = 0, len(texto)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if draw.textlength(texto[:mid].rstrip() + "…", font=fuente) <= ancho_max:
            lo = mid
        else:
            hi = mid - 1
    return texto[:lo].rstrip() + "…"


def _get(obj, key, default=None):
    """Lee atributo de objeto o clave de diccionario de forma segura."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _fmt_eur(valor) -> str:
    """Formatea un número o cadena en euros al estilo español (1.234,56 €)."""
    if valor is None:
        return "—"
    if isinstance(valor, str):
        s = valor.strip().replace("€", "").strip()
        if not s:
            return "—"
        try:
            num = float(s.replace(".", "").replace(",", ".")) if ("," in s and "." in s) else float(s.replace(",", "."))
        except ValueError:
            return f"{s} €"
    else:
        try:
            num = float(valor)
        except (TypeError, ValueError):
            return "—"
    s = f"{num:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{s} €"


# ---------------------------------------------------------------------------
# Primitivas "Engraving / Risograph Edition"
# ---------------------------------------------------------------------------

def _dibujar_fondo_grabado(draw: ImageDraw.Draw, ancho: int, alto: int, margin: int = 28):
    """Dibuja scanlines sutiles, marco recto, cenefa ajedrezada y barra espectral."""
    # 1) Scanlines horizontales sutiles en la banda de cabecera
    for y in range(margin + 8, margin + 136, 4):
        draw.line([(margin + 8, y), (ancho - margin - 8, y)], fill=COBALT_HATCH, width=1)

    # 2) Marco doble recto de plancha
    draw.rectangle([margin, margin, ancho - margin, alto - margin], outline=COBALT_BORDE, width=2)
    draw.rectangle([margin + 6, margin + 6, ancho - margin - 6, alto - margin - 6], outline=COBALT_BORDE_SUAVE, width=1)

    # 3) Cenefa ajedrezada (checkerboard) en los 4 tramos de esquina
    sq = 5
    for corner_x, corner_y, dx, dy in (
        (margin - 8, margin - 8, 1, 1),
        (ancho - margin + 3, margin - 8, -1, 1),
        (margin - 8, alto - margin + 3, 1, -1),
        (ancho - margin + 3, alto - margin + 3, -1, -1),
    ):
        for k in range(6):
            fill_sq = COBALT_TEXTO if k % 2 == 0 else COBALT_ACENTO
            px = corner_x + dx * k * (sq + 1)
            py = corner_y
            draw.rectangle([px, py, px + sq, py + sq], fill=fill_sq)
            px2 = corner_x
            py2 = corner_y + dy * k * (sq + 1)
            draw.rectangle([px2, py2, px2 + sq, py2 + sq], fill=fill_sq)

    # 4) Barra fina de calibración espectral en la línea superior del marco
    bar_x0 = margin + 52
    bar_w = ancho - 2 * margin - 104
    espectro = ((0, 184, 255), (255, 212, 0), (255, 106, 0), (255, 42, 42))
    seg_w = bar_w // len(espectro)
    for idx, col in enumerate(espectro):
        sx = bar_x0 + idx * seg_w
        ex = sx + seg_w if idx < len(espectro) - 1 else bar_x0 + bar_w
        draw.rectangle([sx, margin - 2, ex, margin + 1], fill=col)

    # 5) Marcas de registro en las 4 esquinas exteriores
    reg = 10
    corners = [
        (margin - 14, margin - 14),
        (ancho - margin + 14, margin - 14),
        (margin - 14, alto - margin + 14),
        (ancho - margin + 14, alto - margin + 14),
    ]
    for cx, cy in corners:
        draw.line([(cx - reg // 2, cy), (cx + reg // 2, cy)], fill=COBALT_MUTED, width=1)
        draw.line([(cx, cy - reg // 2), (cx, cy + reg // 2)], fill=COBALT_MUTED, width=1)


def _dibujar_cabecera_grabado(
    draw: ImageDraw.Draw,
    ancho: int,
    margin: int,
    kicker: str,
    titulo: str,
    subtitulo: str,
):
    """Cabecera editorial Engraving con separador doble y banda cobalto."""
    f_kicker = _fuente(14, bold=True, serif=False)
    f_titulo = _fuente(36, bold=True, serif=True)
    f_sub = _fuente(20, bold=False, serif=False)

    x0 = margin + 28
    # Pequeña pastilla cobalto eléctrica junto al kicker
    draw.rectangle([x0, margin + 25, x0 + 8, margin + 39], fill=COBALT_ACENTO)
    draw.text((x0 + 16, margin + 24), kicker.upper(), fill=COBALT_CIELO_AZUL, font=f_kicker)
    draw.text((x0, margin + 46), titulo, fill=COBALT_TEXTO, font=f_titulo)
    draw.text((x0, margin + 94), subtitulo, fill=COBALT_MUTED, font=f_sub)

    y_line = margin + 132
    draw.line([(x0, y_line), (ancho - margin - 28, y_line)], fill=COBALT_BORDE, width=2)
    draw.line([(x0, y_line + 4), (ancho - margin - 28, y_line + 4)], fill=COBALT_ACENTO, width=2)


def _dibujar_pie_grabado(draw: ImageDraw.Draw, ancho: int, alto: int, margin: int, etiqueta_izq: str):
    """Pie de página grabado con fecha en español y sello VictorIA."""
    f_pie = _fuente(14, bold=False, serif=False)
    f_marca = _fuente(14, bold=True, serif=True)
    x0 = margin + 28
    y_rule = alto - margin - 42
    draw.line([(x0, y_rule), (ancho - margin - 28, y_rule)], fill=COBALT_BORDE_SUAVE, width=1)

    momento = datetime.now()
    fecha_emision = f"{momento.day:02d} DE {MESES[momento.month - 1].upper()} · {momento.strftime('%H:%M')}"
    draw.text((x0, alto - margin - 30), f"{etiqueta_izq} · {fecha_emision}", fill=COBALT_MUTED, font=f_pie)
    marca = "VICTORIA · ENGRAVING EDITION"
    w_m = draw.textlength(marca, font=f_marca)
    draw.text((ancho - margin - 28 - w_m, alto - margin - 30), marca, fill=COBALT_SOL, font=f_marca)


def _dibujar_barra_grabado(
    draw: ImageDraw.Draw,
    x: int,
    y: int,
    w: int,
    h: int,
    fraccion: float,
    color_fill=COBALT_TEXTO,
):
    """Barra horizontal estilo grabado con rayado diagonal en el fondo vacío."""
    frac = max(0.0, min(1.0, float(fraccion)))
    draw.rectangle([x, y, x + w, y + h], fill=COBALT_FONDO, outline=COBALT_BORDE_SUAVE, width=1)
    for hx in range(x + 4, x + w, 8):
        draw.line([(hx, y + h - 1), (min(x + w - 1, hx + h), y + 1)], fill=COBALT_HATCH, width=1)
    fill_w = int(w * frac)
    if fill_w > 2:
        draw.rectangle([x, y, x + fill_w, y + h], fill=color_fill)


def _dibujar_panel_grabado(
    draw: ImageDraw.Draw,
    box: list[int],
    fill,
    outline,
    width: int = 1,
    esquinas: bool = True,
):
    """Panel rectangular nítido con marcas de registro en las esquinas."""
    x1, y1, x2, y2 = box
    draw.rectangle([x1, y1, x2, y2], fill=fill, outline=outline, width=width)
    if esquinas:
        tick = 7
        for cx, cy, dx, dy in ((x1, y1, 1, 1), (x2, y1, -1, 1), (x1, y2, 1, -1), (x2, y2, -1, -1)):
            draw.line([(cx, cy), (cx + dx * tick, cy)], fill=COBALT_TEXTO, width=2)
            draw.line([(cx, cy), (cx, cy + dy * tick)], fill=COBALT_TEXTO, width=2)


def _pegar_emblema_victoria(img: Image.Image, x: int, y: int, size: int = 86) -> bool:
    """Estampa el emblema grabado de VictorIA en tinta cobalto/blanco si el asset existe."""
    if not EMBLEMA_RUTA.exists():
        return False
    try:
        asset = Image.open(EMBLEMA_RUTA).convert("RGB")
        # Recorte cuadrado centrado para llenar todo el cuadro sin bandas laterales
        w, h = asset.size
        lado = min(w, h)
        left = (w - lado) // 2
        top = (h - lado) // 2
        asset = asset.crop((left, top, left + lado, top + lado))
        asset = asset.resize((size, size), Image.Resampling.LANCZOS)
        draw_s = ImageDraw.Draw(asset)
        draw_s.rectangle([0, 0, size - 1, size - 1], outline=COBALT_BORDE, width=2)
        draw_s.rectangle([2, 2, size - 3, size - 3], outline=COBALT_ACENTO, width=1)
        img.paste(asset, (x, y))
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Iconografía vectorial serigráfica (sin depender de emojis)
# ---------------------------------------------------------------------------

def _dibujar_sol(draw: ImageDraw.Draw, centro_x: int, centro_y: int, radio: int = 24, rayos: bool = True):
    """Sol en serigrafía amarilla vibrante con rayos geométricos."""
    draw.ellipse(
        [centro_x - radio, centro_y - radio, centro_x + radio, centro_y + radio],
        fill=COBALT_SOL,
        outline=COBALT_TEXTO,
        width=2,
    )
    if rayos:
        longitud_rayo = radio + 10
        dist_inicio = radio + 4
        for angulo in range(0, 360, 45):
            rad = math.radians(angulo)
            x1 = centro_x + int(dist_inicio * math.cos(rad))
            y1 = centro_y + int(dist_inicio * math.sin(rad))
            x2 = centro_x + int(longitud_rayo * math.cos(rad))
            y2 = centro_y + int(longitud_rayo * math.sin(rad))
            draw.line([(x1, y1), (x2, y2)], fill=COBALT_SOL, width=3)


def _dibujar_gota(draw: ImageDraw.Draw, x: int, y: int, r: int = 6):
    draw.ellipse([x - r, y, x + r, y + 2 * r], fill=COBALT_CIELO_AZUL)
    draw.polygon(
        [(x, y - r), (x - r * 0.85, y + r * 0.6), (x + r * 0.85, y + r * 0.6)],
        fill=COBALT_CIELO_AZUL,
    )


def _dibujar_viento(draw: ImageDraw.Draw, x: int, y: int):
    for salto, largo in enumerate((22, 16, 10)):
        draw.line([(x, y + salto * 6), (x + largo, y + salto * 6)], fill=COBALT_MUTED, width=2)


def _dibujar_nube_o_lluvia(
    draw: ImageDraw.Draw,
    x: int,
    y: int,
    llueve: bool = False,
    truena: bool = False,
    nieva: bool = False,
):
    draw.ellipse([x - 16, y - 8, x + 10, y + 16], fill=COBALT_MUTED)
    draw.ellipse([x, y - 16, x + 30, y + 14], fill=COBALT_TEXTO)
    draw.ellipse([x + 18, y - 6, x + 44, y + 16], fill=COBALT_MUTED)
    draw.rectangle([x - 12, y + 2, x + 40, y + 18], fill=COBALT_MUTED)
    if llueve and not nieva:
        for offset in (0, 14, 28):
            gx = x + offset
            draw.line([(gx, y + 24), (gx - 4, y + 34)], fill=COBALT_CIELO_AZUL, width=2)
    if nieva:
        for offset in (2, 16, 30):
            draw.ellipse([x + offset - 2, y + 26, x + offset + 2, y + 30], fill=COBALT_TEXTO)
    if truena:
        draw.polygon(
            [(x + 12, y + 22), (x + 24, y + 34), (x + 17, y + 34), (x + 8, y + 48)],
            fill=COBALT_SOL,
        )


def _dibujar_emblema_cartera(draw: ImageDraw.Draw, cx: int, cy: int, r: int = 28):
    """Emblema grabado: círculo doble con tendencia ascendente."""
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=COBALT_BORDE, width=2, fill=COBALT_PANEL_HI)
    draw.ellipse([cx - r + 5, cy - r + 5, cx + r - 5, cy + r - 5], outline=COBALT_CIELO_AZUL, width=1)
    pts = [(cx - 14, cy + 10), (cx - 4, cy + 2), (cx + 3, cy + 6), (cx + 14, cy - 10)]
    draw.line(pts, fill=COBALT_SOL, width=3)
    draw.polygon([(cx + 14, cy - 10), (cx + 7, cy - 9), (cx + 13, cy - 3)], fill=COBALT_SOL)


def _dibujar_emblema_finanzas(draw: ImageDraw.Draw, cx: int, cy: int, r: int = 28):
    """Emblema grabado: monedas apiladas en blanco tiza y oro."""
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=COBALT_BORDE, width=2, fill=COBALT_PANEL_HI)
    for dy, color in ((10, COBALT_MUTED), (3, COBALT_TEXTO), (-4, COBALT_SOL)):
        draw.ellipse([cx - 14, cy + dy - 5, cx + 14, cy + dy + 5], outline=color, width=2)


def _dibujar_emblema_estrella(draw: ImageDraw.Draw, cx: int, cy: int, r: int = 28):
    """Estrella de brújula grabada de 4 puntas."""
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=COBALT_BORDE, width=2, fill=COBALT_PANEL_HI)
    draw.polygon(
        [
            (cx, cy - 18), (cx + 5, cy - 5),
            (cx + 18, cy), (cx + 5, cy + 5),
            (cx, cy + 18), (cx - 5, cy + 5),
            (cx - 18, cy), (cx - 5, cy - 5),
        ],
        fill=COBALT_SOL,
        outline=COBALT_TEXTO,
    )


# ---------------------------------------------------------------------------
# 1. Tarjeta de Clima (3 días vista)
# ---------------------------------------------------------------------------

def generar_tarjeta_clima(datos_clima: dict, ruta_salida: Path | str) -> Path:
    """Genera la tarjeta del tiempo a 3 días vista en estilo Engraving / Risograph."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    img = Image.new("RGB", (ANCHO, ALTO_CLIMA_3DIAS), COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    _dibujar_fondo_grabado(draw, ANCHO, ALTO_CLIMA_3DIAS, margin)

    lugar = datos_clima.get("lugar") or "Linköping"
    dias = datos_clima.get("dias") or []

    _dibujar_cabecera_grabado(
        draw, ANCHO, margin,
        kicker="VICTORIA · ENGRAVING EDITION // PREVISIÓN",
        titulo="El Tiempo a 3 Días Vista",
        subtitulo=f"Localización: {lugar}",
    )
    _dibujar_sol(draw, ANCHO - margin - 62, margin + 68, radio=24, rayos=True)

    f_tag = _fuente(15, bold=True)
    f_dia_nombre = _fuente(22, bold=True, serif=True)
    f_dia_temp = _fuente(42, bold=True)
    f_dia_desc = _fuente(18, bold=False)
    f_stat = _fuente(16, bold=False)

    col_w = (ANCHO - 2 * margin - 56 - 32) // 3
    col_gap = 16
    start_x = margin + 28
    y_card = margin + 156
    alto_panel_dia = 370

    dias_3 = dias[:3] if len(dias) >= 3 else dias
    etiquetas_dias = ["HOY", "MAÑANA", "PASADO MAÑANA"]

    for i, dia in enumerate(dias_3):
        cx = start_x + i * (col_w + col_gap)
        panel_rect = [cx, y_card, cx + col_w, y_card + alto_panel_dia]

        es_hoy = (i == 0)
        fill_panel = COBALT_PANEL_HI if es_hoy else COBALT_PANEL
        outline_panel = COBALT_BORDE if es_hoy else COBALT_BORDE_SUAVE
        _dibujar_panel_grabado(draw, panel_rect, fill=fill_panel, outline=outline_panel, width=2 if es_hoy else 1)

        nombre_dia = str(_get(dia, "dia_semana", f"Día {i+1}") or f"Día {i+1}").upper()
        tag_dia = etiquetas_dias[i] if i < len(etiquetas_dias) else nombre_dia

        draw.text((cx + 20, y_card + 18), tag_dia, fill=COBALT_SOL if es_hoy else COBALT_MUTED, font=f_tag)
        draw.text((cx + 20, y_card + 40), nombre_dia.capitalize(), fill=COBALT_TEXTO, font=f_dia_nombre)

        t_max = round(_get(dia, "t_max", 0) or 0)
        t_min = round(_get(dia, "t_min", 0) or 0)
        desc = _get(dia, "descripcion", None) or "sin dato"
        lluvia = _get(dia, "prob_lluvia", None)
        viento = round(_get(dia, "viento_kmh", 0) or 0)

        d_lower = str(desc).lower()
        icon_y = y_card + 118
        icon_x = cx + col_w - 55
        if desc == "sin dato":
            pass
        elif "tormenta" in d_lower:
            _dibujar_nube_o_lluvia(draw, icon_x - 10, icon_y - 12, llueve=True, truena=True)
        elif "nieve" in d_lower or "nevad" in d_lower:
            _dibujar_nube_o_lluvia(draw, icon_x - 10, icon_y - 12, nieva=True)
        elif "lluvia" in d_lower or "chubasco" in d_lower:
            _dibujar_nube_o_lluvia(draw, icon_x - 10, icon_y - 10, llueve=True)
        elif "nube" in d_lower or "nublado" in d_lower:
            _dibujar_sol(draw, icon_x - 12, icon_y - 12, radio=14, rayos=False)
            _dibujar_nube_o_lluvia(draw, icon_x - 4, icon_y, llueve=False)
        else:
            _dibujar_sol(draw, icon_x - 8, icon_y - 5, radio=18, rayos=True)

        draw.text((cx + 20, y_card + 92), f"{t_max}°", fill=COBALT_SOL if es_hoy else COBALT_TEXTO, font=f_dia_temp)
        draw.text((cx + 20, y_card + 148), f"Mínima {t_min}°C", fill=COBALT_MUTED, font=f_dia_desc)

        draw.line([(cx + 20, y_card + 188), (cx + col_w - 20, y_card + 188)], fill=COBALT_BORDE_SUAVE, width=1)

        draw.text((cx + 20, y_card + 204), "Condición", fill=COBALT_MUTED, font=f_stat)
        draw.text((cx + 20, y_card + 228), _recortar(draw, desc, f_dia_desc, col_w - 40), fill=COBALT_TEXTO, font=f_dia_desc)

        llueve_probable = lluvia is not None and lluvia > 30
        _dibujar_gota(draw, cx + 26, y_card + 270, r=6)
        draw.text(
            (cx + 44, y_card + 266),
            "sin dato" if lluvia is None else f"{lluvia}%",
            fill=COBALT_SOL_LIGHT if llueve_probable else COBALT_TEXTO,
            font=f_stat,
        )
        _dibujar_viento(draw, cx + 22, y_card + 298)
        draw.text((cx + 44, y_card + 302), f"{viento} km/h", fill=COBALT_TEXTO, font=f_stat)

    _dibujar_pie_grabado(draw, ANCHO, ALTO_CLIMA_3DIAS, margin, "SERIGRAFÍA METEOROLÓGICA")
    img.save(str(ruta), "PNG")
    return ruta


# ---------------------------------------------------------------------------
# 2. Tarjeta de Cartera (Engraving / Risograph)
# ---------------------------------------------------------------------------

def generar_tarjeta_cartera(datos_cartera: dict, ruta_salida: Path | str) -> Path:
    """Genera la tarjeta de Cartera e Inversiones en estilo Engraving / Risograph."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    img = Image.new("RGB", (ANCHO, ALTO_CARTERA), COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    _dibujar_fondo_grabado(draw, ANCHO, ALTO_CARTERA, margin)
    _dibujar_cabecera_grabado(
        draw, ANCHO, margin,
        kicker="VICTORIA · ENGRAVING EDITION // INVERSIONES",
        titulo="Resumen de Cartera",
        subtitulo="Patrimonio consolidado y peso por activo",
    )
    _dibujar_emblema_cartera(draw, ANCHO - margin - 62, margin + 68)

    f_lbl = _fuente(15, bold=True)
    f_hero = _fuente(48, bold=True)
    f_badge = _fuente(20, bold=True)
    f_sec = _fuente(20, bold=True, serif=True)
    f_row = _fuente(17, bold=False)
    f_val = _fuente(17, bold=True)

    total_eur = datos_cartera.get("total_eur")
    coste_eur = datos_cartera.get("coste_eur")
    pnl_eur = datos_cartera.get("pnl_eur")
    pnl_pct = datos_cartera.get("pnl_pct")
    posiciones = datos_cartera.get("posiciones") or []
    reparto = (datos_cartera.get("reparto") or {}).get("base", {}).get("clases") or datos_cartera.get("clases") or []

    x0 = margin + 28
    y_kpi = margin + 154
    w_full = ANCHO - 2 * margin - 56
    _dibujar_panel_grabado(draw, [x0, y_kpi, x0 + w_full, y_kpi + 114], fill=COBALT_PANEL_HI, outline=COBALT_BORDE, width=2)

    draw.text((x0 + 24, y_kpi + 14), "PATRIMONIO TOTAL", fill=COBALT_MUTED, font=f_lbl)
    draw.text((x0 + 24, y_kpi + 38), _fmt_eur(total_eur), fill=COBALT_SOL, font=f_hero)

    x_stat = x0 + 470
    draw.line([(x_stat - 24, y_kpi + 18), (x_stat - 24, y_kpi + 96)], fill=COBALT_BORDE_SUAVE, width=1)
    if pnl_eur is not None:
        signo = "+" if float(pnl_eur) >= 0 else ""
        color_pnl = COBALT_POSITIVO if float(pnl_eur) >= 0 else COBALT_NEGATIVO
        pct_txt = f" ({signo}{float(pnl_pct):.2f}%)" if pnl_pct is not None else ""
        draw.text((x_stat, y_kpi + 16), "RENTABILIDAD LATENTE", fill=COBALT_MUTED, font=f_lbl)
        draw.text((x_stat, y_kpi + 38), f"{signo}{_fmt_eur(pnl_eur)}{pct_txt}", fill=color_pnl, font=f_badge)
    else:
        draw.text((x_stat, y_kpi + 16), "POSICIONES ACTIVAS", fill=COBALT_MUTED, font=f_lbl)
        draw.text((x_stat, y_kpi + 38), f"{len(posiciones)} instrumentos", fill=COBALT_TEXTO, font=f_badge)

    sub_kpi = f"Coste: {_fmt_eur(coste_eur)} · {len(posiciones)} posiciones" if coste_eur is not None else f"{len(posiciones)} posiciones en cartera"
    draw.text((x_stat, y_kpi + 76), sub_kpi, fill=COBALT_MUTED, font=f_row)

    gap = 18
    col_w = (w_full - gap) // 2
    y_body = y_kpi + 132
    h_body = 264

    _dibujar_panel_grabado(draw, [x0, y_body, x0 + col_w, y_body + h_body], fill=COBALT_PANEL, outline=COBALT_BORDE_SUAVE, width=1)
    draw.text((x0 + 20, y_body + 16), "Principales Posiciones", fill=COBALT_TEXTO, font=f_sec)
    draw.line([(x0 + 20, y_body + 46), (x0 + col_w - 20, y_body + 46)], fill=COBALT_BORDE_SUAVE, width=1)

    y_r = y_body + 58
    if posiciones:
        for idx, p in enumerate(posiciones[:5]):
            nombre = p.get("nombre") or p.get("instrumento") or "—"
            peso = p.get("peso")
            valor = p.get("valor_eur")
            draw.text((x0 + 20, y_r), _recortar(draw, nombre, f_row, col_w - 210), fill=COBALT_TEXTO, font=f_row)
            val_str = f"{peso}% · {_fmt_eur(valor)}" if peso is not None and valor is not None else (
                f"{peso}%" if peso is not None else _fmt_eur(valor)
            )
            vw = draw.textlength(val_str, font=f_val)
            draw.text((x0 + col_w - 20 - vw, y_r), val_str, fill=COBALT_SOL if idx == 0 else COBALT_MUTED, font=f_val)
            frac = (float(str(peso).replace(",", ".")) / 100.0) if peso is not None else 0.0
            _dibujar_barra_grabado(draw, x0 + 20, y_r + 24, col_w - 40, 8, frac, color_fill=COBALT_ACENTO if idx == 0 else COBALT_TEXTO)
            y_r += 40
    else:
        draw.text((x0 + 20, y_r + 12), "Sin posiciones abiertas registradas.", fill=COBALT_MUTED, font=f_row)

    x_der = x0 + col_w + gap
    _dibujar_panel_grabado(draw, [x_der, y_body, x_der + col_w, y_body + h_body], fill=COBALT_PANEL, outline=COBALT_BORDE_SUAVE, width=1)
    draw.text((x_der + 20, y_body + 16), "Distribución por Clase", fill=COBALT_TEXTO, font=f_sec)
    draw.line([(x_der + 20, y_body + 46), (x_der + col_w - 20, y_body + 46)], fill=COBALT_BORDE_SUAVE, width=1)

    y_c = y_body + 58
    if reparto:
        for idx, cl in enumerate(reparto[:5]):
            nombre = cl.get("nombre") or cl.get("clase") or "—"
            peso = cl.get("peso", 0)
            valor = cl.get("valor_eur")
            draw.text((x_der + 20, y_c), _recortar(draw, str(nombre).capitalize(), f_row, col_w - 205), fill=COBALT_TEXTO, font=f_row)
            val_str = f"{peso}% · {_fmt_eur(valor)}" if valor is not None else f"{peso}%"
            vw = draw.textlength(val_str, font=f_val)
            draw.text((x_der + col_w - 20 - vw, y_c), val_str, fill=COBALT_CIELO_AZUL if idx > 0 else COBALT_TEXTO, font=f_val)
            frac = float(str(peso).replace(",", ".")) / 100.0
            _dibujar_barra_grabado(draw, x_der + 20, y_c + 24, col_w - 40, 8, frac, color_fill=COBALT_CIELO_AZUL if idx > 0 else COBALT_ACENTO)
            y_c += 40
    else:
        draw.text((x_der + 20, y_c + 12), "Sin desglose por clase disponible.", fill=COBALT_MUTED, font=f_row)

    _dibujar_pie_grabado(draw, ANCHO, ALTO_CARTERA, margin, "LÁMINA DE CARTERA")
    img.save(str(ruta), "PNG")
    return ruta


# ---------------------------------------------------------------------------
# 3. Tarjeta de Finanzas (Engraving / Risograph)
# ---------------------------------------------------------------------------

def generar_tarjeta_finanzas(datos_finanzas: dict, ruta_salida: Path | str) -> Path:
    """Genera la tarjeta resumen de Finanzas Personales en estilo Engraving / Risograph."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    img = Image.new("RGB", (ANCHO, ALTO_FINANZAS), COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    mes = datos_finanzas.get("mes") or datetime.now().strftime("%Y-%m")
    resumen = datos_finanzas.get("resumen_mes_eur") or {}
    ingresos = float(resumen.get("ingreso", 0.0) or 0.0)
    gastos = float(resumen.get("gasto", 0.0) or 0.0)
    balance = ingresos - gastos
    cuentas = datos_finanzas.get("cuentas") or []
    movs = datos_finanzas.get("ultimos_movimientos") or []

    _dibujar_fondo_grabado(draw, ANCHO, ALTO_FINANZAS, margin)
    _dibujar_cabecera_grabado(
        draw, ANCHO, margin,
        kicker="VICTORIA · ENGRAVING EDITION // FINANZAS",
        titulo="Balance de Finanzas",
        subtitulo=f"Periodo activo: {mes} · {len(cuentas)} cuenta(s)",
    )
    _dibujar_emblema_finanzas(draw, ANCHO - margin - 62, margin + 68)

    f_lbl = _fuente(14, bold=True)
    f_kpi = _fuente(32, bold=True)
    f_sec = _fuente(20, bold=True, serif=True)
    f_row = _fuente(17, bold=False)
    f_val = _fuente(17, bold=True)

    x0 = margin + 28
    w_full = ANCHO - 2 * margin - 56
    y_kpi = margin + 154
    col3_gap = 16
    col3_w = (w_full - 2 * col3_gap) // 3

    kpis = [
        ("INGRESOS DEL MES", _fmt_eur(ingresos), COBALT_POSITIVO, False),
        ("GASTOS DEL MES", _fmt_eur(gastos), COBALT_NEGATIVO, False),
        ("BALANCE NETO", ("+" if balance > 0 else "") + _fmt_eur(balance), COBALT_SOL, True),
    ]
    for i, (lbl, val, col, hi) in enumerate(kpis):
        kx = x0 + i * (col3_w + col3_gap)
        _dibujar_panel_grabado(
            draw,
            [kx, y_kpi, kx + col3_w, y_kpi + 96],
            fill=COBALT_PANEL_HI if hi else COBALT_PANEL,
            outline=COBALT_BORDE if hi else COBALT_BORDE_SUAVE,
            width=2 if hi else 1,
        )
        draw.text((kx + 18, y_kpi + 14), lbl, fill=COBALT_MUTED, font=f_lbl)
        draw.text((kx + 18, y_kpi + 42), val, fill=col, font=f_kpi)

    y_body = y_kpi + 116
    h_body = 280
    _dibujar_panel_grabado(draw, [x0, y_body, x0 + w_full, y_body + h_body], fill=COBALT_PANEL, outline=COBALT_BORDE_SUAVE, width=1)
    draw.text((x0 + 22, y_body + 16), "Últimos Movimientos", fill=COBALT_TEXTO, font=f_sec)
    draw.line([(x0 + 22, y_body + 46), (x0 + w_full - 22, y_body + 46)], fill=COBALT_BORDE_SUAVE, width=1)

    y_r = y_body + 60
    if movs:
        for m in movs[:6]:
            fecha = str(m.get("fecha", ""))[-5:]
            nota = m.get("nota") or m.get("categoria") or "Movimiento"
            cat = m.get("categoria") or m.get("cuenta") or ""
            tipo = m.get("tipo", "gasto")
            imp = float(m.get("importe_eur", 0) or 0)
            signo = "+" if tipo == "ingreso" else "-"
            col_imp = COBALT_POSITIVO if tipo == "ingreso" else COBALT_NEGATIVO

            draw.text((x0 + 22, y_r), fecha, fill=COBALT_MUTED, font=f_row)
            draw.text((x0 + 96, y_r), _recortar(draw, nota, f_row, 430), fill=COBALT_TEXTO, font=f_row)
            if cat:
                draw.text((x0 + 540, y_r), _recortar(draw, cat, f_row, 160), fill=COBALT_MUTED, font=f_row)
            imp_s = f"{signo}{_fmt_eur(imp)}"
            iw = draw.textlength(imp_s, font=f_val)
            draw.text((x0 + w_full - 22 - iw, y_r), imp_s, fill=col_imp, font=f_val)
            draw.line([(x0 + 22, y_r + 28), (x0 + w_full - 22, y_r + 28)], fill=COBALT_HATCH, width=1)
            y_r += 37
    else:
        draw.text((x0 + 22, y_r + 16), "Todavía no hay movimientos registrados este mes.", fill=COBALT_TEXTO, font=f_row)
        draw.text(
            (x0 + 22, y_r + 48),
            "Prueba en Telegram: «apunta un gasto de 4,50 € en café» para estrenarlo.",
            fill=COBALT_MUTED,
            font=f_row,
        )

    _dibujar_pie_grabado(draw, ANCHO, ALTO_FINANZAS, margin, "LÁMINA DE FINANZAS")
    img.save(str(ruta), "PNG")
    return ruta


# ---------------------------------------------------------------------------
# 4. Tarjeta Resumen Unificada 2x2 (Cartera + Finanzas + Clima + Agenda)
# ---------------------------------------------------------------------------

def generar_tarjeta_resumen(datos: dict, ruta_salida: Path | str) -> Path:
    """Genera una lámina 2x2 Engraving / Risograph con el estado completo de VictorIA."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    img = Image.new("RGB", (ANCHO, ALTO_RESUMEN), COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    _dibujar_fondo_grabado(draw, ANCHO, ALTO_RESUMEN, margin)
    _dibujar_cabecera_grabado(
        draw, ANCHO, margin,
        kicker="VICTORIA · ENGRAVING EDITION // PARTE GENERAL",
        titulo="Panel Resumen de VictorIA",
        subtitulo="Cartera · Finanzas · Clima · Agenda y Obsidian",
    )
    if not _pegar_emblema_victoria(img, ANCHO - margin - 106, margin + 22, size=88):
        _dibujar_emblema_estrella(draw, ANCHO - margin - 62, margin + 68)

    f_tag = _fuente(14, bold=True)
    f_sec = _fuente(22, bold=True, serif=True)
    f_big = _fuente(34, bold=True)
    f_row = _fuente(16, bold=False)
    f_val = _fuente(16, bold=True)

    x0 = margin + 28
    w_full = ANCHO - 2 * margin - 56
    gap = 18
    col_w = (w_full - gap) // 2
    row_h = 250
    y1 = margin + 154
    y2 = y1 + row_h + gap

    def panel(px, py, kicker, titulo, hi=False):
        _dibujar_panel_grabado(
            draw,
            [px, py, px + col_w, py + row_h],
            fill=COBALT_PANEL_HI if hi else COBALT_PANEL,
            outline=COBALT_BORDE if hi else COBALT_BORDE_SUAVE,
            width=2 if hi else 1,
        )
        draw.text((px + 20, py + 16), kicker, fill=COBALT_SOL if hi else COBALT_CIELO_AZUL, font=f_tag)
        draw.text((px + 20, py + 36), titulo, fill=COBALT_TEXTO, font=f_sec)
        draw.line([(px + 20, py + 68), (px + col_w - 20, py + 68)], fill=COBALT_BORDE_SUAVE, width=1)

    cartera = datos.get("cartera") or {}
    panel(x0, y1, "01 · INVERSIONES", "Cartera", hi=True)
    draw.text((x0 + 20, y1 + 80), _fmt_eur(cartera.get("total_eur")), fill=COBALT_SOL, font=f_big)
    pnl_eur = cartera.get("pnl_eur")
    pnl_pct = cartera.get("pnl_pct")
    if pnl_eur is not None:
        signo = "+" if float(pnl_eur) >= 0 else ""
        col_p = COBALT_POSITIVO if float(pnl_eur) >= 0 else COBALT_NEGATIVO
        pct_s = f" ({signo}{float(pnl_pct):.1f}%)" if pnl_pct is not None else ""
        draw.text((x0 + 20, y1 + 124), f"P&L: {signo}{_fmt_eur(pnl_eur)}{pct_s}", fill=col_p, font=f_val)
    pos = cartera.get("posiciones") or []
    draw.text((x0 + 20, y1 + 154), f"{len(pos)} posiciones activas", fill=COBALT_MUTED, font=f_row)
    top_names = ", ".join((p.get("instrumento") or p.get("nombre") or "") for p in pos[:4])
    if top_names:
        draw.text((x0 + 20, y1 + 182), _recortar(draw, f"Top: {top_names}", f_row, col_w - 40), fill=COBALT_TEXTO, font=f_row)
    if cartera.get("fecha"):
        draw.text((x0 + 20, y1 + 214), f"Valoración: {cartera['fecha']}", fill=COBALT_MUTED, font=f_row)

    fin = datos.get("finanzas") or {}
    x_der = x0 + col_w + gap
    panel(x_der, y1, "02 · ECONOMÍA", "Finanzas del Mes")
    res_f = fin.get("resumen_mes_eur") or {}
    ing = float(res_f.get("ingreso", 0) or 0)
    gas = float(res_f.get("gasto", 0) or 0)
    bal = ing - gas
    draw.text((x_der + 20, y1 + 80), ("+" if bal > 0 else "") + _fmt_eur(bal), fill=COBALT_TEXTO, font=f_big)
    draw.text((x_der + 20, y1 + 128), f"Ingresos:  {_fmt_eur(ing)}", fill=COBALT_POSITIVO, font=f_val)
    draw.text((x_der + 20, y1 + 154), f"Gastos:    {_fmt_eur(gas)}", fill=COBALT_NEGATIVO, font=f_val)
    n_movs = len(fin.get("ultimos_movimientos") or [])
    n_ctas = len(fin.get("cuentas") or [])
    draw.text((x_der + 20, y1 + 190), f"{n_ctas} cuenta(s) · {n_movs} movimiento(s) recientes", fill=COBALT_MUTED, font=f_row)
    if n_movs == 0:
        draw.text((x_der + 20, y1 + 214), "Listo para apuntar gastos desde Telegram", fill=COBALT_CIELO_AZUL, font=f_row)

    clima = datos.get("clima") or {}
    panel(x0, y2, "03 · METEOROLOGÍA", f"Clima · {clima.get('lugar') or 'Linköping'}")
    dias = clima.get("dias") or []
    if dias:
        hoy = dias[0]
        tmax = round(_get(hoy, "t_max", 0) or 0)
        tmin = round(_get(hoy, "t_min", 0) or 0)
        desc = _get(hoy, "descripcion", "sin dato") or "sin dato"
        lluvia = _get(hoy, "prob_lluvia", None)
        viento = round(_get(hoy, "viento_kmh", 0) or 0)
        draw.text((x0 + 20, y2 + 80), f"{tmax}° / {tmin}°", fill=COBALT_SOL, font=f_big)
        d_low = str(desc).lower()
        ix, iy = x0 + col_w - 58, y2 + 102
        if "tormenta" in d_low:
            _dibujar_nube_o_lluvia(draw, ix - 8, iy - 6, llueve=True, truena=True)
        elif "nieve" in d_low or "nevad" in d_low:
            _dibujar_nube_o_lluvia(draw, ix - 8, iy - 6, nieva=True)
        elif "lluvia" in d_low or "chubasco" in d_low:
            _dibujar_nube_o_lluvia(draw, ix - 8, iy - 4, llueve=True)
        elif "nube" in d_low or "nublado" in d_low or "niebla" in d_low:
            _dibujar_sol(draw, ix - 10, iy - 10, radio=12, rayos=False)
            _dibujar_nube_o_lluvia(draw, ix - 2, iy, llueve=False)
        else:
            _dibujar_sol(draw, ix + 8, iy + 2, radio=16, rayos=True)
        draw.text((x0 + 20, y2 + 130), _recortar(draw, desc, f_val, col_w - 40), fill=COBALT_TEXTO, font=f_val)
        _dibujar_gota(draw, x0 + 26, y2 + 166, r=5)
        draw.text((x0 + 42, y2 + 162), f"Lluvia: {'—' if lluvia is None else f'{lluvia}%'}", fill=COBALT_MUTED, font=f_row)
        _dibujar_viento(draw, x0 + 22, y2 + 194)
        draw.text((x0 + 42, y2 + 194), f"Viento: {viento} km/h", fill=COBALT_MUTED, font=f_row)
    else:
        draw.text((x0 + 20, y2 + 96), "Sin datos meteorológicos en caché.", fill=COBALT_MUTED, font=f_row)

    rems = datos.get("recordatorios") or []
    bandeja = datos.get("obsidian_bandeja") or []
    panel(x_der, y2, "04 · ORGANIZACIÓN", "Agenda y Obsidian")
    draw.text((x_der + 20, y2 + 82), f"Recordatorios pendientes: {len(rems)}", fill=COBALT_TEXTO, font=f_val)
    y_item = y2 + 110
    if rems:
        for r in rems[:2]:
            tit = r.get("titulo") or "—"
            draw.text((x_der + 24, y_item), _recortar(draw, f"• {tit}", f_row, col_w - 48), fill=COBALT_MUTED, font=f_row)
            y_item += 24
    else:
        draw.text((x_der + 24, y_item), "• Sin recordatorios pendientes", fill=COBALT_MUTED, font=f_row)
        y_item += 24

    draw.line([(x_der + 20, y2 + 164), (x_der + col_w - 20, y2 + 164)], fill=COBALT_BORDE_SUAVE, width=1)
    draw.text((x_der + 20, y2 + 176), f"Obsidian Bandeja: {len(bandeja)} nota(s)", fill=COBALT_CIELO_AZUL, font=f_val)
    if bandeja:
        muestra = ", ".join(bandeja[:3])
        draw.text((x_der + 20, y2 + 204), _recortar(draw, muestra, f_row, col_w - 40), fill=COBALT_MUTED, font=f_row)
    else:
        draw.text((x_der + 20, y2 + 204), "Bandeja limpia", fill=COBALT_MUTED, font=f_row)

    _dibujar_pie_grabado(draw, ANCHO, ALTO_RESUMEN, margin, "EDICIÓN RESUMEN")
    img.save(str(ruta), "PNG")
    return ruta


# ---------------------------------------------------------------------------
# 5. Tarjeta de Agenda del Día (Engraving / Risograph)
# ---------------------------------------------------------------------------

_DIAS_CORTOS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
_MESES_CORTOS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
_RE_PREFIJO_CAT = re.compile(r"^\s*\[([^\[\]]{1,24})\]\s*")


def _ahora_madrid() -> datetime:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Madrid")).replace(tzinfo=None)
    except Exception:
        utc = datetime.now(timezone.utc).replace(tzinfo=None)
        y = utc.year
        mar31 = datetime(y, 3, 31, 1, 0)
        dst_start = mar31 - timedelta(days=(mar31.weekday() + 1) % 7)
        oct31 = datetime(y, 10, 31, 1, 0)
        dst_end = oct31 - timedelta(days=(oct31.weekday() + 1) % 7)
        offset = 2 if dst_start <= utc < dst_end else 1
        return utc + timedelta(hours=offset)


def _parsear_fecha_agenda(raw: str) -> tuple[datetime | None, bool]:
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
            es_todo = dt_val.hour == 23 and dt_val.minute == 59
            return dt_val, es_todo
        except ValueError:
            continue
    try:
        return datetime.strptime(txt[:10], "%Y-%m-%d"), True
    except ValueError:
        return None, False


def _limpiar_titulo_categoria_card(titulo: str, categoria: str) -> tuple[str, str]:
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
    vence = str(r.get("vence_en") or "")
    dt_v, es_todo_parsed = _parsear_fecha_agenda(vence)
    es_todo = bool(r.get("todo_el_dia")) or es_todo_parsed
    if dt_v is None:
        return "Todo el día" if es_todo else ""
    if es_hoy:
        return "Todo el día" if es_todo else dt_v.strftime("%H:%M")
    dif = (dt_v.date() - hoy_date).days
    dia_corto = (
        "Mañana"
        if dif == 1
        else ("Ayer" if dif == -1 else f"{_DIAS_CORTOS[dt_v.weekday()].capitalize()} {dt_v.day}")
    )
    if es_todo:
        return f"{dia_corto} · Todo"
    return f"{dia_corto} · {dt_v.strftime('%H:%M')}"


def generar_tarjeta_agenda(
    recordatorios: list[dict],
    ruta_salida: Path | str,
    *,
    ahora: datetime | None = None,
) -> Path:
    """Genera la tarjeta de Agenda del día en estilo Engraving / Risograph."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    hoy = (ahora or _ahora_madrid()).replace(tzinfo=None)
    hoy_date = hoy.date()
    hoy_iso = hoy_date.isoformat()
    dia_txt = f"{DIAS_SEMANA[hoy.weekday()].capitalize()}, {hoy.day} de {MESES[hoy.month - 1]}"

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

        # Los eventos de calendario ya terminados nunca se pintan como atrasados.
        if es_gcal and dt_v is not None:
            if es_todo and dt_v.date() < hoy_date:
                continue
            if not es_todo:
                dt_fin, _ = _parsear_fecha_agenda(fin_raw)
                limite = dt_fin if dt_fin is not None else (dt_v + timedelta(minutes=30))
                if limite <= hoy:
                    continue

        if not fecha:
            proximos.append(r)
        elif fecha < hoy_iso:
            atrasados.append(r)
        elif fecha == hoy_iso:
            de_hoy.append(r)
        else:
            proximos.append(r)

    total_visibles = len(de_hoy) + len(atrasados) + len(proximos)
    img = Image.new("RGB", (ANCHO, ALTO_AGENDA), COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    _dibujar_fondo_grabado(draw, ANCHO, ALTO_AGENDA, margin)
    _dibujar_cabecera_grabado(
        draw, ANCHO, margin,
        kicker="VICTORIA · ENGRAVING EDITION // AGENDA DIARIA",
        titulo="Parte del Día",
        subtitulo=f"{dia_txt} · {total_visibles} pendiente(s)",
    )

    cx, cy, rad = ANCHO - margin - 62, margin + 68, 28
    draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=COBALT_BORDE, width=2, fill=COBALT_PANEL_HI)
    draw.ellipse([cx - rad + 5, cy - rad + 5, cx + rad - 5, cy + rad - 5], outline=COBALT_CIELO_AZUL, width=1)
    draw.line([(cx, cy), (cx, cy - 14)], fill=COBALT_SOL, width=3)
    draw.line([(cx, cy), (cx + 10, cy + 5)], fill=COBALT_TEXTO, width=2)
    draw.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=COBALT_SOL)

    f_sec = _fuente(15, bold=True)
    f_hora = _fuente(16, bold=True)
    f_tit = _fuente(19, bold=False)
    f_cat = _fuente(15, bold=False)
    f_empty = _fuente(22, bold=True, serif=True)

    x0 = margin + 28
    w_full = ANCHO - 2 * margin - 56
    y_box = margin + 154
    h_box = ALTO_AGENDA - y_box - margin - 54
    _dibujar_panel_grabado(draw, [x0, y_box, x0 + w_full, y_box + h_box], fill=COBALT_PANEL, outline=COBALT_BORDE_SUAVE, width=1)

    secciones = [
        ("HOY", de_hoy, COBALT_SOL, True),
        ("ATRASADOS", atrasados, COBALT_NEGATIVO, False),
        ("PRÓXIMOS DÍAS", proximos, COBALT_CIELO_AZUL, False),
    ]

    y = y_box + 20
    pintados = 0
    max_y = y_box + h_box - 24

    for sec_titulo, items, col_acento, es_hoy in secciones:
        if not items or y + 54 > max_y:
            continue
        draw.text((x0 + 24, y), sec_titulo, fill=col_acento, font=f_sec)
        y += 26
        for r in items:
            if y + 38 > max_y:
                break
            etiqueta = _etiqueta_agenda(r, hoy_date, es_hoy)
            tit, cat = _limpiar_titulo_categoria_card(
                r.get("titulo") or "Sin título",
                r.get("categoria") or "",
            )

            px, py = x0 + 186, y + 11
            if es_hoy:
                draw.ellipse([px - 5, py - 5, px + 5, py + 5], fill=col_acento)
            else:
                draw.ellipse([px - 5, py - 5, px + 5, py + 5], outline=col_acento, width=2)

            draw.text((x0 + 24, y + 2), etiqueta, fill=col_acento if es_hoy else COBALT_MUTED, font=f_hora)
            max_tit_w = w_full - (360 if cat else 230)
            draw.text((x0 + 206, y), _recortar(draw, tit, f_tit, max_tit_w), fill=COBALT_TEXTO, font=f_tit)
            if cat:
                cw = draw.textlength(cat, font=f_cat)
                draw.text((x0 + w_full - 24 - cw, y + 3), cat, fill=COBALT_MUTED, font=f_cat)

            draw.line([(x0 + 24, y + 31), (x0 + w_full - 24, y + 31)], fill=COBALT_HATCH, width=1)
            y += 38
            pintados += 1
        y += 8

    if pintados == 0:
        draw.text((x0 + 28, y_box + 42), "Día despejado — sin recordatorios pendientes.", fill=COBALT_TEXTO, font=f_empty)
        draw.text(
            (x0 + 28, y_box + 84),
            "Añade cualquiera por texto o audio en Telegram y entrará en tu calendario.",
            fill=COBALT_MUTED,
            font=f_tit,
        )

    _dibujar_pie_grabado(draw, ANCHO, ALTO_AGENDA, margin, "LÁMINA DE AGENDA")
    img.save(str(ruta), "PNG")
    return ruta


# ---------------------------------------------------------------------------
# 6. Tarjeta de Deudas y Gastos Compartidos (Engraving / Risograph)
# ---------------------------------------------------------------------------

def generar_tarjeta_deudas(datos_deudas: dict, ruta_salida: Path | str) -> Path:
    """Genera la tarjeta de deudas personales y grupos compartidos en estilo Engraving / Risograph."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    img = Image.new("RGB", (ANCHO, ALTO_DEUDAS), COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    personales = datos_deudas.get("deudas_personales") or []
    grupos = datos_deudas.get("grupos_compartidos") or []

    transferencias = []
    for g in grupos:
        g_nombre = g.get("nombre") or "Grupo"
        for t in g.get("pendientes") or []:
            transferencias.append({
                "grupo": g_nombre,
                "de": t.get("de") or "—",
                "a": t.get("a") or "—",
                "importe_eur": float(t.get("importe_eur") or 0),
            })

    total_comp = sum(t["importe_eur"] for t in transferencias)
    total_pers = sum(float(d.get("importe_eur") or 0) for d in personales)

    _dibujar_fondo_grabado(draw, ANCHO, ALTO_DEUDAS, margin)
    _dibujar_cabecera_grabado(
        draw, ANCHO, margin,
        kicker="VICTORIA · ENGRAVING EDITION // DEUDAS Y TRICOUNT",
        titulo="Deudas y Gastos Compartidos",
        subtitulo=f"{len(grupos)} grupo(s) · {len(personales)} préstamo(s) personal(es)",
    )
    _dibujar_emblema_finanzas(draw, ANCHO - margin - 62, margin + 68)

    f_lbl = _fuente(14, bold=True)
    f_kpi = _fuente(34, bold=True)
    f_sec = _fuente(20, bold=True, serif=True)
    f_row = _fuente(17, bold=False)
    f_val = _fuente(17, bold=True)
    f_sub = _fuente(14, bold=False)

    x0 = margin + 28
    w_full = ANCHO - 2 * margin - 56
    gap = 18
    col_w = (w_full - gap) // 2
    y_kpi = margin + 154

    _dibujar_panel_grabado(draw, [x0, y_kpi, x0 + col_w, y_kpi + 98], fill=COBALT_PANEL_HI, outline=COBALT_BORDE, width=2)
    draw.text((x0 + 20, y_kpi + 14), "GRUPOS COMPARTIDOS", fill=COBALT_MUTED, font=f_lbl)
    draw.text((x0 + 20, y_kpi + 42), _fmt_eur(total_comp), fill=COBALT_SOL, font=f_kpi)
    cnt_txt = f"{len(transferencias)} mov."
    cw = draw.textlength(cnt_txt, font=f_sub)
    draw.text((x0 + col_w - 20 - cw, y_kpi + 16), cnt_txt, fill=COBALT_SOL_LIGHT, font=f_sub)

    x_der = x0 + col_w + gap
    _dibujar_panel_grabado(draw, [x_der, y_kpi, x_der + col_w, y_kpi + 98], fill=COBALT_PANEL, outline=COBALT_BORDE_SUAVE, width=1)
    draw.text((x_der + 20, y_kpi + 14), "DEUDAS PERSONALES", fill=COBALT_MUTED, font=f_lbl)
    draw.text((x_der + 20, y_kpi + 42), _fmt_eur(total_pers), fill=COBALT_TEXTO, font=f_kpi)
    cnt_p = f"{len(personales)} abierta(s)"
    cpw = draw.textlength(cnt_p, font=f_sub)
    draw.text((x_der + col_w - 20 - cpw, y_kpi + 16), cnt_p, fill=COBALT_MUTED, font=f_sub)

    y_body = y_kpi + 116
    h_body = ALTO_DEUDAS - y_body - margin - 54

    _dibujar_panel_grabado(draw, [x0, y_body, x0 + col_w, y_body + h_body], fill=COBALT_PANEL, outline=COBALT_BORDE_SUAVE, width=1)
    draw.text((x0 + 20, y_body + 16), "Grupos Compartidos", fill=COBALT_TEXTO, font=f_sec)
    draw.line([(x0 + 20, y_body + 46), (x0 + col_w - 20, y_body + 46)], fill=COBALT_BORDE_SUAVE, width=1)

    y_r = y_body + 60
    if transferencias:
        for idx, t in enumerate(transferencias[:4]):
            flecha = f"{t['de']} -> {t['a']}"
            imp_s = _fmt_eur(t["importe_eur"])
            iw = draw.textlength(imp_s, font=f_val)
            draw.text((x0 + 20, y_r), _recortar(draw, flecha, f_val, col_w - 60 - iw), fill=COBALT_TEXTO, font=f_val)
            draw.text((x0 + col_w - 20 - iw, y_r), imp_s, fill=COBALT_SOL if idx == 0 else COBALT_POSITIVO, font=f_val)
            draw.text((x0 + 20, y_r + 24), _recortar(draw, f"Grupo: {t['grupo']}", f_sub, col_w - 40), fill=COBALT_MUTED, font=f_sub)
            draw.line([(x0 + 20, y_r + 48), (x0 + col_w - 20, y_r + 48)], fill=COBALT_HATCH, width=1)
            y_r += 56
    else:
        draw.text((x0 + 20, y_r + 12), "Sin saldos pendientes en grupos.", fill=COBALT_MUTED, font=f_row)

    _dibujar_panel_grabado(draw, [x_der, y_body, x_der + col_w, y_body + h_body], fill=COBALT_PANEL, outline=COBALT_BORDE_SUAVE, width=1)
    draw.text((x_der + 20, y_body + 16), "Deudas Personales", fill=COBALT_TEXTO, font=f_sec)
    draw.line([(x_der + 20, y_body + 46), (x_der + col_w - 20, y_body + 46)], fill=COBALT_BORDE_SUAVE, width=1)

    y_p = y_body + 60
    if personales:
        for d in personales[:4]:
            persona = d.get("persona") or "—"
            concepto = d.get("concepto") or "Préstamo"
            fecha = str(d.get("fecha") or "")[-5:]
            imp_s = _fmt_eur(d.get("importe_eur"))
            iw = draw.textlength(imp_s, font=f_val)
            draw.text((x_der + 20, y_p), _recortar(draw, persona, f_val, col_w - 60 - iw), fill=COBALT_TEXTO, font=f_val)
            draw.text((x_der + col_w - 20 - iw, y_p), imp_s, fill=COBALT_CIELO_AZUL, font=f_val)
            sub_d = f"{fecha} · {concepto}" if fecha else concepto
            draw.text((x_der + 20, y_p + 24), _recortar(draw, sub_d, f_sub, col_w - 40), fill=COBALT_MUTED, font=f_sub)
            draw.line([(x_der + 20, y_p + 48), (x_der + col_w - 20, y_p + 48)], fill=COBALT_HATCH, width=1)
            y_p += 56
    else:
        draw.text((x_der + 20, y_p + 12), "Sin préstamos personales abiertos.", fill=COBALT_MUTED, font=f_row)

    _dibujar_pie_grabado(draw, ANCHO, ALTO_DEUDAS, margin, "LÁMINA DE DEUDAS")
    img.save(str(ruta), "PNG")
    return ruta


# ---------------------------------------------------------------------------
# 7. Tarjeta de Lecturas Pendientes (Engraving / Risograph)
# ---------------------------------------------------------------------------

def generar_tarjeta_lecturas(lecturas: list[dict], ruta_salida: Path | str) -> Path:
    """Genera la tarjeta de lecturas pendientes (tweets y artículos) en estilo Engraving / Risograph."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    items = list(lecturas or [])
    n_tweets = sum(1 for x in items if (x.get("type") or "").lower() == "tweet")
    n_otros = len(items) - n_tweets

    img = Image.new("RGB", (ANCHO, ALTO_LECTURAS), COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    _dibujar_fondo_grabado(draw, ANCHO, ALTO_LECTURAS, margin)
    _dibujar_cabecera_grabado(
        draw, ANCHO, margin,
        kicker="VICTORIA · ENGRAVING EDITION // PARA LEER DESPUÉS",
        titulo="Cola de Lecturas",
        subtitulo=f"{len(items)} pendiente(s) · {n_tweets} tweet(s) · {n_otros} artículo(s)/enlace(s)",
    )
    if not _pegar_emblema_victoria(img, ANCHO - margin - 106, margin + 22, size=88):
        _dibujar_emblema_estrella(draw, ANCHO - margin - 62, margin + 68)

    f_badge = _fuente(14, bold=True)
    f_fecha = _fuente(16, bold=False)
    f_tit = _fuente(18, bold=True)
    f_tag = _fuente(14, bold=False)
    f_empty = _fuente(22, bold=True, serif=True)

    x0 = margin + 28
    w_full = ANCHO - 2 * margin - 56
    y_box = margin + 154
    h_box = ALTO_LECTURAS - y_box - margin - 54
    _dibujar_panel_grabado(draw, [x0, y_box, x0 + w_full, y_box + h_box], fill=COBALT_PANEL, outline=COBALT_BORDE, width=1)

    y = y_box + 20
    if items:
        for item in items[:8]:
            tipo = (item.get("type") or "enlace").lower()
            if tipo == "tweet":
                etiqueta = "[X]"
                col_badge = COBALT_SOL
            elif tipo in ("video", "youtube"):
                etiqueta = "[VID]"
                col_badge = COBALT_CIELO_AZUL
            else:
                etiqueta = "[WEB]"
                col_badge = COBALT_CIELO_AZUL

            fecha = str(item.get("saved_at") or "")[5:10] or "—"
            tit = item.get("title") or "Sin título"
            tags = item.get("tags") or []
            tags_txt = " ".join(f"#{t}" for t in tags[:2]) if tags else ""

            draw.text((x0 + 22, y + 2), etiqueta, fill=col_badge, font=f_badge)
            draw.text((x0 + 82, y + 1), fecha, fill=COBALT_MUTED, font=f_fecha)

            tag_w = draw.textlength(tags_txt, font=f_tag) if tags_txt else 0
            max_tit_w = w_full - 175 - (tag_w + 24 if tags_txt else 0)
            draw.text((x0 + 148, y), _recortar(draw, tit, f_tit, max_tit_w), fill=COBALT_TEXTO, font=f_tit)

            if tags_txt:
                draw.text((x0 + w_full - 22 - tag_w, y + 3), tags_txt, fill=COBALT_MUTED, font=f_tag)

            draw.line([(x0 + 22, y + 34), (x0 + w_full - 22, y + 34)], fill=COBALT_HATCH, width=1)
            y += 47
    else:
        draw.text((x0 + 28, y_box + 44), "Bandeja limpia — sin lecturas pendientes.", fill=COBALT_TEXTO, font=f_empty)
        draw.text(
            (x0 + 28, y_box + 88),
            "Mándame cualquier tweet o enlace por Telegram para leerlo y archivarlo aquí.",
            fill=COBALT_MUTED,
            font=f_tit,
        )

    _dibujar_pie_grabado(draw, ANCHO, ALTO_LECTURAS, margin, "LÁMINA DE LECTURAS")
    img.save(str(ruta), "PNG")
    return ruta


# ---------------------------------------------------------------------------
# 8. Tarjeta de Análisis / Consejo de Cartera (Engraving / Risograph)
# ---------------------------------------------------------------------------

def generar_tarjeta_analisis(datos_analisis: dict, ruta_salida: Path | str) -> Path:
    """Genera la lámina de veredictos del consejo de cartera en estilo Engraving / Risograph."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    datos = datos_analisis or {}
    posiciones_raw = list(datos.get("posiciones") or [])
    posiciones = sorted(
        posiciones_raw,
        key=lambda p: (0 if str(p.get("veredicto") or "").strip() else 1),
    )
    resumen = datos.get("resumen") or {}
    por_v = {str(k).strip().lower(): int(v or 0) for k, v in (resumen.get("por_veredicto") or {}).items()}

    n_comprar = por_v.get("comprar", 0)
    n_mantener = por_v.get("mantener", 0)
    n_vender = por_v.get("vender", 0)
    if not por_v and posiciones:
        for p in posiciones:
            v = str(p.get("veredicto") or "").strip().lower()
            if v == "comprar":
                n_comprar += 1
            elif v == "mantener":
                n_mantener += 1
            elif v == "vender":
                n_vender += 1

    creado = str(datos.get("creado") or "")[:10]
    modelo = str(datos.get("modelo") or "").strip()
    sub_partes = []
    if creado:
        sub_partes.append(f"Corrida del {creado}")
    if modelo:
        sub_partes.append(modelo)
    sub_partes.append(f"{len(posiciones)} activo(s)")
    subtitulo = " · ".join(sub_partes)

    alto = max(ALTO_ANALISIS, 326 + len(posiciones) * 44)
    img = Image.new("RGB", (ANCHO, alto), COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    _dibujar_fondo_grabado(draw, ANCHO, alto, margin)
    _dibujar_cabecera_grabado(
        draw, ANCHO, margin,
        kicker="VICTORIA · ENGRAVING EDITION // CONSEJO DE CARTERA",
        titulo="Análisis de Mercado",
        subtitulo=subtitulo,
    )
    if not _pegar_emblema_victoria(img, ANCHO - margin - 106, margin + 22, size=88):
        _dibujar_emblema_estrella(draw, ANCHO - margin - 62, margin + 68)

    f_lbl = _fuente(13, bold=True)
    f_kpi = _fuente(28, bold=True, serif=True)
    f_badge = _fuente(14, bold=True)
    f_tit = _fuente(18, bold=True)
    f_mot = _fuente(15, bold=False)
    f_empty = _fuente(22, bold=True, serif=True)

    x0 = margin + 28
    w_full = ANCHO - 2 * margin - 56
    gap = 14
    kpi_w = (w_full - 2 * gap) // 3
    y_kpi = margin + 150
    h_kpi = 70

    kpis = [
        ("COMPRAR", str(n_comprar), COBALT_POSITIVO, COBALT_PANEL),
        ("MANTENER", str(n_mantener), COBALT_SOL, COBALT_PANEL_HI),
        ("VENDER", str(n_vender), COBALT_NEGATIVO, COBALT_PANEL),
    ]
    for idx, (lbl, val, col, fondo) in enumerate(kpis):
        kx = x0 + idx * (kpi_w + gap)
        _dibujar_panel_grabado(draw, [kx, y_kpi, kx + kpi_w, y_kpi + h_kpi], fill=fondo, outline=COBALT_BORDE_SUAVE, width=1, esquinas=False)
        draw.text((kx + 18, y_kpi + 10), lbl, fill=COBALT_MUTED, font=f_lbl)
        draw.text((kx + 18, y_kpi + 30), val, fill=col, font=f_kpi)

    y_box = y_kpi + h_kpi + 14
    h_box = alto - y_box - margin - 54
    _dibujar_panel_grabado(draw, [x0, y_box, x0 + w_full, y_box + h_box], fill=COBALT_PANEL, outline=COBALT_BORDE, width=1)

    y = y_box + 16
    if posiciones:
        for pos in posiciones:
            ver = str(pos.get("veredicto") or "").strip()
            ver_low = ver.lower()
            if ver_low == "comprar":
                badge, col_b = "[COMPRA]", COBALT_POSITIVO
            elif ver_low == "mantener":
                badge, col_b = "[MANTEN]", COBALT_SOL
            elif ver_low == "vender":
                badge, col_b = "[VENTA]", COBALT_NEGATIVO
            else:
                badge, col_b = "[SIN VER]", COBALT_MUTED

            ticker = str(pos.get("ticker") or pos.get("instrumento") or "—").strip()
            nombre = str(pos.get("instrumento") or ticker).strip()
            etiqueta_act = ticker if not nombre or nombre == ticker else f"{ticker} · {nombre}"
            if pos.get("referencia") or pos.get("clase_analisis") == "referencia":
                etiqueta_act = f"{etiqueta_act} (REF)"

            motivo = str(pos.get("motivo") or pos.get("error") or "").strip()

            draw.text((x0 + 20, y + 3), badge, fill=col_b, font=f_badge)
            draw.text((x0 + 120, y), _recortar(draw, etiqueta_act, f_tit, 280), fill=COBALT_TEXTO, font=f_tit)
            if motivo:
                draw.text((x0 + 412, y + 3), _recortar(draw, motivo, f_mot, w_full - 432), fill=COBALT_MUTED, font=f_mot)

            draw.line([(x0 + 20, y + 34), (x0 + w_full - 20, y + 34)], fill=COBALT_HATCH, width=1)
            y += 44
    else:
        draw.text((x0 + 28, y_box + 44), "Sin análisis de cartera guardado todavía.", fill=COBALT_TEXTO, font=f_empty)
        draw.text(
            (x0 + 28, y_box + 88),
            "Ejecuta un consejo desde Análisis en la web o con victoria-cli analisis --refresh.",
            fill=COBALT_MUTED,
            font=f_tit,
        )

    _dibujar_pie_grabado(draw, ANCHO, alto, margin, "LÁMINA DE ANÁLISIS")
    img.save(str(ruta), "PNG")
    return ruta


# ---------------------------------------------------------------------------
# 9. Tarjeta de Briefing Semanal Proactivo (Engraving / Risograph)
# ---------------------------------------------------------------------------

def generar_tarjeta_briefing(datos_briefing: dict, ruta_salida: Path | str) -> Path:
    """Genera una lámina 2x2 Engraving / Risograph con alertas y briefing cruzado."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    datos = datos_briefing or {}
    periodo = datos.get("periodo") or {}
    desde = periodo.get("desde") or ""
    hasta = periodo.get("hasta") or ""
    alertas = list(datos.get("alertas") or [])
    res_al = datos.get("resumen_alertas") or {}
    total_al = int(res_al.get("total", len(alertas)))
    hay_alerta_relevante = any(a.get("severidad") in ("alta", "media") for a in alertas)

    img = Image.new("RGB", (ANCHO, ALTO_RESUMEN), COBALT_FONDO)
    draw = ImageDraw.Draw(img)
    margin = 28

    _dibujar_fondo_grabado(draw, ANCHO, ALTO_RESUMEN, margin)
    rango = f"{desde} → {hasta}" if (desde and hasta) else "Últimos 7 días"
    _dibujar_cabecera_grabado(
        draw, ANCHO, margin,
        kicker="VICTORIA · ENGRAVING EDITION // INTELIGENCIA PROACTIVA",
        titulo="Briefing Semanal",
        subtitulo=f"{rango} · {total_al} alerta(s) activa(s)",
    )
    if not _pegar_emblema_victoria(img, ANCHO - margin - 106, margin + 22, size=88):
        _dibujar_emblema_estrella(draw, ANCHO - margin - 62, margin + 68)

    f_tag = _fuente(14, bold=True)
    f_sec = _fuente(22, bold=True, serif=True)
    f_big = _fuente(30, bold=True)
    f_row = _fuente(15, bold=False)
    f_val = _fuente(16, bold=True)

    x0 = margin + 28
    w_full = ANCHO - 2 * margin - 56
    gap = 18
    col_w = (w_full - gap) // 2
    row_h = 250
    y1 = margin + 154
    y2 = y1 + row_h + gap
    x_der = x0 + col_w + gap

    def panel(px, py, kicker, titulo, hi=False):
        _dibujar_panel_grabado(
            draw,
            [px, py, px + col_w, py + row_h],
            fill=COBALT_PANEL_HI if hi else COBALT_PANEL,
            outline=COBALT_BORDE if hi else COBALT_BORDE_SUAVE,
            width=2 if hi else 1,
        )
        draw.text((px + 20, py + 16), kicker, fill=COBALT_SOL if hi else COBALT_CIELO_AZUL, font=f_tag)
        draw.text((px + 20, py + 36), titulo, fill=COBALT_TEXTO, font=f_sec)
        draw.line([(px + 20, py + 68), (px + col_w - 20, py + 68)], fill=COBALT_BORDE_SUAVE, width=1)

    # 01 · Alertas activas
    panel(x0, y1, "01 · VIGILANCIA", "Alertas Activas", hi=hay_alerta_relevante)
    n_alta = int(res_al.get("alta", 0))
    n_media = int(res_al.get("media", 0))
    n_info = int(res_al.get("info", 0))
    col_al = COBALT_NEGATIVO if n_alta > 0 else (COBALT_SOL if n_media > 0 else COBALT_POSITIVO)
    draw.text((x0 + 20, y1 + 80), f"{total_al} aviso(s)", fill=col_al, font=f_big)
    draw.text((x0 + 20, y1 + 120), f"Alta: {n_alta} · Media: {n_media} · Info: {n_info}", fill=COBALT_MUTED, font=f_val)
    y_al = y1 + 152
    if alertas:
        for al in alertas[:3]:
            sev = str(al.get("severidad") or "info").upper()
            c_sev = COBALT_NEGATIVO if sev == "ALTA" else (COBALT_SOL if sev == "MEDIA" else COBALT_CIELO_AZUL)
            draw.text((x0 + 20, y_al), _recortar(draw, f"[{sev}] {al.get('titulo') or ''}", f_row, col_w - 40), fill=c_sev, font=f_row)
            y_al += 26
    else:
        draw.text((x0 + 20, y_al), "Todo bajo control entre módulos.", fill=COBALT_POSITIVO, font=f_row)

    # 02 · Finanzas
    fin = datos.get("finanzas") or {}
    panel(x_der, y1, "02 · FINANZAS", "Finanzas (Mes / 7d)")
    g_mes = float(fin.get("gasto_mes_eur") or 0)
    g_7d = float(fin.get("gasto_7d_eur") or 0)
    bal = float(fin.get("balance_mes_eur") or 0)
    draw.text((x_der + 20, y1 + 80), _fmt_eur(g_mes), fill=COBALT_TEXTO, font=f_big)
    draw.text((x_der + 20, y1 + 120), f"Últimos 7 días: {_fmt_eur(g_7d)}", fill=COBALT_SOL, font=f_val)
    draw.text(
        (x_der + 20, y1 + 148),
        f"Balance mes: {'+' if bal > 0 else ''}{_fmt_eur(bal)}",
        fill=COBALT_POSITIVO if bal >= 0 else COBALT_NEGATIVO,
        font=f_row,
    )
    top_cats = fin.get("top_categorias") or []
    if top_cats:
        cats_txt = ", ".join(f"{c.get('categoria')} {_fmt_eur(c.get('gasto_eur'))}" for c in top_cats[:2])
        draw.text((x_der + 20, y1 + 178), _recortar(draw, f"Top: {cats_txt}", f_row, col_w - 40), fill=COBALT_MUTED, font=f_row)
    deudas_n = int(fin.get("deudas_abiertas_count") or 0)
    deudas_eur = float(fin.get("deudas_abiertas_eur") or 0)
    draw.text((x_der + 20, y1 + 208), f"Deudas abiertas: {deudas_n} ({_fmt_eur(deudas_eur)})", fill=COBALT_MUTED, font=f_row)

    # 03 · Cartera y Consejo
    cart = datos.get("cartera") or {}
    panel(x0, y2, "03 · MERCADOS", "Cartera y Consejo")
    tot_c = cart.get("total_eur")
    draw.text((x0 + 20, y2 + 80), _fmt_eur(tot_c) if tot_c is not None else "Sin valorar", fill=COBALT_SOL, font=f_big)
    pnl_e = cart.get("pnl_eur")
    pnl_p = cart.get("pnl_pct")
    if pnl_e is not None:
        sig = "+" if float(pnl_e) >= 0 else ""
        col_p = COBALT_POSITIVO if float(pnl_e) >= 0 else COBALT_NEGATIVO
        pct_t = f" ({sig}{float(pnl_p):.1f}%)" if pnl_p is not None else ""
        draw.text((x0 + 20, y2 + 120), f"P&L: {sig}{_fmt_eur(pnl_e)}{pct_t}", fill=col_p, font=f_val)
    else:
        draw.text((x0 + 20, y2 + 120), f"{int(cart.get('posiciones') or 0)} posición(es)", fill=COBALT_MUTED, font=f_val)
    var7 = cart.get("variacion_7d_pct")
    if var7 is not None:
        sig7 = "+" if float(var7) >= 0 else ""
        draw.text((x0 + 20, y2 + 150), f"Variación 7d: {sig7}{float(var7):.1f}%", fill=COBALT_TEXTO, font=f_row)
    uc = cart.get("ultimo_consejo")
    if uc:
        draw.text(
            (x0 + 20, y2 + 186),
            _recortar(draw, f"Consejo {uc.get('fecha')}: C {uc.get('COMPRAR', 0)} · M {uc.get('MANTENER', 0)} · V {uc.get('VENDER', 0)}", f_row, col_w - 40),
            fill=COBALT_CIELO_AZUL,
            font=f_row,
        )
    else:
        draw.text((x0 + 20, y2 + 186), "Sin corrida de consejo registrada", fill=COBALT_MUTED, font=f_row)

    # 04 · Cerebro y Agenda
    con = datos.get("conocimiento") or {}
    ag = datos.get("agenda") or {}
    panel(x_der, y2, "04 · CEREBRO Y AGENDA", "Conocimiento y Tareas")
    n_idx = int(con.get("notas_indexadas") or 0)
    n_cuar = int(con.get("cuarentena_pendiente") or 0) + int(con.get("cuarentena_propuesta_lista") or 0)
    draw.text((x_der + 20, y2 + 82), f"Notas FTS5: {n_idx} · Cuarentena: {n_cuar}", fill=COBALT_TEXTO, font=f_val)
    draw.line([(x_der + 20, y2 + 116), (x_der + col_w - 20, y2 + 116)], fill=COBALT_BORDE_SUAVE, width=1)
    venc = (ag.get("vencidos") or {}).get("count") or 0
    prox = (ag.get("proximos_7d") or {}).get("count") or 0
    draw.text(
        (x_der + 20, y2 + 128),
        f"Agenda: {venc} vencido(s) · {prox} próximo(s) 7d",
        fill=COBALT_NEGATIVO if venc else COBALT_CIELO_AZUL,
        font=f_val,
    )
    items_ag = (ag.get("proximos_7d") or {}).get("items") or []
    y_ag = y2 + 160
    if items_ag:
        for it in items_ag[:2]:
            draw.text((x_der + 20, y_ag), _recortar(draw, f"• {it.get('titulo') or ''}", f_row, col_w - 40), fill=COBALT_MUTED, font=f_row)
            y_ag += 26
    else:
        draw.text((x_der + 20, y_ag), "• Sin próximos recordatorios en 7 días", fill=COBALT_MUTED, font=f_row)

    _dibujar_pie_grabado(draw, ANCHO, ALTO_RESUMEN, margin, "EDICIÓN BRIEFING")
    img.save(str(ruta), "PNG")
    return ruta
