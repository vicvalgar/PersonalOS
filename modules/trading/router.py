"""Rutas web y API del módulo de análisis y consejo financiero."""

from __future__ import annotations

import re
from datetime import date, datetime

from fastapi import APIRouter, Body, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from core import logos
from modules.reader import service as lectura

SECCIONES_ANALISTAS = (
    ("tecnico", "Análisis técnico"),
    ("fundamentales", "Fundamentales"),
    ("noticias", "Noticias"),
    ("sentimiento", "Sentimiento"),
)
SECCIONES_DEBATE = (
    ("toro", "El toro"),
    ("oso", "El oso"),
    ("riesgo", "El riesgo"),
    ("decision", "La decisión"),
)
SECCIONES_AUDITORIA = (
    ("auditoria_cifras", "Auditoría de cifras"),
    ("auditoria_citas", "Auditoría de citas"),
)
SECCION_CONSEJO = ("consejo", "El consejo sobre tu cartera")

_SIN_RESPALDO = re.compile(r"\b[1-9]\d* sin respaldo\b")

ORDEN_VEREDICTOS = ("vender", "comprar", "mantener")

ESTADOS_MAPA = (
    ("vender", "Vender", "vender", "el debate pidió salir"),
    ("comprar", "Comprar", "comprar", "el debate pidió entrar"),
    ("mantener", "Mantener", "mantener", "el debate pidió no tocar nada"),
    ("sin_veredicto", "Sin veredicto", "sin veredicto", "el debate no lo devolvió"),
    ("sin_analizar", "Sin analizar", "sin analizar", "sin serie ni motivo adicional"),
    ("serie_insuficiente", "Serie insuficiente", "serie insuficiente",
     "la serie no tiene ventana todavía"),
    ("declarada", "Posición declarada", "declaradas", "efectivo: no cotiza"),
)

VEREDICTOS_MAPA = ("vender", "comprar", "mantener")


def _modulo_trading(shell):
    """El módulo Análisis, o None: el shell no lo conoce de antemano."""
    return shell._modulo("trading")


def _fallos(error: str) -> set[str]:
    """Las etapas que fallaron, leídas del error del informe."""
    conocidas = {
        clave
        for clave, _ in SECCIONES_ANALISTAS + SECCIONES_DEBATE + (SECCION_CONSEJO,)
    }
    fallos: set[str] = set()
    for trozo in (error or "").split("; "):
        nombre = trozo.split(":", 1)[0].strip()
        if nombre in conocidas:
            fallos.add(nombre)
    return fallos


def _seccion(clave: str, titulo: str, secciones: dict, fallos: set[str]) -> dict:
    """Una sección lista para pintar: su título, sus líneas y si falló."""
    texto = str(secciones.get(clave) or "")
    return {
        "clave": clave,
        "titulo": titulo,
        "lineas": [linea for linea in texto.splitlines() if linea.strip()],
        "fallo": clave in fallos,
    }


def _lineas_auditoria(texto: str) -> tuple[str, list[dict]]:
    """La cabecera de una auditoría y una línea por texto auditado."""
    cabecera = ""
    lineas: list[dict] = []
    for linea in (texto or "").splitlines():
        limpia = linea.strip()
        if not limpia:
            continue
        if limpia.startswith("- "):
            cuerpo = limpia[2:]
            clave, _, resto = cuerpo.partition(":")
            lineas.append({
                "clave": clave.strip(),
                "texto": resto.strip(),
                "sin_respaldo": bool(_SIN_RESPALDO.search(cuerpo)),
            })
            continue
        if not cabecera:
            cabecera = limpia
            continue
        lineas.append({
            "clave": "",
            "texto": limpia,
            "sin_respaldo": bool(_SIN_RESPALDO.search(limpia)),
        })
    return cabecera, lineas


def _datos_trading(shell, informe_id: int | None = None) -> dict:
    """Lo que pinta la pantalla: el informe en curso y la lista de los guardados."""
    datos = {
        "modo": "informe",
        "informe": None,
        "informes": [],
        "error": "",
        "ticker": "",
        "analistas": [],
        "debate": [],
        "consejo": None,
        "auditorias": [],
        "corrida": None,
        "redes": {},
        "tesis": [],
        "eventos": [],
    }
    modulo = _modulo_trading(shell)
    if modulo is None:
        return datos

    try:
        from modules.trading import service as trading_service

        with shell.conexion() as conn:
            datos["tesis"] = trading_service.listar_tesis(conn)
            datos["eventos"] = trading_service.detectar_eventos_criticos(conn)
    except Exception:
        pass

    consultas = modulo.queries()
    datos["informes"] = [
        {**informe, "tokens": informe["tokens_entrada"] + informe["tokens_salida"]}
        for informe in consultas["informes"]()
    ]
    if informe_id is None:
        return datos

    informe = consultas["informe"](informe_id)
    secciones = informe.get("secciones") or {}
    if not secciones:
        datos["error"] = (
            informe.get("error") or f"No hay ningún informe con id {informe_id}"
        )
        return datos

    fallos = _fallos(informe.get("error") or "")
    datos["informe"] = informe
    datos["analistas"] = [
        _seccion(clave, titulo, secciones, fallos)
        for clave, titulo in SECCIONES_ANALISTAS
    ]
    datos["debate"] = [
        _seccion(clave, titulo, secciones, fallos)
        for clave, titulo in SECCIONES_DEBATE
    ]
    if informe.get("cartera_incluida"):
        consejo = _seccion(*SECCION_CONSEJO, secciones, fallos)
        consejo["escalado"] = bool(informe.get("escalado"))
        datos["consejo"] = consejo
    datos["auditorias"] = []
    for clave, titulo in SECCIONES_AUDITORIA:
        cabecera, lineas = _lineas_auditoria(str(secciones.get(clave) or ""))
        datos["auditorias"].append(
            {"clave": clave, "titulo": titulo, "cabecera": cabecera, "lineas": lineas}
        )
    return datos


def _pantalla_trading(shell, request: Request, datos: dict):
    """La pantalla del Análisis, con el estado que se haya podido derivar."""
    return shell.plantillas.TemplateResponse(
        request, "trading.html", shell._contexto(request, activo="trading", datos=datos)
    )


def _posiciones_en_cartera(posiciones: list, en_cartera: object) -> list:
    """Las posiciones de la corrida que el usuario todavía tiene (S2)."""
    if en_cartera is None:
        return list(posiciones)
    vivas = {str(nombre) for nombre in en_cartera}
    return [
        p for p in posiciones if str(p.get("instrumento") or "") in vivas
    ]


def _corrida_de_hoy(creado: object) -> dict:
    """Si la última corrida es de hoy, y a qué hora, en hora del equipo (S4)."""
    try:
        instante = datetime.fromisoformat(str(creado or "").replace("Z", "+00:00"))
    except ValueError:
        return {"es_de_hoy": False, "hora": ""}
    if instante.tzinfo is not None:
        instante = instante.astimezone()
    return {
        "es_de_hoy": instante.date() == date.today(),
        "hora": instante.strftime("%H:%M"),
    }


def _agrupar_consejo(posiciones: list) -> tuple[list, list]:
    """Los veredictos en sus tres bloques, y lo no analizado agrupado por motivo."""
    bloques = []
    for palabra in ORDEN_VEREDICTOS:
        filas = [
            p for p in posiciones
            if str(p.get("veredicto") or "").strip().lower() == palabra
        ]
        if filas:
            bloques.append({"palabra": palabra, "cuantas": len(filas), "filas": filas})

    por_motivo: dict[str, dict] = {}
    for p in posiciones:
        if p.get("veredicto"):
            continue
        motivo = str(p.get("motivo") or "sin motivo escrito").strip()
        frase, _, resto = motivo.partition(". ")
        corto = frase.rstrip(".")
        grupo = por_motivo.setdefault(
            corto,
            {"motivo": corto, "explicacion": resto.strip(), "cuantas": 0, "cuales": []},
        )
        grupo["cuantas"] += 1
        grupo["cuales"].append(str(p.get("ticker") or p.get("instrumento") or ""))

    sin_analizar = sorted(por_motivo.values(), key=lambda g: (-g["cuantas"], g["motivo"]))
    return bloques, sin_analizar


def _estado_de_posicion(posicion: dict) -> str:
    """En qué estado cae una posición del mapa, en el orden de las reglas."""
    veredicto = str(posicion.get("veredicto") or "").strip().lower()
    if veredicto in VEREDICTOS_MAPA:
        return veredicto
    motivo = str(posicion.get("motivo") or "").strip().lower()
    if motivo.startswith("sin analizar"):
        return "sin_analizar"
    if motivo.startswith("serie insuficiente"):
        return "serie_insuficiente"
    if str(posicion.get("clase") or "").strip().lower() == "efectivo":
        return "declarada"
    return "sin_veredicto"


def _mapa_consejo(posiciones: list, referencias: list | None = None) -> dict:
    """El mapa de la pantalla: un cuadro por posición y la cuenta de cada estado."""
    posiciones = [
        p for p in posiciones
        if str(p.get("clase") or "").strip().lower() in ("accion", "materia")
    ]
    universo = [*posiciones]
    for referencia in referencias or []:
        universo.append({**referencia, "referencia": True})

    nombres = {clave: nombre for clave, nombre, _, _ in ESTADOS_MAPA}
    cuenta = {clave: 0 for clave in nombres}
    cuadros = []
    for posicion in universo:
        estado = _estado_de_posicion(posicion)
        cuenta[estado] += 1
        instrumento = str(
            posicion.get("ticker") or posicion.get("instrumento") or ""
        )
        cuadros.append({
            "estado": estado,
            "referencia": bool(posicion.get("referencia")),
            "ticker": instrumento,
            "titulo": f"{nombres[estado]} · {instrumento}"
                     + (" · referencia de mercado" if posicion.get("referencia") else ""),
        })

    con_veredicto = sum(cuenta[clave] for clave in VEREDICTOS_MAPA)
    estados = [
        {"clave": clave, "nombre": nombre, "cuantas": cuenta[clave],
         "motivo": motivo, "aria": aria}
        for clave, nombre, aria, motivo in ESTADOS_MAPA
        if cuenta[clave]
    ]
    cuantas = "1 activo" if len(universo) == 1 else f"{len(universo)} activos"
    partes = [cuantas, f"{con_veredicto} con veredicto"]
    partes += [
        f"{estado['cuantas']} {estado['aria']}"
        for estado in estados if estado["clave"] not in VEREDICTOS_MAPA
    ]
    return {
        "total": len(universo),
        "con_veredicto": con_veredicto,
        "cuadros": cuadros,
        "estados": estados,
        "aria": ": ".join([partes[0], ", ".join(partes[1:])]),
    }


def _datos_consejo(shell) -> dict:
    """Lo que pinta la pantalla del consejo por posición."""
    datos = {
        "modo": "consejo", "corrida": None, "redes": {}, "error": "",
        "composicion": [], "bloques": [], "sin_analizar": [],
        "referencias": [],
        "posiciones": [], "hoy": {"es_de_hoy": False, "hora": ""},
        "mapa": _mapa_consejo([]),
        "scorecard": None,
    }
    modulo = _modulo_trading(shell)
    if modulo is None:
        return datos
    try:
        from modules.trading import service as trading_service

        with shell.conexion() as conn:
            datos["scorecard"] = trading_service.scorecard_consejo(conn)
    except Exception:  # noqa: BLE001
        datos["scorecard"] = None
    leido = modulo.queries()["consejo"]() or {}
    corrida = leido.get("consejo") or {}
    datos["redes"] = leido.get("redes") or {}
    datos["composicion"] = leido.get("composicion") or []
    datos["error"] = str(corrida.get("error") or "")
    if corrida.get("id") is not None:
        datos["corrida"] = corrida
        datos["bloques"], datos["sin_analizar"] = _agrupar_consejo(
            (corrida.get("posiciones") or []) + (corrida.get("referencias") or [])
        )
        datos["posiciones"] = _posiciones_en_cartera(
            corrida.get("posiciones") or [], leido.get("en_cartera")
        )
        datos["hoy"] = _corrida_de_hoy(corrida.get("creado"))
        datos["mapa"] = _mapa_consejo(
            corrida.get("posiciones") or [], corrida.get("referencias") or []
        )
    return datos


def _datos_analisis(shell) -> dict:
    """La pantalla principal del módulo: el consejo primero y el instrumento debajo."""
    datos = _datos_trading(shell)
    consejo = _datos_consejo(shell)
    datos.update({
        clave: consejo[clave]
        for clave in ("corrida", "redes", "composicion", "bloques",
                      "sin_analizar", "posiciones", "hoy", "mapa")
    })
    datos["modo"] = "analisis"
    if not datos["error"]:
        datos["error"] = consejo["error"]
    return datos


def _pantalla_consejo(shell, request: Request, datos: dict):
    """La pantalla del consejo por posición, con lo que se haya podido leer."""
    return shell.plantillas.TemplateResponse(
        request, "trading.html", shell._contexto(request, activo="trading", datos=datos)
    )


def crear_router(shell) -> APIRouter:
    """Construye el router de trading y consejo leyendo estado dinámico desde `shell`."""
    router = APIRouter()

    @router.get("/logo/{ticker}")
    def logo_de_empresa(ticker: str):
        """El logo de una empresa, del disco o bajado una vez (`core/logos.py`)."""
        ruta_logo = logos.archivo(ticker, shell.config.datos)
        if ruta_logo is not None:
            return Response(
                ruta_logo.read_bytes(),
                media_type=logos.tipo(ruta_logo),
                headers={"Cache-Control": "public, max-age=2592000"},
            )
        return Response(
            logos.monograma(ticker),
            media_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @router.get("/modulo/trading/consejo")
    def vista_consejo():
        """La URL vieja del consejo, que ahora vive en la pantalla principal (A13)."""
        return RedirectResponse("/modulo/trading", status_code=302)

    @router.post("/modulo/trading/consejo")
    async def correr_consejo(request: Request):
        """Corre el consejo de la cartera y redirige con 303 a la corrida guardada."""
        if _modulo_trading(shell) is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )
        campos = shell._formulario(await request.body())
        incluir_cartera = shell._marcado(campos, "incluir_cartera")
        resultado = await run_in_threadpool(
            _modulo_trading(shell).commands()["consejo"],
            incluir_cartera=incluir_cartera,
        )
        if not resultado.get("ok"):
            datos = _datos_consejo(shell)
            datos["error"] = resultado.get("error") or "No se pudo correr el consejo"
            return _pantalla_consejo(shell, request, datos)
        return RedirectResponse("/modulo/trading/consejo", status_code=303)

    @router.get("/modulo/trading", response_class=HTMLResponse)
    def vista_trading(request: Request, informe: str = ""):
        """El consejo de la cartera y, debajo, el formulario; el informe si lo hay."""
        if _modulo_trading(shell) is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )
        if not informe.strip():
            return _pantalla_trading(shell, request, _datos_analisis(shell))
        try:
            datos = _datos_trading(shell, shell._entero(informe, "informe"))
        except lectura.ErrorLector as error:
            datos = _datos_trading(shell)
            datos["error"] = str(error)
        return _pantalla_trading(shell, request, datos)

    @router.post("/modulo/trading/analizar")
    async def analizar_trading(request: Request):
        """Corre el análisis y redirige al informe nuevo con 303."""
        if _modulo_trading(shell) is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )

        campos = shell._formulario(await request.body())
        ticker = campos.get("ticker", "").strip()
        incluir_cartera = shell._marcado(campos, "incluir_cartera")
        escalar = incluir_cartera and shell._marcado(campos, "escalar")
        resultado = await run_in_threadpool(
            _modulo_trading(shell).commands()["analizar"],
            ticker,
            incluir_cartera=incluir_cartera,
            escalar=escalar,
        )
        if not resultado.get("ok"):
            datos = _datos_trading(shell)
            datos["error"] = resultado.get("error") or "No se pudo completar el análisis"
            datos["ticker"] = ticker
            return _pantalla_trading(shell, request, datos)
        return RedirectResponse(
            f"/modulo/trading?informe={resultado['id']}", status_code=303
        )

    @router.post("/modulo/trading/tesis")
    async def guardar_tesis_trading(request: Request):
        """Guarda o actualiza la tesis de un ticker desde HTML (sin JS) y redirige con 303."""
        if _modulo_trading(shell) is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )
        from modules.trading import service as trading_service

        campos = shell._formulario(await request.body())
        ticker = campos.get("ticker", "").strip()
        tesis_txt = campos.get("tesis", "").strip()
        catalizadores = campos.get("catalizadores", "").strip()
        invalidacion = campos.get("invalidacion", "").strip()
        precio_objetivo = campos.get("precio_objetivo", "").strip()
        try:
            with shell.conexion() as conn:
                trading_service.guardar_tesis(
                    conn,
                    ticker,
                    tesis_txt,
                    catalizadores=catalizadores,
                    invalidacion=invalidacion,
                    precio_objetivo=precio_objetivo,
                )
        except trading_service.ErrorTrading as exc:
            datos = _datos_analisis(shell)
            datos["error"] = str(exc)
            return _pantalla_trading(shell, request, datos)
        return RedirectResponse("/modulo/trading#trading-tesis", status_code=303)

    @router.get("/api/trading/scorecard")
    def api_trading_scorecard():
        """Devuelve el scorecard determinista de aciertos del consejo."""
        from modules.trading import service as trading_service

        with shell.conexion() as conn:
            scorecard = trading_service.scorecard_consejo(conn)
        return {"ok": True, "scorecard": scorecard}

    @router.get("/api/trading/tesis")
    def api_trading_tesis():
        """Lista las tesis vivas guardadas para activos de cartera."""
        from modules.trading import service as trading_service

        with shell.conexion() as conn:
            tesis = trading_service.listar_tesis(conn)
        return {"ok": True, "tesis": tesis}

    @router.post("/api/trading/tesis")
    def api_trading_guardar_tesis(cuerpo: dict = Body(...)):
        """Crea o actualiza la tesis viva de un ticker."""
        from modules.trading import service as trading_service

        try:
            with shell.conexion() as conn:
                t = trading_service.guardar_tesis(
                    conn,
                    str(cuerpo.get("ticker") or ""),
                    str(cuerpo.get("tesis") or ""),
                    catalizadores=str(cuerpo.get("catalizadores") or ""),
                    invalidacion=str(cuerpo.get("invalidacion") or ""),
                    precio_objetivo=str(cuerpo.get("precio_objetivo") or ""),
                )
        except trading_service.ErrorTrading as exc:
            return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})
        return {"ok": True, "tesis": t}

    @router.delete("/api/trading/tesis/{ticker}")
    def api_trading_borrar_tesis(ticker: str):
        """Elimina la tesis de un ticker."""
        from modules.trading import service as trading_service

        with shell.conexion() as conn:
            borrada = trading_service.borrar_tesis(conn, ticker)
        return {"ok": True, "borrada": borrada}

    @router.get("/api/trading/eventos")
    def api_trading_eventos():
        """Detecta eventos técnicos o de tesis sin LLM (100% Decimal)."""
        from modules.trading import service as trading_service

        with shell.conexion() as conn:
            eventos = trading_service.detectar_eventos_criticos(conn)
        return {"ok": True, "eventos": eventos}

    return router
