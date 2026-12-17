"""Rutas web y API del módulo de mercados y cartera."""

from __future__ import annotations

from fastapi import APIRouter, Body, Request
from fastapi.responses import HTMLResponse

from modules.markets import service as mercados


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


def crear_router(shell) -> APIRouter:
    """Construye el router de mercados leyendo estado dinámico desde `shell`."""
    router = APIRouter()

    @router.get("/modulo/cartera", response_class=HTMLResponse)
    def vista_cartera(request: Request):
        c = next((m for m in shell.modulos if m.nombre == "cartera"), None)
        if c is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )
        # Los precios se piden solos al abrir la pantalla. Corre en un hilo aparte y
        # se espera un presupuesto corto: si la descarga entra, esta misma pintada
        # trae los números nuevos; si no, trae los que hay y el hilo termina igual.
        # Frena el intervalo de `INTERVALO_REFRESCO`, así que abrir Cartera diez
        # veces seguidas no son diez salidas a la red.
        c.refrescar_si_toca()
        datos = c.queries()["cartera"]()
        serie = c.queries()["historial"]()
        datos["historial"] = serie
        datos["mapeos"] = c.queries()["mapeos"]()
        datos["grafico"] = _grafico(serie)
        with shell.conexion() as conn:
            datos["riesgo"] = mercados.metricas_riesgo(conn, clases=("accion", "materia"))
        return shell.plantillas.TemplateResponse(
            request, "cartera.html",
            shell._contexto(request, activo="cartera", datos=datos),
        )

    @router.post("/api/cartera")
    def api_cartera(cuerpo: dict = Body(...)):
        c = next((m for m in shell.modulos if m.nombre == "cartera"), None)
        if c is None:
            return {"ok": False, "error": "módulo no disponible"}
        return c.commands()["registrar"](cuerpo)

    @router.post("/api/cartera/actualizar")
    def api_cartera_actualizar():
        c = next((m for m in shell.modulos if m.nombre == "cartera"), None)
        if c is None:
            return {"ok": False, "error": "módulo no disponible"}
        return c.commands()["actualizar"]()

    @router.post("/api/cartera/actualizar_fondos")
    def api_cartera_fondos():
        c = next((m for m in shell.modulos if m.nombre == "cartera"), None)
        if c is None:
            return {"ok": False, "error": "módulo no disponible"}
        return c.commands()["actualizar_fondos"]()

    @router.post("/api/cartera/mapear")
    def api_cartera_mapear(cuerpo: dict = Body(...)):
        c = next((m for m in shell.modulos if m.nombre == "cartera"), None)
        if c is None:
            return {"ok": False, "error": "módulo no disponible"}
        return c.commands()["mapear"](
            str(cuerpo.get("instrumento", "")).strip(),
            str(cuerpo.get("ticker", "")).strip(),
            str(cuerpo.get("clase", "accion")).strip(),
            str(cuerpo.get("moneda", "EUR")).strip(),
        )

    @router.get("/api/cartera/evolucion")
    def api_cartera_evolucion(ambito: str = "mercado"):
        c = next((m for m in shell.modulos if m.nombre == "cartera"), None)
        if c is None:
            return {"ok": False, "error": "módulo no disponible"}
        evo = c.queries()["evolucion"](solo_mercado=(ambito != "total"), refrescar=False)
        return {"ok": True, **evo}

    @router.post("/api/cartera/evolucion/importar")
    def api_cartera_evolucion_importar(cuerpo: dict = Body(...)):
        c = next((m for m in shell.modulos if m.nombre == "cartera"), None)
        if c is None:
            return {"ok": False, "error": "módulo no disponible"}
        puntos = cuerpo.get("puntos")
        ambito = str(cuerpo.get("ambito", "mercado")).strip() or "mercado"
        return c.commands()["importar_valoraciones"](puntos, ambito=ambito)

    @router.get("/api/cartera/riesgo")
    def api_cartera_riesgo(benchmark: str = "", ambito: str = "mercado"):
        """Métricas cuantitativas de riesgo, exposición por divisa, HHI y benchmark."""
        c = next((m for m in shell.modulos if m.nombre == "cartera"), None)
        if c is None:
            return {"ok": False, "error": "módulo no disponible"}
        clases = ("accion", "materia") if ambito != "total" else None
        with shell.conexion() as conn:
            riesgo = mercados.metricas_riesgo(
                conn,
                clases=clases,
                benchmark=benchmark.strip() or None,
            )
        return {"ok": True, **riesgo}

    return router
