"""VictorIA · shell del dashboard.

Arranque:
    uvicorn app:app --reload --port 8000

El shell no conoce ningún módulo por su nombre: los recorre desde el registro.
Si un módulo falta, el dashboard sigue funcionando (ADR 003, regla 1).
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from fastapi import Body, FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from core import config as cfg
from core import db
from core import router as rt
from modules.designer import service as dsp
from modules import registry

RAIZ = Path(__file__).resolve().parent
UI = RAIZ / "ui"

config = cfg.cargar()
RUTA_DB = config.datos / "victoria.db"


def abrir_conexion():
    """Una conexión por consulta: SQLite no cruza hilos."""
    return db.conectar(RUTA_DB)


@contextmanager
def conexion():
    """Gestor de contexto: abre, entrega y cierra. Los módulos no cierran nada."""
    conn = db.conectar(RUTA_DB)
    try:
        yield conn
    finally:
        conn.close()


modulos = registry.construir(conexion, config)

# Las tablas del router son de un servicio del core, no de un módulo: el log de
# llamadas externas tiene que existir aunque no haya ningún módulo que lo use.
with abrir_conexion() as _c:
    db.inicializar(_c, registry.tablas_de(modulos) + rt.TABLAS)

app = FastAPI(title="VictorIA", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=UI / "static"), name="static")
plantillas = Jinja2Templates(directory=str(UI / "templates"))


def _avisos() -> list[str]:
    """Lo que el usuario tiene que saber al abrir el dashboard."""
    avisos: list[str] = []
    for vault in config.vaults:
        if not vault.presente:
            avisos.append(f"El vault «{vault.nombre}» no está en este equipo.")
    if config.env_leido is None:
        avisos.append("No hay .env: las claves y las rutas usan valores por defecto.")
    return avisos


def _contexto(request: Request, activo: str, **extra) -> dict:
    return {
        "request": request,
        "modulos": modulos,
        "activo": activo,
        "avisos": _avisos(),
        **extra,
    }


@app.get("/", response_class=HTMLResponse)
def inicio(request: Request):
    """Redirige al primer módulo. Sin módulos, muestra el estado vacío."""
    if not modulos:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )
    # La bandeja primero: es lo que cambia y lo que el usuario viene a ver.
    primero = next((m for m in modulos if m.nombre == "captura"), modulos[0])
    if primero.nombre == "captura":
        return plantillas.TemplateResponse(
            request, "bandeja.html",
            _contexto(request, activo="captura", datos=primero.queries()["bandeja"]()),
        )
    return plantillas.TemplateResponse(
        request, "clima.html", _contexto(request, activo=primero.nombre)
    )


@app.get("/modulo/clima", response_class=HTMLResponse)
def vista_clima(request: Request):
    clima = next((m for m in modulos if m.nombre == "clima"), None)
    if clima is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )

    resultado = clima.queries()["prevision"]()
    return plantillas.TemplateResponse(
        request, "clima.html", _contexto(request, activo="clima", datos=resultado)
    )


@app.get("/modulo/captura", response_class=HTMLResponse)
def vista_bandeja(request: Request):
    captura = next((m for m in modulos if m.nombre == "captura"), None)
    if captura is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )
    return plantillas.TemplateResponse(
        request, "bandeja.html",
        _contexto(request, activo="captura", datos=captura.queries()["bandeja"]()),
    )


@app.get("/modulo/designer", response_class=HTMLResponse)
def vista_designer(request: Request):
    d = next((m for m in modulos if m.nombre == "designer"), None)
    if d is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )
    return plantillas.TemplateResponse(
        request, "designer.html",
        _contexto(request, activo="designer", datos={"lista": d.queries()["listar"]()}),
    )


@app.post("/api/designer")
def api_designer(cuerpo: dict = Body(...)):
    d = next((m for m in modulos if m.nombre == "designer"), None)
    if d is None:
        return {"ok": False, "error": "módulo no disponible"}

    piezas = [
        dsp.Pieza(
            nombre=str(p.get("nombre", "")).strip(),
            hace=str(p.get("hace", "")).strip(),
            ia=bool(p.get("ia", False)),
        )
        for p in (cuerpo.get("piezas") or [])
        if str(p.get("nombre", "")).strip()
    ]

    brief = dsp.Brief(
        nombre=str(cuerpo.get("nombre", "")).strip(),
        problema=str(cuerpo.get("problema", "")).strip(),
        resultado=str(cuerpo.get("resultado", "")).strip(),
        dentro=[str(x).strip() for x in (cuerpo.get("dentro") or []) if str(x).strip()],
        fuera=[str(x).strip() for x in (cuerpo.get("fuera") or []) if str(x).strip()],
        piezas=piezas,
        primer_paso=str(cuerpo.get("primer_paso", "")).strip(),
    )

    r = d.commands()["crear"](brief)
    return {
        "ok": r.ok,
        "existia": r.existia,
        "error": r.error,
        "ruta": str(r.ruta) if r.ruta else "",
        "faltantes": list(r.faltantes),
    }


def _grafico(serie: list[dict], ancho: int = 720, alto: int = 180) -> dict:
    """Convierte la serie de valoraciones en puntos SVG.

    Se calcula acá y no en la plantilla porque una polilínea necesita aritmética
    y Jinja no es el sitio para eso.
    """
    if len(serie) < 2:
        return {"puntos": "", "ancho": ancho, "alto": alto, "min": "", "max": "",
                "primero": "", "ultimo": "", "variacion": ""}

    valores = [float(x["valor"]) for x in serie]
    vmin, vmax = min(valores), max(valores)
    margen = (vmax - vmin) * 0.12 or max(1.0, vmax * 0.02)
    bajo, alto_rango = vmin - margen, vmax + margen
    rango = alto_rango - bajo or 1.0

    paso = ancho / (len(valores) - 1)
    puntos = " ".join(
        f"{i * paso:.1f},{alto - (v - bajo) / rango * alto:.1f}"
        for i, v in enumerate(valores)
    )
    variacion = valores[-1] - valores[0]
    pct = (variacion / valores[0] * 100) if valores[0] else 0.0

    return {
        "puntos": puntos, "ancho": ancho, "alto": alto,
        "min": f"{vmin:,.2f}", "max": f"{vmax:,.2f}",
        "primero": serie[0]["fecha"], "ultimo": serie[-1]["fecha"],
        "variacion": f"{variacion:+,.2f} ({pct:+.1f}%)",
        "sube": variacion >= 0,
    }


@app.get("/modulo/cartera", response_class=HTMLResponse)
def vista_cartera(request: Request):
    c = next((m for m in modulos if m.nombre == "cartera"), None)
    if c is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )
    datos = c.queries()["cartera"]()
    serie = c.queries()["historial"]()
    datos["historial"] = serie
    datos["mapeos"] = c.queries()["mapeos"]()
    datos["grafico"] = _grafico(serie)
    return plantillas.TemplateResponse(
        request, "cartera.html",
        _contexto(request, activo="cartera", datos=datos),
    )


@app.post("/api/cartera")
def api_cartera(cuerpo: dict = Body(...)):
    c = next((m for m in modulos if m.nombre == "cartera"), None)
    if c is None:
        return {"ok": False, "error": "módulo no disponible"}
    return c.commands()["registrar"](cuerpo)


@app.post("/api/cartera/actualizar")
def api_cartera_actualizar():
    c = next((m for m in modulos if m.nombre == "cartera"), None)
    if c is None:
        return {"ok": False, "error": "módulo no disponible"}
    return c.commands()["actualizar"]()


@app.post("/api/cartera/actualizar_fondos")
def api_cartera_fondos():
    c = next((m for m in modulos if m.nombre == "cartera"), None)
    if c is None:
        return {"ok": False, "error": "módulo no disponible"}
    return c.commands()["actualizar_fondos"]()


@app.post("/api/cartera/mapear")
def api_cartera_mapear(cuerpo: dict = Body(...)):
    c = next((m for m in modulos if m.nombre == "cartera"), None)
    if c is None:
        return {"ok": False, "error": "módulo no disponible"}
    return c.commands()["mapear"](
        str(cuerpo.get("instrumento", "")).strip(),
        str(cuerpo.get("ticker", "")).strip(),
        str(cuerpo.get("clase", "accion")).strip(),
        str(cuerpo.get("moneda", "EUR")).strip(),
    )


@app.get("/api/bandeja")
def api_bandeja():
    captura = next((m for m in modulos if m.nombre == "captura"), None)
    if captura is None:
        return {"error": "módulo no disponible"}
    return captura.queries()["bandeja"]()


@app.get("/api/clima")
def api_clima():
    """La misma query, en JSON. Un módulo expone contrato, no una sola vista."""
    clima = next((m for m in modulos if m.nombre == "clima"), None)
    if clima is None:
        return {"error": "módulo no disponible"}
    return clima.queries()["prevision"]()


@app.get("/estado")
def estado():
    """Diagnóstico mínimo: qué está activo y qué falta."""
    return {
        "modulos": [
            {
                "nombre": m.nombre,
                "titulo": m.titulo,
                "clasificacion": m.clasificacion,
                "necesita_llm": m.necesita_llm,
                "tablas": len(m.tablas),
            }
            for m in modulos
        ],
        "vaults": [
            {"nombre": v.nombre, "presente": v.presente, "clasificacion": v.clasificacion}
            for v in config.vaults
        ],
        "avisos": _avisos(),
        "router": {
            "clasificacion_por_defecto": rt.normalizar_clasificacion(None),
            "proveedores": [
                p.nombre for p in rt.cargar_configuracion(config.proveedores).proveedores
            ],
        },
    }
