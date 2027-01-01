"""VictorIA · shell del dashboard.

Arranque:
    uvicorn app:app --reload --port 8000

El shell no conoce ningún módulo por su nombre: los recorre desde el registro.
Si un módulo falta, el dashboard sigue funcionando (ADR 003, regla 1).
"""

from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import hmac as hmac_mod
import os
import sys
import time
import urllib.parse

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from core import acceso
from core import cerebro_router
from core import cli_api
from core import config as cfg
from core import db
from core import guardia
from core import musica
from core import patrimonio
from core import preferencias as pref
from core import proactivo
from core import router as rt
from core import telegram as tg
from core.money import formatear
from modules.agenda import diaria as agenda_diaria
from modules.agenda import router as agenda_router
from modules.capture import router as capture_router
from modules.finance import router as finance_router
from modules.markets import router as markets_router
from modules.reader import router as reader_router
from modules.reader import service as lectura
from modules.trading import router as trading_router
from modules.weather import router as weather_router
from modules.weather import service as tiempo
from modules import registry

RAIZ = Path(__file__).resolve().parent
UI = RAIZ / "ui"

config = cfg.cargar()
RUTA_DB = config.datos / "victoria.db"


_CONN_PETICION: ContextVar[list | None] = ContextVar("victoria_conn_peticion", default=None)


def abrir_conexion():
    """Una conexión directa a la base actual."""
    return db.conectar(RUTA_DB)


@contextmanager
def conexion():
    """Gestor de contexto: reutiliza la conexión activa de la petición si existe.

    Dentro de una petición HTTP (o llamadas anidadas), abre una única conexión
    SQLite para `RUTA_DB` y la cierra al finalizar la petición, evitando abrir
    y cerrar 5–7 conexiones por render.
    """
    caja = _CONN_PETICION.get()
    if caja is not None:
        par = caja[0]
        if par is not None and par[0] == RUTA_DB:
            yield par[1]
            return
        if par is not None:
            try:
                par[1].close()
            except Exception:
                pass
            caja[0] = None
        conn = db.conectar(RUTA_DB)
        caja[0] = (RUTA_DB, conn)
        yield conn
        return

    conn = db.conectar(RUTA_DB)
    token = _CONN_PETICION.set([(RUTA_DB, conn)])
    try:
        yield conn
    finally:
        _CONN_PETICION.reset(token)
        conn.close()


class _MiddlewareConexionPorPeticion:
    """Agrupa todas las lecturas SQLite de una petición HTTP en una sola conexión."""

    def __init__(self, app_asgi):
        self.app = app_asgi

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        caja: list = [None]
        token = _CONN_PETICION.set(caja)
        try:
            await self.app(scope, receive, send)
        finally:
            _CONN_PETICION.reset(token)
            if caja[0] is not None:
                try:
                    caja[0][1].close()
                except Exception:
                    pass
                caja[0] = None


modulos = registry.construir(conexion, config)

# Las tablas del router son de un servicio del core, no de un módulo: el log de
# llamadas externas tiene que existir aunque no haya ningún módulo que lo use.
with conexion() as _c:
    db.inicializar(_c, registry.tablas_de(modulos) + rt.TABLAS + musica.TABLAS)

# --- El bot de Telegram ------------------------------------------------------
#
# El bucle vive en `core/telegram.py` y los comandos los declara cada módulo: el
# shell sólo los junta, igual que junta la barra lateral. Arranca con la app y
# sólo si el usuario lo pidió (`VICTORIA_TELEGRAM_BOT=1`) y hay token: el
# dashboard se importa en los tests, y abrir un socket a Telegram al importarlo
# sería una prueba que sale a la red. Si el bot no arranca —sin token, con dos
# módulos reclamando el mismo comando— la web sigue: el dashboard no depende de
# ningún módulo (ADR 003, regla 1).


# El bot vivo, o None. La pantalla lo lee para saber si escucha de verdad y no
# sólo si la variable de entorno está puesta (S4): lo pidió el usuario, pero el
# hilo puede no haber llegado a arrancar.
_bot = None

# El hilo de la agenda del día (S7 de `buzon-nube.md`), o None.
_agenda = None

def _arrancar_bot():
    """Arranca el bot con los comandos de los módulos activos, o devuelve None."""
    if os.environ.get(tg.VARIABLE_BOT, "").strip().lower() in ("0", "false", "no", "off"):
        return None
    # Un token y una lista blanca ya son una configuración completa y explícita
    # del bot. Desde aquí se inicia con cada servidor para que la captura no
    # dependa de acordarse de una tercera variable de entorno.
    if not (tg.pedido() or tg.token()):
        return None
    problema = tg.problema_lista_blanca()
    if problema:
        # El bot escribe en la base y en el vault: sin lista blanca usable no
        # arranca. Es preferible un bot apagado con el motivo en la salida de
        # error a uno que contesta a cualquiera que encuentre su nombre.
        print(f"telegram: no arrancó ({problema})", file=sys.stderr)
        return None
    try:
        # La ruta y no la conexión: el bucle vive en su propio hilo y sqlite3 no
        # deja compartir una conexión entre hilos. El hilo abre la suya para
        # escribir la bandeja (A15).
        bot = tg.Bot(
            tg.token(),
            registry.comandos_telegram(modulos),
            tg.permitidos(),
            ruta_db=RUTA_DB,
        )
        bot.arrancar()
        return bot
    except Exception as error:  # noqa: BLE001 - la web no puede morir por el bot
        print(f"telegram: no arrancó ({type(error).__name__}: {error})", file=sys.stderr)
        return None


def _arrancar_agenda():
    """El hilo que manda la agenda del día a su hora, o None (S7).

    No depende del bot que escucha: con webhook el PC no hace `getUpdates` y la
    agenda tiene que salir igual. Sólo necesita token y destinatarios. Y no
    frena la app si Telegram no contesta: el hilo es `daemon` y cuenta sus
    errores en la salida de error (ADR 003, regla 1).
    """
    if os.environ.get(tg.VARIABLE_BOT, "").strip().lower() in ("0", "false", "no", "off"):
        return None
    token_ = tg.token()
    if not token_:
        return None
    try:
        bucle = agenda_diaria.BucleDiario(
            token_,
            tg.permitidos(),
            RUTA_DB,
            RUTA_DB.parent / "agenda",
        )
        bucle.arrancar()
        return bucle
    except Exception as error:  # noqa: BLE001 - la web no puede morir por la agenda
        print(
            f"agenda: no arrancó ({type(error).__name__}: {error})",
            file=sys.stderr,
        )
        return None


@asynccontextmanager
async def _vida(_app: FastAPI):
    """El bot arranca y se para con la app, y su fallo no se lleva la web."""
    global _bot, _agenda
    _bot = _arrancar_bot()
    _agenda = _arrancar_agenda()
    try:
        yield
    finally:
        if _agenda is not None:
            _agenda.parar()
        _agenda = None
        if _bot is not None:
            _bot.parar()
        _bot = None


app = FastAPI(title="PersonalOS", docs_url=None, redoc_url=None, lifespan=_vida)
# Una única conexión SQLite por petición HTTP (cierra al terminar).
app.add_middleware(_MiddlewareConexionPorPeticion)
# Optimización de carga web: compresión GZip transparente para respuestas > 1KB
# (el HTML de cada pantalla y las hojas de estilo).
app.add_middleware(GZipMiddleware, minimum_size=1000)
# Antes de montar nada: un POST desde otra pestaña del mismo navegador, o desde
# un dominio que resuelve a 127.0.0.1, escribe en el vault y en la base.
app.add_middleware(guardia.GuardiaDeOrigen)
# Y determinada la sesión: quien no viene de la propia máquina necesita la
# cookie que se gana entregando VICTORIA_TOKEN en /entrada (plan de acceso
# remoto). Sin token configurado, la red no entra: fail cerrado.
app.add_middleware(acceso.PuertaDeAcceso)


# Cuánto puede quedarse el navegador una hoja de estilo sin preguntar. Un día es
# margen de sobra para lo que cambia cuando se cambia el CSS, y ahorra la
# revalidación en cada visita, que es lo que de verdad pesa en un móvil.
CACHE_ESTATICOS = 86400


class EstaticosConCache(StaticFiles):
    """`/static` con `Cache-Control` explícito en vez de la heurística del navegador.

    `StaticFiles` no manda la cabecera, así que cada visita revalida por su
    cuenta y una copia vieja puede quedarse pegada (ver `_version_de_la_hoja`).
    Las dos hojas se piden con `?v=`, que sale de la fecha del fichero: cuando
    cambia el CSS cambia la URL, así que una copia guardada no puede mentir.
    """

    async def get_response(self, path: str, scope):
        respuesta = await super().get_response(path, scope)
        if respuesta.status_code == 200:
            respuesta.headers.setdefault(
                "Cache-Control", f"public, max-age={CACHE_ESTATICOS}"
            )
        return respuesta


app.mount("/static", EstaticosConCache(directory=UI / "static"), name="static")
app.include_router(
    cli_api.crear_router(
        conexion,
        obtener_vault_dirs=lambda: {
            v["nombre"]: Path(v["ruta"])
            for v in _vaults_para_cerebro()
            if cfg._es_directorio(Path(v["ruta"]))
        },
    )
)
plantillas = Jinja2Templates(directory=str(UI / "templates"))


def _dinero(centimos: int, moneda: str = "EUR") -> str:
    """Filtro de plantilla: unidades menores a texto, sin cuentas en el HTML.

    La aritmética de dinero vive en `core/money.py`, no en Jinja: la plantilla
    recibe el entero ya derivado y sólo lo muestra.
    """
    return formatear(centimos, moneda)


plantillas.env.filters["dinero"] = _dinero


def _contraste(valor: float) -> str:
    """Filtro de plantilla: un contraste medido, como lo lee un hispanohablante.

    «5,23:1» y no «5.23:1»: la pantalla de opciones imprime el número al lado de
    cada muestra de acento, y el número no se escribe en la plantilla.
    """
    return f"{valor:.2f}".replace(".", ",") + ":1"


plantillas.env.filters["contraste"] = _contraste


def _avisos() -> list[str]:
    """Lo que el usuario tiene que saber al abrir el dashboard."""
    if os.environ.get("VICTORIA_ENV", "").strip().lower() == "demo":
        return []
    avisos: list[str] = []
    for vault in config.vaults:
        if not vault.presente:
            avisos.append(f"El vault «{vault.nombre}» no está en este equipo.")
    if config.env_leido is None:
        avisos.append("No hay .env: las claves y las rutas usan valores por defecto.")
    return avisos


def _contexto(request: Request, activo: str, **extra) -> dict:
    """El contexto común de toda pantalla, con la apariencia ya resuelta.

    El `<html>` lleva el tema y el acento que el usuario eligió, y los lleva el
    servidor: sin JavaScript, la única forma de que la elección sobreviva a
    cambiar de pantalla es leerla en cada render. Una conexión por render es el
    patrón de la casa (SQLite no cruza hilos) y la lectura es una fila.

    La barra lateral sale del mismo sitio y por el mismo motivo (S6): el orden
    que el usuario guardó y sin los módulos que ocultó. Lo que se pinta es una
    preferencia, así que se lee en cada render; el registro no se toca, porque
    el orden del registro no es el de la pantalla.
    """
    nombres = [m.nombre for m in modulos]
    with conexion() as conn:
        apariencia, visibles = pref.contexto_shell(conn, nombres)
    por_nombre = {m.nombre: m for m in modulos}
    return {
        "request": request,
        "modulos": [por_nombre[nombre] for nombre in visibles],
        "activo": activo,
        "avisos": _avisos(),
        "apariencia": apariencia,
        "hoja_v": _version_de_la_hoja(),
        **extra,
    }


_HOJA_V_CACHE: tuple[float, int] = (0.0, 0)
_HOJAS_CSS = (
    RAIZ / "ui" / "static" / "tokens.css",
    RAIZ / "ui" / "static" / "app.css",
)


def _version_de_la_hoja() -> int:
    """El sello de las hojas visuales, cacheado brevemente para evitar stat por petición."""
    global _HOJA_V_CACHE
    ahora = time.monotonic()
    ts_cache, val_cache = _HOJA_V_CACHE
    if val_cache and (ahora - ts_cache) < 2.0:
        return val_cache
    try:
        valor = max(int(hoja.stat().st_mtime) for hoja in _HOJAS_CSS)
    except OSError:
        valor = 0
    _HOJA_V_CACHE = (ahora, valor)
    return valor


# --- Portada -----------------------------------------------------------------
#
# La raíz de la app es la portada (S4): el resumen que el usuario abre todos los
# días (S1). Cada bloque lee la query que su módulo ya expone y la recorta a lo
# que cabe en una tarjeta; no hay una segunda consulta ni una cifra derivada que
# el módulo no calcule, salvo la variación entre dos valoraciones guardadas, que
# es una resta entre dos datos que ya existen. Un dato ausente se omite: nunca
# se pinta un cero que afirmaría algo que no consta.

_DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado",
                "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
          "agosto", "septiembre", "octubre", "noviembre", "diciembre")


def _modulo(nombre: str):
    """El módulo por su nombre, o None: el shell no los conoce de antemano."""
    return next((m for m in modulos if m.nombre == nombre), None)


def _ahora() -> dict:
    """La fecha y la hora del equipo, ya en texto.

    El nombre del día y del mes van aquí y no en la plantilla porque Jinja no
    sabe sacarlos de un ISO sin una tabla de castellano, y esa tabla ya está en
    este archivo.
    """
    momento = datetime.now()
    return {
        "fecha": f"{_DIAS_SEMANA[momento.weekday()].capitalize()} "
                 f"{momento.day} de {_MESES[momento.month - 1]}",
        "hora": momento.strftime("%H:%M"),
    }


def _portada_clima() -> dict:
    """El tiempo de hoy y los cuatro días siguientes, si hay previsión.

    Es la misma query que sirve la pantalla del clima: la portada no pide una
    segunda previsión ni la pide a otro sitio. Sin caché y sin red, el módulo
    devuelve `dias` vacío y su motivo, y la portada enseña su estado vacío con
    ese motivo.

    Se pide con `refrescar=False`: la portada es la pantalla que se abre todos
    los días y no puede quedarse esperando a Open-Meteo. Sirve la caché aunque
    esté vieja, y `desactualizado` viaja para que la plantilla diga de cuándo es
    en vez de llamarla «hoy».
    """
    clima = _modulo("clima")
    if clima is None:
        return {"lugar": "", "hoy": None, "proximos": [], "error": "",
                "desactualizado": False, "obtenido_el": ""}
    datos = clima.queries()["prevision"](refrescar=False) or {}
    dias = datos.get("dias") or []
    return {
        "lugar": datos.get("lugar") or "",
        "hoy": dias[0] if dias else None,
        "proximos": dias[1:5],
        "error": datos.get("error") or "",
        "desactualizado": bool(datos.get("desactualizado")),
        "obtenido_el": (datos.get("obtenido_en") or "")[:10],
    }


def _cielo_portada(hoy, momento: datetime | None = None) -> dict:
    """El estado del cielo para pintar el fondo de la portada.

    Es decoración, no información: la descripción real, la probabilidad y las
    temperaturas las da el bloque del clima. Sin previsión devuelve un
    diccionario vacío y la portada se queda en su fondo normal, porque inventar
    un cielo despejado cuando no hay dato es afirmar algo que no se sabe.

    El resumen —cuatro cielos, la noche aparte y la condición de la hora actual
    con caída al día— lo decide el servicio del clima: es el mismo que pinta la
    pantalla del Clima, y con dos copias las dos pantallas podían discrepar.
    """
    if hoy is None:
        return {}
    return tiempo.cielo([hoy], momento)


def _cambio_del_dia(serie: list[dict]) -> dict | None:
    """La variación entre las dos últimas valoraciones guardadas.

    No hay un dato de «variación de hoy»: el módulo guarda una valoración por
    día cuando se actualizan los precios. Con dos valoraciones la variación es
    una resta honesta entre dos datos guardados; con una sola no hay variación
    y se omite, en vez de pintar un 0 % que afirmaría un día plano.

    La etiqueta viaja con la cifra porque la variación es siempre «desde la
    valoración anterior»: sólo se puede decir «hoy» cuando las dos valoraciones
    son de días consecutivos y la última es de hoy. Si entre las dos hay una
    semana, decir «hoy» sería atribuir a un día la subida de siete.
    """
    if len(serie) < 2:
        return None
    previo = Decimal(serie[-2]["valor"])
    ultimo = Decimal(serie[-1]["valor"])
    if previo == 0:
        return None
    porcentaje = (ultimo - previo) / previo * 100
    anterior = date.fromisoformat(serie[-2]["fecha"])
    ultima = date.fromisoformat(serie[-1]["fecha"])
    return {
        "texto": f"{porcentaje:+.1f} %".replace(".", ","),
        "sube": porcentaje >= 0,
        "desde": serie[-2]["fecha"],
        "hoy": ultima == date.today() and (ultima - anterior).days == 1,
    }


def _portada_cartera() -> dict:
    """El total, cuántas posiciones hay y las tres de más peso.

    El reparto por peso lo deriva el servicio en euros: acá sólo se recorta a
    las tres primeras filas y se cuenta lo que ya viene contado. El total es el
    texto ya redondeado del módulo; la plantilla no convierte a float.
    """
    cartera = _modulo("cartera")
    if cartera is None:
        return {"total": "", "valorado": "", "posiciones": 0, "con_ticker": 0,
                "filas": [], "cambio": None, "valorado_el": "", "tipos_el": ""}

    consultas = cartera.queries()
    # `refrescar=False`: la portada no sale a la red. Los tipos del BCE se leen
    # guardados, y `tipos_el` dice de cuándo son para no presentar una conversión
    # vieja como si fuera de hoy.
    # `solo_mercado=False`: la portada es el patrimonio, no la cartera del
    # mercado. La pantalla de Cartera filtra fondos, efectivo y gestionado
    # (`ajustes-20-11.md`, S4), pero si la portada leyera lo mismo, el 79 % del
    # patrimonio desaparecería de la app entera.
    datos = consultas["cartera"](refrescar=False, solo_mercado=False)
    tipos_el = datos.get("tipos_el") or ""
    mapeos = consultas["mapeos"]()
    serie = consultas["historial"]()
    posiciones = datos.get("posiciones") or []
    reparto = datos.get("composicion") or {}
    return {
        "total": datos.get("valor_total_texto") or "",
        # Lo que sí se pudo valorar: el total de arriba falta cuando alguna
        # posición no tiene precio, y entonces se dice en vez de caer a cero.
        "valorado": reparto.get("total_eur") or "",
        "posiciones": len(posiciones),
        "con_ticker": sum(1 for p in posiciones if p["instrumento"] in mapeos),
        "filas": (reparto.get("filas") or [])[:3],
        "cambio": _cambio_del_dia(serie),
        "valorado_el": serie[-1]["fecha"] if serie else "",
        # De cuándo son los tipos con los que se convirtió a euros. Si no son de
        # hoy, la plantilla lo dice: el total es real, pero con cambio de ayer.
        "tipos_el": tipos_el,
        "tipos_viejos": bool(datos.get("tipos_viejos")),
    }


def _portada_notas() -> dict:
    """Lo que sigue en la bandeja: cuánto hay y las dos últimas notas.

    La bandeja no guarda fechas —son archivos y líneas del vault—, así que no se
    inventa un «cuándo»: se enseña el título y el orden que da el módulo.
    """
    captura = _modulo("captura")
    if captura is None:
        return {"total": 0, "ultimas": []}
    bandeja = captura.queries()["bandeja"]() or {}
    return {
        "total": bandeja.get("total") or 0,
        "ultimas": (bandeja.get("notas") or [])[-2:],
    }


def _portada_pendientes() -> dict:
    """Lo que espera una decisión: deudas pendientes y gastos sin confirmar (O(1) SQL)."""
    if _modulo("finance") is None:
        return {"deudas": 0, "borradores": 0}
    with conexion() as conn:
        n_deudas = conn.execute(
            "SELECT COUNT(*) FROM finance_deuda WHERE saldada_at IS NULL AND deleted_at IS NULL"
        ).fetchone()[0]
        n_borradores = conn.execute(
            "SELECT COUNT(*) FROM finance_gasto_compartido WHERE estado = 'borrador' AND deleted_at IS NULL"
        ).fetchone()[0]
    return {"deudas": int(n_deudas), "borradores": int(n_borradores)}


# La columna de cada bloque de la portada. La decide el bloque y no el orden:
# el usuario elige en qué orden se leen, no dónde caen. Va aquí y no en la
# plantilla porque `columnas` —si queda una sola— se cuenta sobre este mapa.
_COLUMNA_BLOQUE = {
    "ahora": "estrecha",
    "clima": "estrecha",
    "dias": "estrecha",
    "cartera": "ancha",
    "notas": "ancha",
    "pendientes": "ancha",
}


def _datos_portada() -> dict:
    """Los bloques de la portada, ya recortados a lo que se pinta, y su orden.

    Todas las claves pueden venir vacías: la plantilla tiene un estado vacío por
    bloque y no pinta un `None` en ninguno.

    `bloques` es el orden guardado (S6) sin los ocultos, cada uno con la columna
    que le toca, y `columnas` dice si queda una sola: si el usuario oculta todos
    los de un lado, la otra ocupa el ancho entero en vez de quedarse en la pista
    de 300 px. Un bloque oculto no deja hueco porque no se pinta.
    """
    with conexion() as conn:
        visibles = pref.bloques_portada(conn)
        alertas = [
            a for a in proactivo.evaluar_alertas(conn)
            if a["severidad"] in ("alta", "media")
        ][:4]
    bloques = [
        {"clave": clave, "columna": _COLUMNA_BLOQUE[clave]} for clave in visibles
    ]
    return {
        "ahora": _ahora(),
        "clima": _portada_clima(),
        "cartera": _portada_cartera(),
        "notas": _portada_notas(),
        "pendientes": _portada_pendientes(),
        "alertas": alertas,
        "bloques": bloques,
        "columnas": "dos" if len({b["columna"] for b in bloques}) == 2 else "una",
    }


@app.get("/entrada", response_class=HTMLResponse)
def entrada_formulario():
    """El formulario que gana la cookie de sesión.

    Sólo lo alcanza quien llega por la red sin sesión: la puerta de acceso deja
    pasar esta ruta por encima de la propia, y desde loopback ni se la pide.
    """
    return HTMLResponse(acceso.pagina_entrada())


@app.post("/entrada")
async def entrada_entregar(request: Request):
    """Compara el token entregado con `VICTORIA_TOKEN` y deja la cookie.

    La comparación es en tiempo constante. Cookie `httponly` (el navegador no
    la lee con JS), `samesite=strict` (no acompaña a un POST de otro sitio, lo
    mismo que pide la guardia) y 30 días de vida. Token malo: 403 con el
    formulario otra vez, sin decir si falló por vacío o por falso.
    """
    campos = _formulario(await request.body())
    entregado = campos.get("token", "")
    recibido = acceso.token_de_acceso()

    if not recibido:
        return HTMLResponse(
            acceso.pagina_entrada("no hay VICTORIA_TOKEN en el .env del servidor"),
            status_code=403,
        )

    ok = bool(entregado) and hmac_mod.compare_digest(entregado, recibido)
    if not ok:
        return HTMLResponse(
            acceso.pagina_entrada("token de acceso"),
            status_code=403,
        )

    respuesta = RedirectResponse("/", status_code=303)
    respuesta.set_cookie(
        acceso.NOMBRE_COOKIE,
        acceso.valor_de_sesion(recibido),
        max_age=acceso.DIAS_COOKIE * 24 * 3600,
        httponly=True,
        samesite="strict",
        path="/",
    )
    return respuesta


@app.get("/", response_class=HTMLResponse)
def inicio(request: Request):
    """La portada: el resumen del día, no un módulo (S4).

    Es la raíz porque es lo que el usuario abre todos los días (S1). Si un
    módulo falta, su bloque queda en el estado vacío y el resto de la página
    sigue (ADR 003, regla 1).
    """
    if not modulos:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )
    datos = _datos_portada()
    return plantillas.TemplateResponse(
        request, "portada.html",
        _contexto(
            request, activo="portada", datos=datos,
            # El fondo de la portada sigue al cielo del día (decoración: el
            # dato está en el bloque del clima).
            cielo=_cielo_portada(datos["clima"]["hoy"]),
        ),
    )


# --- Opciones: apariencia y orden ---------------------------------------------
#
# S1, S2, S3, S4 y S6. La pantalla elige el tema, el acento y el orden de la
# portada y del menú; elegir es un `POST` que guarda y redirige, y el servidor
# pinta el resultado en el `<html>`. Sin preferencia guardada el valor es el de
# hoy: tema de sistema, acento actual y todo en su sitio y a la vista.
# Los modelos de LLM son el slice 2 y no se tocan aquí: cambian qué datos salen
# del equipo y no son una preferencia de color.

def _filas_orden(catalogo, orden) -> list[dict]:
    """Una fila por nombre: cómo se llama, si se ve y si puede moverse.

    Los botones de los extremos no se pintan porque no harían nada: el primero
    no puede subir y el último no puede bajar. La fila de un oculto ofrece
    «mostrar» en lugar de «ocultar», y sigue estando en su sitio del orden.
    """
    titulos = dict(catalogo)
    return [
        {
            "clave": clave,
            "nombre": titulos.get(clave, clave),
            "visible": not oculto,
            "subir": posicion > 0,
            "bajar": posicion < len(orden) - 1,
        }
        for posicion, (clave, oculto) in enumerate(orden)
    ]


def _datos_opciones(conn, error: str = "") -> dict:
    """Lo que pinta la pantalla: lo elegido, las opciones y su contraste medido.

    Las opciones salen del almacén y no de una lista de la plantilla: lo que se
    puede elegir es exactamente lo que se puede guardar. El orden (S6) sale del
    mismo sitio: los bloques de la portada y los módulos del registro, con lo
    guardado delante y lo que no estaba al final.
    """
    titulos = [(m.nombre, m.titulo) for m in modulos]
    return {
        "tema": pref.tema(conn),
        "acento": pref.acento(conn),
        "temas": pref.TEMAS,
        "presets": pref.presets_medidos(),
        "orden_bloques": _filas_orden(
            pref.BLOQUES_PORTADA, pref.orden_portada(conn)
        ),
        "orden_modulos": _filas_orden(
            titulos, pref.orden_modulos(conn, [nombre for nombre, _ in titulos])
        ),
        "error": error,
    }


def _pantalla_opciones(request: Request, datos: dict):
    return plantillas.TemplateResponse(
        request, "opciones.html", _contexto(request, activo="opciones", datos=datos)
    )


@app.get("/opciones", response_class=HTMLResponse)
def vista_opciones(request: Request):
    """La pantalla de opciones, con lo que hay guardado."""
    with conexion() as conn:
        datos = _datos_opciones(conn)
    return _pantalla_opciones(request, datos)


@app.post("/opciones/apariencia")
async def guardar_apariencia(request: Request):
    """Guarda el tema, el acento o los dos, y vuelve a la pantalla.

    Redirige porque guardar no es idempotente en el sentido que importa: un
    refresco del navegador sobre el POST volvería a escribir. Cada grupo de
    radios es su propio formulario, así que el campo que llega es el que se
    guarda; un valor que no existe no se recorta en silencio, se dice en la
    pantalla y no toca lo que ya estaba guardado.
    """
    campos = _formulario(await request.body())
    with conexion() as conn:
        try:
            if "tema" in campos:
                pref.guardar_tema(conn, campos["tema"].strip())
            if "acento" in campos:
                pref.guardar_acento(conn, campos["acento"].strip())
        except pref.ErrorPreferencia as error:
            return _pantalla_opciones(request, _datos_opciones(conn, str(error)))
    return RedirectResponse("/opciones", status_code=303)


@app.post("/opciones/portada")
async def cambiar_orden_portada(request: Request):
    """Sube, baja, oculta o muestra un bloque de la portada, y vuelve.

    Es un formulario por fila, como los radios de la apariencia: sin JavaScript,
    cada botón es su propio envío y el campo que llega es el que se aplica.
    Redirige porque un refresco sobre el `POST` volvería a mover el bloque, y una
    acción imposible —ocultar el último bloque— se dice en la pantalla y no toca
    lo que ya estaba guardado.
    """
    campos = _formulario(await request.body())
    with conexion() as conn:
        try:
            pref.cambiar_portada(
                conn,
                campos.get("accion", "").strip(),
                campos.get("bloque", "").strip(),
            )
        except pref.ErrorPreferencia as error:
            return _pantalla_opciones(request, _datos_opciones(conn, str(error)))
    return RedirectResponse("/opciones", status_code=303)


@app.post("/opciones/modulos")
async def cambiar_orden_modulos(request: Request):
    """Sube, baja, oculta o muestra un módulo de la barra, y vuelve.

    Los nombres conocidos son los del registro, no una lista del almacén: un
    módulo que se quita del registro deja su nombre en lo guardado, y al leer se
    ignora en vez de romper el menú.
    """
    campos = _formulario(await request.body())
    nombres = [m.nombre for m in modulos]
    with conexion() as conn:
        try:
            pref.cambiar_modulos(
                conn,
                campos.get("accion", "").strip(),
                campos.get("modulo", "").strip(),
                nombres,
            )
        except pref.ErrorPreferencia as error:
            return _pantalla_opciones(request, _datos_opciones(conn, str(error)))
    return RedirectResponse("/opciones", status_code=303)


@app.get("/api/patrimonio")
def api_patrimonio(mes: str = ""):
    """Patrimonio neto unificado (AvaricIA + Cartera + deudas) y tasa de ahorro."""
    with conexion() as conn:
        res = patrimonio.resumen_patrimonio(conn, mes=mes.strip() or None)
    return {"ok": True, **res}


CARPETA_AUDIO = config.datos / "models" / "kokoro" / "cache"


def _formulario(crudo: bytes) -> dict[str, str]:
    """Los campos de un formulario HTML, sin dependencias nuevas.

    El navegador manda `application/x-www-form-urlencoded`, que `urllib` ya sabe
    leer. `request.form()` de Starlette pide `python-multipart`, que no está en
    `requirements.txt`: leerlo acá evita que la pantalla dependa de algo que la
    app no declara.
    """
    pares = urllib.parse.parse_qs(
        crudo.decode("utf-8", errors="replace"), keep_blank_values=True
    )
    return {clave: valores[0] for clave, valores in pares.items()}


def _marcado(campos: dict[str, str], nombre: str) -> bool:
    """Una casilla del formulario: ausente es apagada, presente es marcada.

    El navegador manda el campo sólo si está marcado, con el `value` de la
    casilla («1» acá). Se mira la presencia y no el texto: un `0` también es una
    casilla marcada, y leerlo como apagada sería adivinar la intención.
    """
    return bool(campos.get(nombre, "").strip())


def _entero(valor: object, que: str) -> int:
    """Un número de la URL o del formulario, o un error en español.

    `ErrorLector` es un `ValueError` de dominio: quien lo atrapa pinta el mensaje
    en la pantalla y nunca deja escapar un 500.
    """
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        raise lectura.ErrorLector(f"«{valor}» no es un número de {que}") from None


def _vaults_para_cerebro() -> list[dict]:
    """Vaults activos en este dispositivo, con soporte de `VICTORIA_VAULT_ROOT`."""
    return cerebro_router.vaults_para_cerebro(sys.modules[__name__])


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


app.include_router(weather_router.crear_router(sys.modules[__name__]))
app.include_router(agenda_router.crear_router(sys.modules[__name__]))
app.include_router(markets_router.crear_router(sys.modules[__name__]))
app.include_router(finance_router.crear_router(sys.modules[__name__]))
app.include_router(reader_router.crear_router(sys.modules[__name__]))
app.include_router(capture_router.crear_router(sys.modules[__name__]))
app.include_router(trading_router.crear_router(sys.modules[__name__]))
app.include_router(cerebro_router.crear_router(sys.modules[__name__]))
