"""La agenda del día, en una imagen.

Diez entregas no son diez mensajes: el usuario pidió «un modelo que tenga la
fecha arriba, simple», una tarjeta que se lee de un vistazo en el móvil y que
reemplaza a la lista.

El dibujo es el diseño **«Parte del día»** que encargó el usuario a Claude
(`odd/tasks/template-agenda.prompt.md`, T12 de `buzon-nube.md`): fondo casi
negro, texto en blanco cálido y un solo acento ámbar para lo que toca hoy y está
a tiempo. Lo atrasado y lo vencido pasan a gris y a círculo hueco: se ven, pero
no compiten con lo de hoy. Reemplazó al dibujo anterior porque resuelve mejor lo
único que el anterior hacía mal: decir **de qué día** es lo atrasado.

Lo que el diseño no cambia es el contrato de este módulo: `dibujar` y `ruta_de`
son los que usa el envío de la agenda, y `render` es puro —sin red, sin reloj,
sin disco salvo las fuentes— para que dos ejecuciones con los mismos datos den
los mismos píxeles.
"""

from __future__ import annotations

import datetime
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# --------------------------------------------------------------------------
# Constantes (se pueden tocar sin tocar el dibujo)
# --------------------------------------------------------------------------

ANCHO = 1080
ALTO_MINIMO = 560
ALTO_MAXIMO = 2400
MAX_FILAS = 9

# Paleta
COLOR_FONDO = (14, 14, 14)
COLOR_TEXTO = (250, 247, 240)
COLOR_ACENTO = (255, 184, 0)
COLOR_APAGADO = (150, 150, 150)
COLOR_SECUNDARIO = (200, 196, 188)
COLOR_LINEA = (48, 48, 48)

# Márgenes y medidas
MARGEN = 72
COLUMNA_HORA_X = MARGEN
COLUMNA_PUNTO_X = 300
COLUMNA_TEXTO_X = 350
RADIO_PUNTO = 13
GROSOR_ANILLO = 4
ESPACIO_FILA = 30  # aire arriba y abajo de cada fila

# Tamaños de letra
TAM_DIA_SEMANA = 124
TAM_FECHA = 52
TAM_SECCION = 32
TAM_HORA = 52
TAM_ETIQUETA_DIA = 30
TAM_TITULO = 46
TAM_CATEGORIA = 34
TAM_PIE = 40
TAM_VACIO = 68
TAM_VACIO_SUB = 40

RUTAS_FUENTE = [
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
DIAS_CORTOS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
MESES_CORTOS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago",
                "sep", "oct", "nov", "dic"]

_GRUPO_ATRASADO, _GRUPO_HOY, _GRUPO_PROXIMO = 0, 1, 2
_TITULOS_SECCION = {
    _GRUPO_ATRASADO: "DE DÍAS ANTERIORES",
    _GRUPO_HOY: "HOY",
    _GRUPO_PROXIMO: "PRÓXIMOS DÍAS",
}

# El nombre de antes, para quien ya lo usaba: es el mismo techo de filas.
MAXIMO_FILAS = MAX_FILAS


# --------------------------------------------------------------------------
# Utilidades
# --------------------------------------------------------------------------

def _cargar_fuente(tam: int) -> ImageFont.ImageFont:
    """Primera fuente disponible de la lista; si no hay ninguna, la de Pillow."""
    for ruta in RUTAS_FUENTE:
        if os.path.exists(ruta):
            try:
                return ImageFont.truetype(ruta, tam)
            except OSError:
                continue
    try:
        return ImageFont.load_default(tam)
    except TypeError:
        return ImageFont.load_default()


def _recortar(dibujo, texto: str, fuente, ancho_max: float) -> str:
    """Recorta con «…» lo que no entre en ancho_max."""
    texto = " ".join(texto.split())
    if dibujo.textlength(texto, font=fuente) <= ancho_max:
        return texto
    bajo, alto = 0, len(texto)
    while bajo < alto:
        medio = (bajo + alto + 1) // 2
        candidato = texto[:medio].rstrip() + "…"
        if dibujo.textlength(candidato, font=fuente) <= ancho_max:
            bajo = medio
        else:
            alto = medio - 1
    return texto[:bajo].rstrip() + "…"


def _parsear(texto) -> datetime.datetime | None:
    try:
        return datetime.datetime.strptime(str(texto or "").strip(), "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def _etiqueta_dia(fecha: datetime.date, dia: datetime.date) -> str:
    dif = (fecha - dia).days
    if dif == -1:
        return "ayer"
    if dif == 1:
        return "mañana"
    return f"{DIAS_CORTOS[fecha.weekday()]} {fecha.day} {MESES_CORTOS[fecha.month - 1]}"


def _preparar(dia, filas, ahora):
    """Normaliza, clasifica y ordena las filas por vence_en."""
    ahora = ahora.replace(tzinfo=None)
    listas = []
    for fila in filas or []:
        fila = fila or {}
        momento = _parsear(fila.get("vence_en"))
        if momento is None:
            grupo = _GRUPO_HOY
        elif momento.date() < dia:
            grupo = _GRUPO_ATRASADO
        elif momento.date() > dia:
            grupo = _GRUPO_PROXIMO
        else:
            grupo = _GRUPO_HOY
        listas.append({
            "titulo": str(fila.get("titulo") or "").strip() or "(sin título)",
            "categoria": str(fila.get("categoria") or "").strip(),
            "momento": momento,
            "grupo": grupo,
            "vencida": momento is not None and momento < ahora,
        })
    listas.sort(key=lambda f: (
        f["grupo"],
        f["momento"] is None,
        f["momento"] or datetime.datetime.max,
        f["titulo"],
    ))
    return listas


# --------------------------------------------------------------------------
# Render
# --------------------------------------------------------------------------

def render(dia: datetime.date, filas: list[dict], ahora: datetime.datetime) -> Image.Image:
    """Devuelve la tarjeta ya dibujada. No escribe ficheros, no imprime, no hace red."""
    f_dia = _cargar_fuente(TAM_DIA_SEMANA)
    f_fecha = _cargar_fuente(TAM_FECHA)
    f_seccion = _cargar_fuente(TAM_SECCION)
    f_hora = _cargar_fuente(TAM_HORA)
    f_etiqueta = _cargar_fuente(TAM_ETIQUETA_DIA)
    f_titulo = _cargar_fuente(TAM_TITULO)
    f_cat = _cargar_fuente(TAM_CATEGORIA)
    f_pie = _cargar_fuente(TAM_PIE)
    f_vacio = _cargar_fuente(TAM_VACIO)
    f_vacio_sub = _cargar_fuente(TAM_VACIO_SUB)

    todas = _preparar(dia, filas, ahora)
    visibles = todas[:MAX_FILAS]
    ocultas = len(todas) - len(visibles)

    # --- Fase 1: construir la lista de bloques y calcular el alto ---
    alto_cabecera = MARGEN + int(TAM_DIA_SEMANA * 1.0) + int(TAM_FECHA * 1.35) + 48
    bloques = []  # (tipo, datos, alto)
    if not visibles:
        bloques.append(("vacio", None, 250))
    else:
        grupo_previo = None
        for fila in visibles:
            if fila["grupo"] != grupo_previo:
                bloques.append(("seccion", fila["grupo"], 96))
                grupo_previo = fila["grupo"]
            alto_texto = int(TAM_TITULO * 1.3) + (int(TAM_CATEGORIA * 1.4) if fila["categoria"] else 0)
            alto_hora = 0
            if fila["momento"] is not None:
                alto_hora = int(TAM_HORA * 1.2)
                if fila["grupo"] != _GRUPO_HOY:
                    alto_hora += int(TAM_ETIQUETA_DIA * 1.3)
            bloques.append(("fila", fila, max(alto_texto, alto_hora) + 2 * ESPACIO_FILA))
    if ocultas:
        bloques.append(("pie", ocultas, 110))

    alto = alto_cabecera + sum(b[2] for b in bloques) + MARGEN
    alto = max(ALTO_MINIMO, min(ALTO_MAXIMO, alto))

    imagen = Image.new("RGB", (ANCHO, alto), COLOR_FONDO)
    d = ImageDraw.Draw(imagen)
    ancho_util = ANCHO - 2 * MARGEN

    # --- Cabecera: día de la semana y fecha completa ---
    d.text((MARGEN, MARGEN + int(TAM_DIA_SEMANA * 0.82)),
           _recortar(d, DIAS[dia.weekday()], f_dia, ancho_util),
           font=f_dia, fill=COLOR_TEXTO, anchor="ls")
    fecha_txt = f"{dia.day} de {MESES[dia.month - 1]} de {dia.year}"
    y_fecha = MARGEN + TAM_DIA_SEMANA + int(TAM_FECHA * 0.95)
    d.text((MARGEN, y_fecha), _recortar(d, fecha_txt, f_fecha, ancho_util),
           font=f_fecha, fill=COLOR_SECUNDARIO, anchor="ls")
    y_regla = alto_cabecera - 20
    d.line([(MARGEN, y_regla), (ANCHO - MARGEN, y_regla)], fill=COLOR_TEXTO, width=4)

    # --- Cuerpo ---
    y = alto_cabecera
    ancho_texto = ANCHO - MARGEN - COLUMNA_TEXTO_X
    ancho_hora = COLUMNA_PUNTO_X - COLUMNA_HORA_X - 24
    for tipo, datos, alto_bloque in bloques:
        if tipo == "seccion":
            color = COLOR_ACENTO if datos == _GRUPO_HOY else COLOR_APAGADO
            d.text((MARGEN, y + alto_bloque - 26), _TITULOS_SECCION[datos],
                   font=f_seccion, fill=color, anchor="ls")

        elif tipo == "fila":
            fila = datos
            centro = y + alto_bloque // 2
            vencida = fila["vencida"]
            atrasada = fila["grupo"] == _GRUPO_ATRASADO
            apagada = vencida or atrasada

            color_titulo = COLOR_APAGADO if apagada else COLOR_TEXTO
            color_hora = COLOR_APAGADO if apagada else (
                COLOR_ACENTO if fila["grupo"] == _GRUPO_HOY else COLOR_TEXTO)

            # Hora (y día, si no es de hoy)
            if fila["momento"] is not None:
                hora = fila["momento"].strftime("%H:%M")
                if fila["grupo"] == _GRUPO_HOY:
                    d.text((COLUMNA_HORA_X, centro), hora, font=f_hora,
                           fill=color_hora, anchor="lm")
                else:
                    etiqueta = _recortar(d, _etiqueta_dia(fila["momento"].date(), dia),
                                         f_etiqueta, ancho_hora)
                    desplazo = int(TAM_ETIQUETA_DIA * 0.65)
                    d.text((COLUMNA_HORA_X, centro - int(TAM_HORA * 0.5) + 2), etiqueta,
                           font=f_etiqueta, fill=COLOR_APAGADO if atrasada else COLOR_SECUNDARIO,
                           anchor="lm")
                    d.text((COLUMNA_HORA_X, centro + desplazo), hora, font=f_hora,
                           fill=color_hora, anchor="lm")

            # Punto: relleno = a tiempo, anillo hueco = vencido
            cx, cy = COLUMNA_PUNTO_X, centro
            caja = [cx - RADIO_PUNTO, cy - RADIO_PUNTO, cx + RADIO_PUNTO, cy + RADIO_PUNTO]
            if apagada:
                d.ellipse(caja, outline=COLOR_APAGADO, width=GROSOR_ANILLO)
            else:
                d.ellipse(caja, fill=color_hora)

            # Título y categoría
            titulo = _recortar(d, fila["titulo"], f_titulo, ancho_texto)
            if fila["categoria"]:
                cat = _recortar(d, fila["categoria"], f_cat, ancho_texto)
                alto_t = int(TAM_TITULO * 1.3)
                alto_c = int(TAM_CATEGORIA * 1.4)
                arriba = centro - (alto_t + alto_c) // 2
                d.text((COLUMNA_TEXTO_X, arriba + alto_t // 2), titulo, font=f_titulo,
                       fill=color_titulo, anchor="lm")
                d.text((COLUMNA_TEXTO_X, arriba + alto_t + alto_c // 2), cat, font=f_cat,
                       fill=COLOR_APAGADO if apagada else COLOR_SECUNDARIO, anchor="lm")
            else:
                d.text((COLUMNA_TEXTO_X, centro), titulo, font=f_titulo,
                       fill=color_titulo, anchor="lm")

            d.line([(MARGEN, y + alto_bloque - 1), (ANCHO - MARGEN, y + alto_bloque - 1)],
                   fill=COLOR_LINEA, width=2)

        elif tipo == "vacio":
            centro = y + alto_bloque // 2
            d.text((MARGEN, centro - 20), "Nada para hoy", font=f_vacio,
                   fill=COLOR_TEXTO, anchor="lm")
            d.text((MARGEN, centro + 50), "No hay nada pendiente ni atrasado.",
                   font=f_vacio_sub, fill=COLOR_APAGADO, anchor="lm")

        elif tipo == "pie":
            texto = f"y {datos} más"
            d.text((MARGEN, y + alto_bloque // 2 + 6), texto, font=f_pie,
                   fill=COLOR_SECUNDARIO, anchor="lm")

        y += alto_bloque

    return imagen


# --------------------------------------------------------------------------
# El contrato de siempre: dibujar en un fichero y nombrarlo
# --------------------------------------------------------------------------

def otro_dia(marca: str, dia: datetime.date) -> str:
    """Cómo se nombra el día de una fila que no es la de la tarjeta, o vacío.

    «ayer» y «mañana» se leen mejor que una fecha, y el resto lleva el día de la
    semana con el número: la tarjeta agrupa por secciones, así que el rótulo
    tiene que decir de qué día habla sin que haya que restar fechas de cabeza.
    """
    momento = _parsear(marca)
    if momento is None or momento.date() == dia:
        return ""
    return _etiqueta_dia(momento.date(), dia)


def vencida(marca: str, ahora: datetime.datetime) -> bool:
    """Si la fila ya venció respecto del momento del envío."""
    momento = _parsear(marca)
    return momento is not None and momento < ahora


def dibujar(
    destino: Path,
    dia: datetime.date,
    filas: list[dict] | None = None,
    ahora: datetime.datetime | None = None,
) -> Path:
    """Dibuja la agenda de `dia` y devuelve la ruta del PNG.

    `filas` son dicts con `titulo`, `categoria` y `vence_en`, tal como los
    devuelve `recordatorios.listar`.

    Sin `ahora`, no hay nada vencido: se usa la medianoche del día de la tarjeta,
    para que el dibujo siga siendo determinista —la función no mira el reloj— y
    una llamada sin hora no marque medio día como atrasado.
    """
    momento = ahora if ahora is not None else datetime.datetime.combine(
        dia, datetime.time(0, 0)
    )
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    imagen = render(dia, filas or [], momento)
    with imagen:
        imagen.save(destino, format="PNG", optimize=True)
    return destino


def ruta_de(carpeta: Path, dia: datetime.date) -> Path:
    """Un fichero por día: la agenda de hoy pisa la de hoy, no se acumula."""
    return Path(carpeta) / f"agenda-{dia.isoformat()}.png"
