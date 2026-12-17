"""Rutas web y API del módulo de clima."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse


def crear_router(shell) -> APIRouter:
    """Construye el router de clima leyendo estado dinámico desde `shell`."""
    router = APIRouter()

    @router.get("/modulo/clima", response_class=HTMLResponse)
    def vista_clima(request: Request):
        clima = next((m for m in shell.modulos if m.nombre == "clima"), None)
        if clima is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )

        resultado = clima.queries()["prevision"]()
        return shell.plantillas.TemplateResponse(
            request, "clima.html", shell._contexto(request, activo="clima", datos=resultado)
        )

    @router.get("/api/clima")
    def api_clima():
        """La misma query, en JSON. Un módulo expone contrato, no una sola vista."""
        clima = next((m for m in shell.modulos if m.nombre == "clima"), None)
        if clima is None:
            return {"error": "módulo no disponible"}
        return clima.queries()["prevision"]()

    return router
