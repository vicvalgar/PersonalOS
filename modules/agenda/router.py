"""Rutas web del módulo de agenda."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse


def crear_router(shell) -> APIRouter:
    """Construye el router de agenda leyendo estado dinámico desde `shell`."""
    router = APIRouter()

    @router.get("/modulo/agenda", response_class=HTMLResponse)
    def vista_agenda(request: Request, mes: str = ""):
        """El mes de la agenda, en la misma forma que `/mes` en el chat.

        Es la página que la barra ya enlaza, y no la rejilla de calendario (T8): sirve
        para ver lo que hay puesto mientras los recordatorios se crean y se marcan por
        Telegram. Un `?mes=` que no se entiende vuelve al mes de hoy en vez de romper
        la pantalla.
        """
        agenda_modulo = next((m for m in shell.modulos if m.nombre == "agenda"), None)
        if agenda_modulo is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )
        datos = agenda_modulo.queries()["del_mes"](mes)
        return shell.plantillas.TemplateResponse(
            request,
            "agenda.html",
            shell._contexto(
                request,
                activo="agenda",
                texto=datos["texto"],
                mes_valor=f"{datos['anio']:04d}-{datos['mes']:02d}",
            ),
        )

    return router
