"""Rutas web y API del módulo Lector."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from core import router as rt
from modules.reader import service as lectura

VELOCIDADES_LECTOR = ("0.90", "0.95", "1.00", "1.05", "1.10", "1.15", "1.20")


def _vista_lector(valor: str) -> str:
    return "articulo" if str(valor or "").strip().lower() == "articulo" else "parrafo"


def _extraer_lector(origen: str, tipo: str) -> dict:
    """El texto de la fuente, según lo que el usuario dijo que era.

    El tipo lo elige él y no se adivina por la extensión: una URL sin `.pdf` y un
    PDF sin `.pdf` existen, y adivinar mal da un error que no explica nada. Un
    tipo que no se conoce se dice, en vez de caer a URL en silencio.
    """
    if not origen:
        raise lectura.ErrorLector(
            "Falta la dirección o la ruta de lo que querés leer"
        )
    if tipo == "url":
        return lectura.extraer_url(origen)
    if tipo == "pdf":
        return lectura.extraer_pdf(Path(origen))
    if tipo == "nota":
        return lectura.extraer_nota(Path(origen))
    raise lectura.ErrorLector(
        f"No sé leer «{tipo}»: elegí artículo web, PDF o nota del vault"
    )


def crear_router(shell) -> APIRouter:
    """Construye el router del Lector leyendo estado dinámico desde `shell`."""
    router = APIRouter()

    def _modulo_lector():
        """El módulo Lector, o None: el shell no lo conoce de antemano."""
        return shell._modulo("lector")

    def _datos_lector(documento_id: int | None = None, vista: str = "parrafo") -> dict:
        """Lo que pinta la pantalla: el documento en curso, su párrafo y la lista.

        Todo lo deriva el servicio; acá sólo se recorta a lo que la plantilla pinta.
        Levanta `lectura.ErrorLector` si el documento no existe: quien llama decide
        si eso es la pantalla con el error o un 404.
        """
        vista_norm = _vista_lector(vista)
        datos = {
            "documento": None,
            "parrafo": None,
            "parrafos_lista": [],
            "estadisticas": None,
            "citas": [],
            "resumen": None,
            "es_publico": False,
            "vista": vista_norm,
            "velocidad": lectura.VELOCIDAD_POR_DEFECTO,
            "velocidades": VELOCIDADES_LECTOR,
            "documentos": [],
            "error": "",
            "origen": "",
            "tipo": "url",
        }
        lector = _modulo_lector()
        if lector is None:
            return datos

        consultas = lector.queries()
        datos["documentos"] = [
            {
                **documento,
                "url_original": (
                    str(documento.get("origen") or "").strip()
                    if str(documento.get("origen") or "").strip().lower().startswith(("http://", "https://"))
                    else ""
                ),
                "estado": consultas["estado"](documento["id"]),
            }
            for documento in consultas["documentos"]()
        ]
        if documento_id is None:
            return datos

        documento = consultas["documento"](documento_id)
        estado = consultas["estado"](documento_id)
        parrafos = documento["parrafos"]
        total = len(parrafos)
        indice = min(max(estado["parrafo"], 0), max(total - 1, 0))
        origen_raw = str(documento.get("origen") or "").strip()
        url_original = origen_raw if origen_raw.lower().startswith(("http://", "https://")) else ""
        datos["documento"] = {
            "id": documento["id"],
            "titulo": documento["titulo"] or "Sin título",
            "fuente": documento["fuente"],
            "origen": origen_raw,
            "url_original": url_original,
        }
        datos["es_publico"] = bool(url_original)
        datos["resumen"] = consultas["resumen"](documento_id)
        datos["estadisticas"] = lectura.estadisticas_lectura(parrafos, indice)
        datos["parrafos_lista"] = [
            {
                "indice": i,
                "numero": i + 1,
                "texto": p,
                "actual": i == indice,
            }
            for i, p in enumerate(parrafos)
        ]
        with shell.conexion() as conn:
            datos["citas"] = lectura.listar_citas(conn, documento_id)
        datos["parrafo"] = {
            "indice": indice,
            "numero": indice + 1,
            "total": total,
            "texto": parrafos[indice] if parrafos else "",
        }
        datos["velocidad"] = estado["velocidad"]
        return datos

    def _pantalla_lector(request: Request, datos: dict):
        """La pantalla del Lector, con el estado que se haya podido derivar."""
        return shell.plantillas.TemplateResponse(
            request, "lector.html", shell._contexto(request, activo="lector", datos=datos)
        )

    def _lector_con_error(request: Request, error: str, documento_id: int | None = None):
        """La pantalla con un error del servicio: un mensaje, nunca un 500."""
        datos = _datos_lector()
        if documento_id is not None:
            try:
                datos = _datos_lector(documento_id)
            except lectura.ErrorLector:
                pass
        datos["error"] = error
        return _pantalla_lector(request, datos)

    @router.get("/modulo/lector", response_class=HTMLResponse)
    def vista_lector(request: Request, documento: str = "", vista: str = "parrafo"):
        """El formulario si no hay documento; el reproductor si lo hay."""
        if _modulo_lector() is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )
        if not documento.strip():
            return _pantalla_lector(request, _datos_lector(vista=vista))
        try:
            datos = _datos_lector(shell._entero(documento, "documento"), vista=vista)
        except lectura.ErrorLector as error:
            return _lector_con_error(request, str(error))
        return _pantalla_lector(request, datos)

    @router.post("/modulo/lector/guardar")
    async def guardar_lector(request: Request):
        """Extrae la fuente, la guarda y redirige al reproductor."""
        if _modulo_lector() is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )

        campos = shell._formulario(await request.body())
        origen = campos.get("origen", "").strip()
        tipo = campos.get("tipo", "").strip() or "url"

        try:
            extraccion = await run_in_threadpool(_extraer_lector, origen, tipo)
        except lectura.ErrorLector as error:
            datos = _datos_lector()
            datos.update({"error": str(error), "origen": origen, "tipo": tipo})
            return _pantalla_lector(request, datos)

        if extraccion["error"]:
            datos = _datos_lector()
            datos.update({"error": extraccion["error"], "origen": origen, "tipo": tipo})
            return _pantalla_lector(request, datos)

        resultado = await run_in_threadpool(_modulo_lector().commands()["guardar"], extraccion)
        if not resultado.get("ok"):
            datos = _datos_lector()
            datos.update(
                {
                    "error": resultado.get("error") or "No se pudo guardar el documento",
                    "origen": origen,
                    "tipo": tipo,
                }
            )
            return _pantalla_lector(request, datos)
        return RedirectResponse(
            f"/modulo/lector?documento={resultado['id']}", status_code=303
        )

    @router.post("/modulo/lector/avanzar")
    async def avanzar_lector(request: Request):
        """Mueve el párrafo y vuelve al reproductor. En los bordes, no se mueve."""
        if _modulo_lector() is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )

        campos = shell._formulario(await request.body())
        documento_id = None
        try:
            documento_id = shell._entero(campos.get("documento", ""), "documento")
            delta = shell._entero(campos.get("delta", "1"), "salto")
            resultado = _modulo_lector().commands()["avanzar"](documento_id, delta)
        except lectura.ErrorLector as error:
            return _lector_con_error(request, str(error), documento_id)

        if not resultado.get("ok"):
            return _lector_con_error(
                request, resultado.get("error") or "No se pudo avanzar", documento_id
            )
        return RedirectResponse(
            f"/modulo/lector?documento={documento_id}", status_code=303
        )

    @router.post("/modulo/lector/velocidad")
    async def velocidad_lector(request: Request):
        """Cambia la velocidad de lectura y vuelve al reproductor."""
        if _modulo_lector() is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )

        campos = shell._formulario(await request.body())
        documento_id = None
        try:
            documento_id = shell._entero(campos.get("documento", ""), "documento")
            resultado = _modulo_lector().commands()["velocidad"](
                documento_id, campos.get("velocidad", "")
            )
        except lectura.ErrorLector as error:
            return _lector_con_error(request, str(error), documento_id)

        if not resultado.get("ok"):
            return _lector_con_error(
                request, resultado.get("error") or "No se pudo cambiar la velocidad",
                documento_id,
            )
        return RedirectResponse(
            f"/modulo/lector?documento={documento_id}", status_code=303
        )

    @router.post("/modulo/lector/resumir")
    async def resumir_lector(request: Request):
        """Resume el documento vía Router (public en URLs, private en PDFs/notas) y redirige con 303."""
        if _modulo_lector() is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )

        campos = shell._formulario(await request.body())
        documento_id = None
        vista = _vista_lector(campos.get("vista", "parrafo"))
        formato = campos.get("formato", "").strip() or "estandar"
        try:
            documento_id = shell._entero(campos.get("documento", ""), "documento")
        except lectura.ErrorLector as error:
            return _lector_con_error(request, str(error), documento_id)

        escalar = shell._marcado(campos, "escalar")

        def _correr():
            with shell.conexion() as conn:
                router_ia = rt.Router.desde_config(shell.config, conn=conn)
                return _modulo_lector().commands()["resumir"](
                    documento_id, router=router_ia, escalar=escalar, formato=formato
                )

        resultado = await run_in_threadpool(_correr)
        if not resultado.get("ok"):
            return _lector_con_error(
                request,
                resultado.get("error") or "No se pudo resumir el documento",
                documento_id,
            )
        destino = f"/modulo/lector?documento={documento_id}"
        if vista == "articulo":
            destino += "&vista=articulo"
        return RedirectResponse(destino, status_code=303)

    @router.post("/modulo/lector/ir")
    async def ir_lector(request: Request):
        """Salta directamente a un párrafo concreto y redirige con 303."""
        if _modulo_lector() is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )

        campos = shell._formulario(await request.body())
        documento_id = None
        vista = _vista_lector(campos.get("vista", "parrafo"))
        try:
            documento_id = shell._entero(campos.get("documento", ""), "documento")
            indice = shell._entero(campos.get("indice", ""), "párrafo")
            with shell.conexion() as conn:
                lectura.ir_a_parrafo(conn, documento_id, indice)
        except lectura.ErrorLector as error:
            return _lector_con_error(request, str(error), documento_id)

        destino = f"/modulo/lector?documento={documento_id}"
        if vista == "articulo":
            destino += "&vista=articulo"
        return RedirectResponse(destino, status_code=303)

    @router.post("/modulo/lector/cita")
    async def cita_lector(request: Request):
        """Guarda un párrafo destacado como cita del documento y redirige con 303."""
        if _modulo_lector() is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )

        campos = shell._formulario(await request.body())
        documento_id = None
        vista = _vista_lector(campos.get("vista", "parrafo"))
        nota = campos.get("nota", "").strip()
        try:
            documento_id = shell._entero(campos.get("documento", ""), "documento")
            indice = shell._entero(campos.get("indice", ""), "párrafo")
            with shell.conexion() as conn:
                lectura.guardar_cita(conn, documento_id, indice, nota=nota)
        except lectura.ErrorLector as error:
            return _lector_con_error(request, str(error), documento_id)

        destino = f"/modulo/lector?documento={documento_id}"
        if vista == "articulo":
            destino += "&vista=articulo"
        return RedirectResponse(destino, status_code=303)

    @router.get("/api/lector/citas")
    def api_lector_citas(documento: str = ""):
        """Lista las citas guardadas para un documento del Lector."""
        if _modulo_lector() is None:
            return JSONResponse(status_code=404, content={"error": "módulo no disponible"})
        try:
            documento_id = shell._entero(documento, "documento")
            with shell.conexion() as conn:
                lectura.documento(conn, documento_id)
                citas = lectura.listar_citas(conn, documento_id)
        except lectura.ErrorLector as error:
            return JSONResponse(status_code=404, content={"error": str(error)})
        return {"documento_id": documento_id, "citas": citas}

    @router.get("/api/lector/audio")
    def audio_lector(documento: str = "", parrafo: str = "", parte: str = ""):
        """El audio del párrafo o del resumen guardado, sintetizado y cacheado en disco."""
        if _modulo_lector() is None:
            return JSONResponse(
                status_code=404, content={"error": "módulo no disponible"}
            )

        consultas = _modulo_lector().queries()
        try:
            documento_id = shell._entero(documento, "documento")
            datos = consultas["documento"](documento_id)
            estado = consultas["estado"](documento_id)
        except lectura.ErrorLector as error:
            return JSONResponse(status_code=404, content={"error": str(error)})

        if parte.strip().lower() == "resumen":
            resumen = consultas["resumen"](documento_id)
            if not resumen or not str(resumen.get("resumen") or "").strip():
                return JSONResponse(
                    status_code=404,
                    content={"error": "El documento no tiene un resumen guardado"},
                )
            texto_audio = str(resumen["resumen"]).strip()
        else:
            try:
                indice = shell._entero(parrafo, "párrafo")
            except lectura.ErrorLector as error:
                return JSONResponse(status_code=404, content={"error": str(error)})
            parrafos = datos["parrafos"]
            if not 0 <= indice < len(parrafos):
                return JSONResponse(
                    status_code=404,
                    content={"error": f"El documento no tiene un párrafo {indice + 1}"},
                )
            texto_audio = parrafos[indice]

        try:
            audio, media_type = lectura.audio_cacheado(
                texto_audio, velocidad=estado["velocidad"], carpeta=shell.CARPETA_AUDIO
            )
        except (RuntimeError, ValueError) as error:
            return JSONResponse(status_code=503, content={"error": str(error)})

        return Response(
            content=audio, media_type=media_type, headers={"Cache-Control": "no-store"}
        )

    return router
