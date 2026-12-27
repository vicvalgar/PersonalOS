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
        anio, num_mes = datos["anio"], datos["mes"]
        prev_anio, prev_mes = (anio - 1, 12) if num_mes == 1 else (anio, num_mes - 1)
        sig_anio, sig_mes = (anio + 1, 1) if num_mes == 12 else (anio, num_mes + 1)
        from core import recordatorios

        hoy = recordatorios.ahora()
        return shell.plantillas.TemplateResponse(
            request,
            "agenda.html",
            shell._contexto(
                request,
                activo="agenda",
                anio=anio,
                mes=num_mes,
                nombre_mes=datos["nombre"],
                items=datos["filas"],
                mes_anterior=f"{prev_anio:04d}-{prev_mes:02d}",
                mes_siguiente=f"{sig_anio:04d}-{sig_mes:02d}",
                mes_hoy=f"{hoy.year:04d}-{hoy.month:02d}",
                texto=datos["texto"],
                mes_valor=f"{anio:04d}-{num_mes:02d}",
            ),
        )

    return router
