"""Project Designer: de una idea a un brief con diagrama.

Hallazgo de D1 (`docs/experimentos/D1-designer.md`): **un brief es un
formulario**. Ocho secciones fijas y un diagrama. El modelo ahorra tipeo; no
aporta estructura. Por eso la ruta sin LLM es el producto y el modelo es una
comodidad (regla dura 7).

La regla que hace útil el módulo es la de ignorancia aplicada a los huecos: si
falta un dato, se declara `pendiente`. Un brief con huecos declarados sirve; uno
con relleno inventado arruina el proyecto antes de empezar.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

CARPETA = "Proyectos"
PENDIENTE = "pendiente"


@dataclass
class Pieza:
    nombre: str
    hace: str = ""
    ia: bool = False


@dataclass
class Brief:
    nombre: str
    problema: str = ""
    resultado: str = ""
    dentro: list[str] = field(default_factory=list)
    fuera: list[str] = field(default_factory=list)
    piezas: list[Pieza] = field(default_factory=list)
    primer_paso: str = ""
    preguntas: list[str] = field(default_factory=list)
    huecos: list[str] = field(default_factory=list)

    def faltantes(self) -> list[str]:
        """Secciones vacías. Se declaran, no se rellenan."""
        vacias = []
        if not self.problema.strip():
            vacias.append("problema")
        if not self.resultado.strip():
            vacias.append("resultado")
        if not self.dentro:
            vacias.append("alcance dentro")
        if not self.fuera:
            vacias.append("alcance fuera")
        if not self.piezas:
            vacias.append("piezas")
        if not self.primer_paso.strip():
            vacias.append("primer paso")
        return vacias


@dataclass(frozen=True)
class Resultado:
    ok: bool
    ruta: Path | None = None
    existia: bool = False
    error: str = ""
    faltantes: tuple[str, ...] = ()


# --- Utilidades --------------------------------------------------------------

def slug(nombre: str) -> str:
    sin_acentos = "".join(
        c for c in unicodedata.normalize("NFD", nombre.lower())
        if unicodedata.category(c) != "Mn"
    )
    limpio = re.sub(r"[^a-z0-9]+", "-", sin_acentos).strip("-")
    return limpio[:60] or "proyecto"


def _lista(items: list[str], vacio: str = f"{PENDIENTE}: sin definir") -> str:
    return "\n".join(f"- {i}" for i in items) if items else f"- {vacio}"


# --- Diagrama ----------------------------------------------------------------

def diagrama(brief: Brief) -> str:
    """Mermaid derivado de las piezas. Lineal, y el usuario lo edita después.

    No se inventa topología: si las piezas están en orden, el flujo es ese orden.
    """
    if not brief.piezas:
        return "flowchart LR\n    A[pendiente: sin piezas]"

    ids = [chr(ord("A") + i) if i < 26 else f"N{i}" for i in range(len(brief.piezas))]
    lineas = ["flowchart LR"]
    for ident, pieza in zip(ids, brief.piezas):
        etiqueta = pieza.nombre.replace("[", "(").replace("]", ")")
        lineas.append(f"    {ident}[{etiqueta}]")
    for a, b in zip(ids, ids[1:]):
        lineas.append(f"    {a} --> {b}")

    # Las piezas que necesitan IA se marcan, sin cambiar el flujo.
    con_ia = [i for i, p in zip(ids, brief.piezas) if p.ia]
    if con_ia:
        lineas.append("    classDef ia stroke-dasharray: 4 2")
        lineas.append(f"    class {','.join(con_ia)} ia")
    return "\n".join(lineas)


# --- Dibujo ------------------------------------------------------------------

# El brief guarda el Mermaid y la pantalla dibuja la misma cadena lineal en SVG,
# sin JavaScript y sin dependencias. La geometría se resuelve acá porque la
# plantilla no hace aritmética: recibe las cajas ya colocadas y sólo las escribe.
#
# La cadena larga se desplaza en horizontal con un ancho mínimo por caja, igual
# que la franja de 24 horas del clima. Envolver en filas rompería el orden de las
# flechas, que es justo lo que el dibujo tiene que decir.

ALTO_CAJA = 48
SEPARACION = 28
MARGEN = 8
ANCHO_MIN = 120
ANCHO_MAX = 200
RELLENO_CAJA = 24
ANCHO_CARACTER = 7.2  # ancho medio de un carácter a 13 px
INTERLINEA = 15
MAXIMO_LINEAS = 2


def _envolver(texto: str, limite: int) -> list[str]:
    """Parte un nombre en líneas de como mucho `limite` caracteres.

    Dos líneas como máximo: la tercera se corta con puntos suspensivos. El nombre
    entero sigue en el brief y en la etiqueta accesible del dibujo.
    """
    palabras: list[str] = []
    for palabra in texto.split():
        while len(palabra) > limite:
            palabras.append(palabra[:limite])
            palabra = palabra[limite:]
        if palabra:
            palabras.append(palabra)

    lineas: list[str] = []
    for palabra in palabras:
        if lineas and len(lineas[-1]) + 1 + len(palabra) <= limite:
            lineas[-1] = f"{lineas[-1]} {palabra}"
        else:
            lineas.append(palabra)

    if len(lineas) > MAXIMO_LINEAS:
        lineas = lineas[:MAXIMO_LINEAS]
        lineas[-1] = lineas[-1][: limite - 1].rstrip() + "…"
    return lineas or [""]


def _num(valor: float) -> int | float:
    """Un número para el dibujo: entero si lo es, con un decimal si no."""
    return int(valor) if float(valor).is_integer() else round(valor, 1)


def _etiqueta(piezas: list[Pieza]) -> str:
    """El nombre accesible del dibujo: las piezas, en orden, y cuáles usan IA."""
    if not piezas:
        return f"Diagrama del proyecto: {PENDIENTE}, sin piezas"
    nombres = ", ".join(f"{p.nombre} (con IA)" if p.ia else p.nombre for p in piezas)
    return f"Diagrama del proyecto: {nombres}"


def dibujo(brief: Brief) -> dict:
    """Los datos que necesita el dibujo de la cadena. Ni HTML ni SVG.

    Una caja por pieza, en el orden del brief, y una flecha por hueco. Las cajas
    son iguales: la cadena se lee como una secuencia de pasos, no como bloques de
    tamaños distintos.
    """
    limite = int((ANCHO_MAX - RELLENO_CAJA) / ANCHO_CARACTER)
    lineas = [_envolver(p.nombre, limite) for p in brief.piezas]
    largo = max((len(l) for ls in lineas for l in ls), default=0)
    ancho = min(ANCHO_MAX, max(ANCHO_MIN, round(largo * ANCHO_CARACTER + RELLENO_CAJA)))
    paso = ancho + SEPARACION
    centro = MARGEN + ALTO_CAJA / 2

    cajas: list[dict] = []
    flechas: list[dict] = []
    for i, (pieza, propias) in enumerate(zip(brief.piezas, lineas)):
        x = MARGEN + i * paso
        cajas.append({
            "nombre": pieza.nombre,
            "ia": pieza.ia,
            "x": x,
            "ancho": ancho,
            "cx": _num(x + ancho / 2),
            "lineas": [
                {
                    "texto": texto,
                    "y": _num(centro + (j - (len(propias) - 1) / 2) * INTERLINEA + 4.5),
                }
                for j, texto in enumerate(propias)
            ],
        })
        if i:
            flechas.append({"x1": x - SEPARACION + 4, "x2": x - 4, "y": _num(centro)})

    return {
        "caja": {"y": MARGEN, "alto": ALTO_CAJA},
        "piezas": cajas,
        "flechas": flechas,
        "ancho": MARGEN * 2 + len(cajas) * ancho + max(0, len(cajas) - 1) * SEPARACION,
        "alto": MARGEN * 2 + ALTO_CAJA,
        "hay_ia": any(p.ia for p in brief.piezas),
        "etiqueta": _etiqueta(brief.piezas),
    }


def piezas_de(markdown: str) -> list[Pieza]:
    """Las piezas de la tabla de la sección 4 de un brief ya escrito.

    El brief se edita en Obsidian, así que la pantalla dibuja lo que el archivo
    dice hoy y no lo que se dijo al crearlo.
    """
    piezas: list[Pieza] = []
    dentro = False
    for linea in markdown.splitlines():
        limpia = linea.strip()
        if limpia.startswith("## "):
            dentro = limpia.startswith("## 4.")
            continue
        if not dentro or not limpia.startswith("|"):
            continue
        celdas = [c.strip() for c in limpia.strip("|").split("|")]
        if len(celdas) < 3:
            continue
        nombre = celdas[0]
        # La cabecera, la línea de guiones y la fila de un brief sin piezas.
        if not nombre or nombre.lower() == "pieza" or set(nombre) <= {"-", ":"}:
            continue
        if nombre.lower().startswith(PENDIENTE):
            continue
        piezas.append(
            Pieza(nombre=nombre, hace=celdas[1], ia=celdas[2].lower().startswith("s"))
        )
    return piezas


# --- Markdown ----------------------------------------------------------------

def a_markdown(brief: Brief, cuando: date | None = None) -> str:
    cuando = cuando or date.today()
    faltan = brief.faltantes()

    piezas = (
        "\n".join(
            f"| {p.nombre} | {p.hace or PENDIENTE} | {'Sí' if p.ia else 'No'} |"
            for p in brief.piezas
        )
        or f"| {PENDIENTE} | sin definir | — |"
    )

    huecos = list(brief.huecos)
    for seccion in faltan:
        huecos.append(f"{seccion}: la idea no lo dice")

    return f"""---
tipo: proyecto
clasificacion: internal
fuente: victoria-designer
fecha: {cuando.isoformat()}
---

# {brief.nombre}

## 1. Problema

{brief.problema.strip() or f"{PENDIENTE}: la idea no dice qué duele hoy."}

## 2. Resultado buscado

{brief.resultado.strip() or f"{PENDIENTE}: la idea no dice qué es cierto al terminar."}

## 3. Alcance

**Dentro**

{_lista(brief.dentro)}

**Fuera**

{_lista(brief.fuera, f"{PENDIENTE}: lo que queda fuera es la parte que evita el desborde")}

## 4. Piezas

| Pieza | Qué hace | ¿Necesita IA? |
| --- | --- | --- |
{piezas}

## 5. Diagrama

```mermaid
{diagrama(brief)}
```

## 6. Primer paso

{brief.primer_paso.strip() or f"{PENDIENTE}: falta la acción más chica que produce algo observable."}

## 7. Preguntas abiertas

{_lista(brief.preguntas, "ninguna")}

## 8. Huecos

{_lista(huecos, "ninguno")}
"""


# --- Escritura ---------------------------------------------------------------

def crear(raiz_vault: Path, brief: Brief, cuando: date | None = None) -> Resultado:
    """Escribe `Proyectos/<slug>/brief.md`. Nunca pisa uno existente."""
    if not brief.nombre.strip():
        return Resultado(ok=False, error="falta el nombre del proyecto")

    if not raiz_vault.is_dir():
        return Resultado(ok=False, error=f"el vault no está en este equipo: {raiz_vault}")

    carpeta = raiz_vault / CARPETA / slug(brief.nombre)
    ruta = carpeta / "brief.md"
    faltantes = tuple(brief.faltantes())

    if ruta.is_file():
        return Resultado(ok=True, ruta=ruta, existia=True, faltantes=faltantes)

    carpeta.mkdir(parents=True, exist_ok=True)
    ruta.write_text(a_markdown(brief, cuando), encoding="utf-8", newline="\n")
    return Resultado(ok=True, ruta=ruta, faltantes=faltantes)


def listar(raiz_vault: Path) -> list[dict]:
    """Los proyectos que ya existen, para mostrarlos en el dashboard."""
    carpeta = raiz_vault / CARPETA
    if not carpeta.is_dir():
        return []
    salida = []
    for d in sorted(carpeta.iterdir()):
        brief = d / "brief.md"
        if not d.is_dir() or not brief.is_file():
            continue
        texto = brief.read_text(encoding="utf-8", errors="replace")
        titulo = d.name
        for linea in texto.splitlines():
            if linea.startswith("# "):
                titulo = linea[2:].strip()
                break
        salida.append({
            "slug": d.name,
            "titulo": titulo,
            "dibujo": dibujo(Brief(nombre=titulo, piezas=piezas_de(texto))),
        })
    return salida
