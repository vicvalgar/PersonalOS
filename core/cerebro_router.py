"""Rutas web y API del Segundo Cerebro, consumo y alertas proactivas."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Body, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from core import proactivo
from core import router as rt
from core.config import _es_directorio


def vaults_para_cerebro(shell) -> list[dict]:
    """Vaults activos en este dispositivo, con soporte de `VICTORIA_VAULT_ROOT`."""
    from core import cerebro

    salida: list[dict] = []
    env_root = (os.environ.get("VICTORIA_VAULT_ROOT") or "").strip()
    movil_default = Path("/root/vaults/OBSIDIAN_CEREBRO")
    override_general: Path | None = None
    if env_root:
        override_general = Path(env_root)
    elif _es_directorio(movil_default):
        override_general = movil_default

    vio_general = False
    for v in getattr(shell.config, "vaults", ()) or ():
        ruta = v.ruta
        if v.nombre == "general" and override_general is not None:
            if env_root or not _es_directorio(ruta):
                ruta = override_general
        if v.nombre == "general":
            vio_general = True
        salida.append({
            "nombre": v.nombre,
            "ruta": ruta,
            "excluir": v.excluir,
            "incluir": v.incluir,
        })

    if not vio_general and override_general is not None:
        salida.append({
            "nombre": "general",
            "ruta": override_general,
            "excluir": tuple(cerebro.EXCLUIR_DEFECTO),
            "incluir": (),
        })
    return salida


def crear_router(shell) -> APIRouter:
    """Construye el router de cerebro, consumo y alertas leyendo estado desde `shell`."""
    router = APIRouter()

    @router.get("/consumo", response_class=HTMLResponse)
    def vista_consumo(request: Request):
        """Consumo de API combinado."""
        from core import consumo as consumo_srv

        with shell.conexion() as conn:
            datos = consumo_srv.datos_consumo(conn)
        return shell.plantillas.TemplateResponse(
            request, "consumo.html", shell._contexto(request, activo="consumo", datos=datos)
        )

    @router.get("/api/consumo")
    def api_consumo():
        """Resumen de consumo de API y cuotas en JSON."""
        from core import consumo as consumo_srv

        with shell.conexion() as conn:
            return consumo_srv.datos_consumo(conn)

    @router.get("/api/consumo/cuotas")
    def api_consumo_cuotas():
        """Estado de cuotas restantes y alertas (Gemini de Pago + Antigravity)."""
        from core import consumo as consumo_srv

        with shell.conexion() as conn:
            return consumo_srv.datos_cuotas(conn, data_dir=shell.RUTA_DB.parent)

    @router.post("/api/consumo/antigravity")
    async def api_consumo_antigravity(request: Request):
        """Recibe un snapshot JSON de cuotas de Antigravity."""
        from core import consumo as consumo_srv

        try:
            payload = await request.json()
        except Exception:
            return JSONResponse({"ok": False, "error": "JSON inválido"}, status_code=400)
        try:
            ruta = consumo_srv.guardar_antigravity_snapshot(payload, data_dir=shell.RUTA_DB.parent)
        except ValueError as err:
            return JSONResponse({"ok": False, "error": str(err)}, status_code=400)
        with shell.conexion() as conn:
            cuotas = consumo_srv.datos_cuotas(conn, data_dir=shell.RUTA_DB.parent)
        return {
            "ok": True,
            "ruta": str(ruta),
            "antigravity": cuotas["antigravity"],
            "alertas": cuotas["alertas"],
        }

    @router.post("/consumo/config")
    async def guardar_consumo_config(request: Request):
        """Guarda crédito mensual gratis, calibración y umbrales de aviso sin JS."""
        from core import consumo as consumo_srv

        form = await request.form()
        accion = str(form.get("accion") or "").strip().lower()
        with shell.conexion() as conn:
            consumo_srv.guardar_config_cuotas(
                conn,
                presupuesto_usd=form.get("presupuesto_usd"),
                saldo_actual_usd=form.get("saldo_actual_usd"),
                gemini_aviso_media_pct=form.get("gemini_aviso_media_pct"),
                gemini_aviso_alta_pct=form.get("gemini_aviso_alta_pct"),
                ag_aviso_media_pct=form.get("ag_aviso_media_pct"),
                ag_aviso_alta_pct=form.get("ag_aviso_alta_pct"),
                limpiar_calibracion=(accion == "limpiar_calibracion"),
            )
        return RedirectResponse("/consumo", status_code=303)

    @router.post("/api/musica/sync")
    def api_musica_sync():
        """Sincroniza el historial reciente de YouTube Music en SQLite."""
        from core import musica

        with shell.conexion() as conn:
            return musica.sincronizar_ytmusic(conn, data_dir=shell.RUTA_DB.parent)

    @router.get("/api/musica/wrapped")
    def api_musica_wrapped(periodo: str = "semanal"):
        """Devuelve el Wrapped semanal o mensual de YouTube Music en JSON."""
        from core import musica

        with shell.conexion() as conn:
            return musica.generar_wrapped(conn, periodo=periodo, data_dir=shell.RUTA_DB.parent)

    @router.get("/api/musica/wrapped/card")
    def api_musica_wrapped_card(periodo: str = "semanal"):
        """Genera y devuelve la tarjeta PNG del Wrapped de YouTube Music."""
        from fastapi.responses import Response

        from core import musica

        with shell.conexion() as conn:
            datos = musica.generar_wrapped(conn, periodo=periodo, data_dir=shell.RUTA_DB.parent)
        salida = shell.RUTA_DB.parent / "musica_cards" / f"wrapped-{datos['periodo']}.png"
        musica.generar_tarjeta_wrapped_musica(datos, salida)
        return Response(content=salida.read_bytes(), media_type="image/png")

    @router.post("/api/cerebro/indexar")
    async def api_cerebro_indexar():
        """Indexa incrementalmente los vaults disponibles en SQLite FTS5."""
        from core import cerebro

        vaults = shell._vaults_para_cerebro()

        def _run():
            with shell.conexion() as conn:
                return cerebro.indexar_vaults(conn, vaults)

        return await run_in_threadpool(_run)

    @router.get("/api/cerebro/buscar")
    def api_cerebro_buscar(
        q: str = "",
        limite: int = 8,
        vault: str = "",
        carpeta: str = "",
        modo: str = "hibrido",
    ):
        """Búsqueda híbrida (FTS5 + embeddings) o FTS5 puro con citas `[vault:ruta#encabezado]`."""
        from core import cerebro

        lim = max(1, min(int(limite), 30))
        v = vault.strip() or None
        c = carpeta.strip() or None
        modo_limpio = (modo or "hibrido").strip().lower()
        with shell.conexion() as conn:
            if modo_limpio == "fts":
                resultados = cerebro.buscar(conn, q, limite=lim, vault=v, carpeta=c)
            else:
                resultados = cerebro.buscar_hibrido(conn, q, limite=lim, vault=v, carpeta=c)
        return {
            "ok": True,
            "consulta": q,
            "modo": "fts" if modo_limpio == "fts" else "hibrido",
            "total": len(resultados),
            "resultados": resultados,
        }

    @router.post("/api/cerebro/preguntar")
    async def api_cerebro_preguntar(cuerpo: dict = Body(...)):
        """Responde una pregunta sobre el Segundo Cerebro con citas verificables."""
        from core import cerebro

        pregunta = str(cuerpo.get("pregunta") or "").strip()
        if not pregunta:
            return {"ok": False, "error": "falta la pregunta"}
        limite = max(1, min(int(cuerpo.get("limite") or 5), 15))
        vault = str(cuerpo.get("vault") or "").strip() or None
        carpeta = str(cuerpo.get("carpeta") or "").strip() or None
        usar_llm = bool(cuerpo.get("usar_llm"))
        escalar = bool(cuerpo.get("escalar"))

        def _run():
            with shell.conexion() as conn:
                router_ia = rt.Router.desde_config(shell.config, conn=conn) if usar_llm else None
                return cerebro.preguntar_cerebro(
                    conn,
                    pregunta,
                    limite=limite,
                    vault=vault,
                    carpeta=carpeta,
                    router=router_ia,
                    escalar=escalar,
                )

        return await run_in_threadpool(_run)

    @router.get("/api/cerebro/conexiones-ocultas")
    def api_cerebro_conexiones_ocultas(limite: int = 10, umbral: float = 0.30):
        """Detecta parejas de notas afines sin enlace explícito entre sí."""
        from core import cerebro

        lim = max(1, min(int(limite), 30))
        with shell.conexion() as conn:
            conexiones = cerebro.descubrir_conexiones_ocultas(
                conn, limite=lim, umbral=float(umbral)
            )
        return {"ok": True, "total": len(conexiones), "conexiones": conexiones}

    @router.get("/api/cerebro/grafo")
    def api_cerebro_grafo(nota: str = "", vault: str = ""):
        """Salientes, entrantes (backlinks) y notas relacionadas de una nota."""
        from core import cerebro

        with shell.conexion() as conn:
            return cerebro.grafo_nota(conn, nota, vault=vault.strip() or None)

    def _vault_dirs():
        salida: dict[str, Path] = {}
        for v in shell._vaults_para_cerebro():
            ruta = Path(v["ruta"])
            if _es_directorio(ruta):
                salida[v["nombre"]] = ruta
        return salida

    @router.get("/api/cerebro/lint")
    def api_cerebro_lint(vault: str = ""):
        """Diagnóstico de higiene: enlaces, anclas, adjuntos, conflictos sync, esquema y TODO."""
        from core import cerebro

        with shell.conexion() as conn:
            return cerebro.lint_vault(
                conn,
                vault=vault.strip() or None,
                vault_dirs=_vault_dirs(),
            )

    @router.get("/api/cerebro/cuarentena")
    def api_cerebro_cuarentena(estado: str = "pendiente", limite: int = 30):
        """Lista la cola de cuarentena semanal / bajo demanda."""
        from core import cerebro

        with shell.conexion() as conn:
            items = cerebro.listar_cuarentena(
                conn, estado=estado.strip() or "pendiente", limite=max(1, min(int(limite), 100))
            )
        return {"ok": True, "estado": estado, "total": len(items), "items": items}

    @router.post("/api/cerebro/encolar")
    def api_cerebro_encolar(cuerpo: dict = Body(...)):
        """Encola manualmente una consulta o nota en la cuarentena semanal."""
        from core import cerebro

        peticion = str(cuerpo.get("peticion") or "").strip()
        if not peticion:
            return {"ok": False, "error": "falta el texto de la petición"}
        tipo = str(cuerpo.get("tipo") or "consulta_compleja").strip()
        motivo = str(cuerpo.get("motivo") or "encolado manualmente").strip()
        vault = str(cuerpo.get("vault") or "general").strip() or "general"
        ruta = str(cuerpo.get("ruta") or "").strip()

        with shell.conexion() as conn:
            citas = cerebro.buscar(conn, peticion[:200], limite=6, vault=vault)
            citas_ctx = [{"cita": c["cita"], "ruta": c["ruta"], "titulo": c["titulo"]} for c in citas]
            qid, nuevo = cerebro.encolar_cuarentena(
                conn,
                tipo=tipo,
                peticion=peticion,
                motivo=motivo,
                vault=vault,
                ruta=ruta,
                contexto_citas=citas_ctx,
            )
        return {"ok": True, "id": qid, "nuevo": nuevo, "motivo": motivo}

    @router.post("/api/cerebro/triage")
    async def api_cerebro_triage(cuerpo: dict = Body(...)):
        """Clasifica con modelo chico local o envía a cuarentena si requiere modelo grande."""
        from core import cerebro

        texto = str(cuerpo.get("texto") or "").strip()
        if not texto:
            return {"ok": False, "error": "falta el texto a clasificar"}
        titulo = str(cuerpo.get("titulo") or "").strip()
        ruta = str(cuerpo.get("ruta") or "").strip()
        vault = str(cuerpo.get("vault") or "general").strip() or "general"
        tipo = str(cuerpo.get("tipo") or "destilar_nota").strip()
        forzar = bool(cuerpo.get("forzar_cuarentena"))

        def _run():
            with shell.conexion() as conn:
                return cerebro.clasificar_o_encolar(
                    conn,
                    texto,
                    titulo=titulo,
                    ruta=ruta,
                    vault=vault,
                    tipo=tipo,
                    forzar_cuarentena=forzar,
                )

        return await run_in_threadpool(_run)

    @router.post("/api/cerebro/cuarentena/procesar")
    async def api_cerebro_procesar_cuarentena(cuerpo: dict = Body(default={})):
        """Procesa elementos pendientes en cuarentena con el modelo grande vía Router."""
        from core import cerebro

        limite = max(1, min(int(cuerpo.get("limite") or 5), 20))
        vault_dirs = {v["nombre"]: Path(v["ruta"]) for v in shell._vaults_para_cerebro()}

        def _run():
            with shell.conexion() as conn:
                router_ia = rt.Router.desde_config(shell.config, conn=conn)

                def _llamar_grande(prompt_sistema: str, prompt_usuario: str) -> tuple[str, str]:
                    res = router_ia.enviar(
                        rt.Peticion(
                            pregunta=prompt_usuario,
                            contexto=prompt_sistema,
                            clasificacion="internal",
                            modelo="grande",
                            max_tokens=2500,
                        )
                    )
                    if not res.ok:
                        raise RuntimeError(res.error or "router rechazó la llamada")
                    return res.respuesta, f"{res.proveedor}/{res.modelo}"

                return cerebro.procesar_cuarentena(
                    conn, _llamar_grande, limite=limite, vault_dirs=vault_dirs
                )

        return await run_in_threadpool(_run)

    @router.post("/api/cerebro/cuarentena/{item_id}/resolver")
    def api_cerebro_resolver_cuarentena(item_id: int, cuerpo: dict = Body(...)):
        """Marca una propuesta de cuarentena como `aprobada` o `descartada`."""
        from core import cerebro

        decision = str(cuerpo.get("decision") or "").strip()
        with shell.conexion() as conn:
            return cerebro.resolver_cuarentena(conn, item_id, decision)

    @router.get("/api/proactivo/alertas")
    def api_proactivo_alertas(
        umbral_presupuesto: int = 80,
        umbral_caida: float = 5.0,
        umbral_concentracion: float = 30.0,
        umbral_cuarentena: int = 5,
        umbral_deuda_dias: int = 30,
    ):
        """Evalúa reglas deterministas entre módulos y devuelve alertas activas."""
        with shell.conexion() as conn:
            alertas = proactivo.evaluar_alertas(
                conn,
                umbral_presupuesto_pct=max(1, min(int(umbral_presupuesto), 500)),
                umbral_caida_pct=max(0.1, float(umbral_caida)),
                umbral_concentracion_pct=max(1.0, min(float(umbral_concentracion), 100.0)),
                umbral_cuarentena=max(1, int(umbral_cuarentena)),
                umbral_deuda_dias=max(1, int(umbral_deuda_dias)),
                vault_dirs=_vault_dirs(),
            )
        return {
            "ok": True,
            "fecha": date.today().isoformat(),
            "conteo": {
                "alta": sum(1 for a in alertas if a["severidad"] == "alta"),
                "media": sum(1 for a in alertas if a["severidad"] == "media"),
                "info": sum(1 for a in alertas if a["severidad"] == "info"),
                "total": len(alertas),
            },
            "alertas": alertas,
        }

    @router.get("/api/proactivo/briefing")
    def api_proactivo_briefing():
        """Devuelve el briefing semanal cruzado (0 tokens LLM)."""
        with shell.conexion() as conn:
            briefing = proactivo.generar_briefing_semanal(conn, vault_dirs=_vault_dirs())
        return {"ok": True, "briefing": briefing}

    return router
