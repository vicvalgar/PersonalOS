"""VictorIA · shell del dashboard.

Arranque:
    uvicorn app:app --reload --port 8000

El shell no conoce ningún módulo por su nombre: los recorre desde el registro.
Si un módulo falta, el dashboard sigue funcionando (ADR 003, regla 1).
"""

from __future__ import annotations

import calendar
import re
import sqlite3
import sys
import urllib.parse
from contextlib import asynccontextmanager, contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable

from fastapi import Body, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from core import config as cfg
from core import db
from core import preferencias as pref
from core import router as rt
from core import telegram as tg
from core.money import ErrorDinero, formatear, repartir_igual
from modules.designer import service as dsp
from modules.finance import service as fin
from modules.reader import service as lectura
from modules.tutor import service as tutoria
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
with conexion() as _c:
    db.inicializar(_c, registry.tablas_de(modulos) + rt.TABLAS)

# --- El bot de Telegram ------------------------------------------------------
#
# El bucle vive en `core/telegram.py` y los comandos los declara cada módulo: el
# shell sólo los junta, igual que junta la barra lateral. Arranca con la app y
# sólo si el usuario lo pidió (`VICTORIA_TELEGRAM_BOT=1`) y hay token: el
# dashboard se importa en los tests, y abrir un socket a Telegram al importarlo
# sería una prueba que sale a la red. Si el bot no arranca —sin token, con dos
# módulos reclamando el mismo comando— la web sigue: el dashboard no depende de
# ningún módulo (ADR 003, regla 1).


def _arrancar_bot():
    """Arranca el bot con los comandos de los módulos activos, o devuelve None."""
    if not tg.pedido():
        return None
    try:
        bot = tg.Bot(tg.token(), registry.comandos_telegram(modulos), tg.permitidos())
        bot.arrancar()
        return bot
    except Exception as error:  # noqa: BLE001 - la web no puede morir por el bot
        print(f"telegram: no arrancó ({type(error).__name__}: {error})", file=sys.stderr)
        return None


@asynccontextmanager
async def _vida(_app: FastAPI):
    """El bot arranca y se para con la app, y su fallo no se lleva la web."""
    bot = _arrancar_bot()
    try:
        yield
    finally:
        if bot is not None:
            bot.parar()


app = FastAPI(title="VictorIA", docs_url=None, redoc_url=None, lifespan=_vida)
app.mount("/static", StaticFiles(directory=UI / "static"), name="static")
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
        apariencia = pref.apariencia(conn)
        visibles = pref.modulos_visibles(conn, nombres)
    por_nombre = {m.nombre: m for m in modulos}
    return {
        "request": request,
        "modulos": [por_nombre[nombre] for nombre in visibles],
        "activo": activo,
        "avisos": _avisos(),
        "apariencia": apariencia,
        **extra,
    }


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


# El cielo de la portada: cuatro estados y la noche aparte. El fondo sólo sabe
# distinguir cuatro cielos, así que la descripción del día se resume a uno. El
# orden importa: «aguanieve» lleva «nieve» y «lluvia helada» lleva «lluvia».
_CIELOS = (
    ("nieve", ("nieve", "aguanieve", "granos")),
    ("lluvia", ("lluvia", "chubasco", "tormenta", "llovizna")),
    ("sol", ("despejado", "soleado")),
)


def _es_de_noche(hoy, momento: datetime | None = None) -> bool:
    """Si a esta hora ya es de noche, con el amanecer y el atardecer del día.

    Los dos vienen de Open-Meteo como `2026-11-06T07:52`, en hora local y con el
    mismo formato, así que la comparación es de texto y no hay que interpretar
    fechas. Sin ellos se cae a la hora: antes de las 7 o después de las 21.
    """
    momento = momento or datetime.now()
    ahora = momento.strftime("%Y-%m-%dT%H:%M")
    amanecer = getattr(hoy, "amanecer", None)
    atardecer = getattr(hoy, "atardecer", None)
    if amanecer and atardecer:
        return not (amanecer <= ahora <= atardecer)
    return momento.hour < 7 or momento.hour >= 21


def _cielo_portada(hoy, momento: datetime | None = None) -> dict:
    """El estado del cielo para pintar el fondo de la portada.

    Es decoración, no información: la descripción real, la probabilidad y las
    temperaturas las da el bloque del clima. Sin previsión devuelve un
    diccionario vacío y la portada se queda en su fondo normal, porque inventar
    un cielo despejado cuando no hay dato es afirmar algo que no se sabe.
    """
    if hoy is None:
        return {}
    descripcion = (getattr(hoy, "descripcion", "") or "").lower()
    estado = "nubes"
    for nombre, pistas in _CIELOS:
        if any(pista in descripcion for pista in pistas):
            estado = nombre
            break
    return {"estado": estado, "noche": _es_de_noche(hoy, momento)}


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
    datos = consultas["cartera"](refrescar=False)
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
    """Lo que espera una decisión: deudas pendientes y gastos sin confirmar.

    Las deudas las cuenta el servicio (`deudas` ya excluye las saldadas y las
    quitadas). Los borradores son gastos compartidos en estado `borrador`: un
    gasto que todavía no es un gasto y espera que alguien lo cierre.
    """
    if _modulo_finance() is None:
        return {"deudas": 0, "borradores": 0}
    with conexion() as conn:
        deudas = fin.deudas(conn)
        borradores = [
            gasto
            for grupo in fin.grupos(conn)
            for gasto in fin.gastos_compartidos(conn, grupo.id)
            if gasto.estado == "borrador"
        ]
    return {"deudas": len(deudas), "borradores": len(borradores)}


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
    bloques = [
        {"clave": clave, "columna": _COLUMNA_BLOQUE[clave]} for clave in visibles
    ]
    return {
        "ahora": _ahora(),
        "clima": _portada_clima(),
        "cartera": _portada_cartera(),
        "notas": _portada_notas(),
        "pendientes": _portada_pendientes(),
        "bloques": bloques,
        "columnas": "dos" if len({b["columna"] for b in bloques}) == 2 else "una",
    }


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
    """La bandeja de Notas, con el resultado de la última nota añadida.

    El aviso viaja en la URL porque el POST que lo produce redirige: es la misma
    forma que usan Papers y el Lector, y la única que deja la pantalla en una
    dirección que se puede recargar sin repetir la escritura.
    """
    captura = next((m for m in modulos if m.nombre == "captura"), None)
    if captura is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )
    return plantillas.TemplateResponse(
        request, "bandeja.html",
        _contexto(
            request,
            activo="captura",
            datos=captura.queries()["bandeja"](),
            aviso=request.query_params.get("anadida", ""),
        ),
    )


@app.post("/modulo/captura/anadir")
async def anadir_nota(request: Request):
    """Añade una nota desde la pantalla de Notas y vuelve con 303 (A7).

    Redirige porque crear una nota no es idempotente en el sentido que importa:
    un refresco del navegador sobre el POST volvería a escribirla. El resultado
    —dónde quedó o por qué no se pudo— viaja en la URL y se lee en la pantalla
    siguiente.

    Los campos se leen con `_formulario`, como los demás POST de la app:
    `request.form()` de Starlette pide `python-multipart`, que no está en
    `requirements.txt`. La casilla de guardar en Obsidian se lee con `_marcado`,
    así que ausente es apagada: es el lado seguro, el que no escribe en el vault.
    Sin vault configurado el comando contesta el motivo y no es un 500 (S5).
    """
    captura = next((m for m in modulos if m.nombre == "captura"), None)
    if captura is None:
        # Sin módulo no hay dónde añadir: la vuelta cae en el estado vacío del
        # shell, igual que el GET (ADR 003, regla 1).
        return RedirectResponse("/modulo/captura", status_code=303)

    campos = _formulario(await request.body())
    resultado = captura.commands()["anadir"](
        campos.get("titulo", ""),
        campos.get("contenido", ""),
        en_vault=_marcado(campos, "en_vault"),
    )

    if not resultado.ok:
        aviso = f"no se añadió: {resultado.error}"
    elif resultado.duplicado:
        titulo = resultado.entrada.titulo if resultado.entrada else ""
        aviso = f"ya estaba: {titulo}"
    else:
        titulo = resultado.entrada.titulo if resultado.entrada else ""
        en_vault = bool(resultado.entrada and resultado.entrada.en_vault)
        donde = "en el vault" if en_vault else "sólo en VictorIA"
        aviso = f"añadida {donde}: {titulo}"

    return RedirectResponse(
        "/modulo/captura?" + urllib.parse.urlencode({"anadida": aviso}),
        status_code=303,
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


# --- Finance -----------------------------------------------------------------
#
# Auditoría §8: por Telegram sólo se registra; los saldos, los historiales y los
# detalles se quedan en esta página. Los importes llegan como texto y los
# convierte el servicio con `core.money.a_centimos`: acá no hay aritmética de
# dinero, sólo llamadas al servicio.


def _modulo_finance():
    return next((m for m in modulos if m.nombre == "finance"), None)


def _campo(cuerpo: dict, clave: str, defecto: str = "") -> str:
    """Un campo del formulario, siempre cadena: el navegador manda texto."""
    valor = cuerpo.get(clave)
    return defecto if valor is None else str(valor).strip()


def _accion_finance(accion: Callable[[object], dict]):
    """Ejecuta una escritura de Finance y traduce el error de dominio a 400.

    Un error de dominio es un mensaje para el usuario, no un 500: la página lo
    muestra tal cual y nunca ve un traceback.

    `IntegrityError` entra acá porque el servicio deja escapar las colisiones de
    nombre único de la base (un grupo o un miembro repetido) en vez de lanzar
    `ErrorFinanzas`. Los `RAISE(ABORT, ...)` de los triggers ya vienen en
    castellano y se muestran tal cual.
    """
    try:
        with conexion() as conn:
            return {"ok": True, **accion(conn)}
    except (fin.ErrorFinanzas, ErrorDinero) as error:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(error)})
    except sqlite3.IntegrityError as error:
        detalle = str(error)
        if "UNIQUE constraint failed" in detalle:
            detalle = "ya existe un registro con ese nombre"
        return JSONResponse(status_code=400, content={"ok": False, "error": detalle})


def _etiqueta_mes(periodo: str) -> str:
    """«Marzo»: el nombre del mes de un periodo `AAAA-MM`.

    El nombre va en castellano y con mayúscula porque es una etiqueta de la
    pantalla, y la tabla de meses ya vive en este archivo. El año se pinta
    aparte, en pequeño, al lado.
    """
    return _MESES[int(periodo[5:7]) - 1].capitalize()


def _datos_tendencia(conn, periodo: str) -> dict:
    """El gasto de los últimos meses, ya en texto, con una serie por moneda.

    Si la base sólo cubre un mes, `meses` trae uno y la pantalla lo dice en vez
    de dibujar una barra sola que no compara nada. Los meses anteriores al
    primer movimiento guardado no llegan acá: el servicio no los inventa.
    """
    tendencia = fin.gasto_por_mes(conn, hasta=periodo)
    return {
        "meses": tendencia.meses,
        "series": [
            {
                "moneda": serie.moneda,
                "total": serie.total,
                "meses": [
                    {
                        "periodo": mes.periodo,
                        "etiqueta": _etiqueta_mes(mes.periodo),
                        "anio": mes.periodo[:4],
                        "total": mes.total,
                        "porcentaje": mes.porcentaje,
                        "ancho": mes.ancho,
                        "en_curso": mes.periodo == periodo,
                    }
                    for mes in serie.meses
                ],
            }
            for serie in tendencia.series
        ],
        "primer_mes": (
            f"{_etiqueta_mes(tendencia.meses[0])} de {tendencia.meses[0][:4]}"
            if tendencia.meses
            else ""
        ),
    }


def _datos_finance_personal(conn) -> dict:
    """Todo lo que necesita la página personal, ya derivado por el servicio.

    La plantilla no consulta ni suma (S3): recibe los saldos y los pendientes
    calculados. Los importes viajan como enteros en unidades menores.
    """
    hoy = date.today()
    periodo = hoy.strftime("%Y-%m")
    ultimo = calendar.monthrange(hoy.year, hoy.month)[1]

    cuentas = fin.cuentas(conn)
    categorias = fin.categorias(conn)
    grupos = []
    for grupo in fin.grupos(conn):
        miembros = fin.miembros(conn, grupo.id)
        saldos = fin.saldos(conn, grupo.id)
        grupos.append(
            {
                "id": grupo.id,
                "nombre": grupo.nombre,
                "moneda": grupo.moneda,
                "miembros": miembros,
                "nombres": {m.id: m.nombre for m in miembros},
                "saldos": [
                    {"miembro": m, "saldo": saldos[m.id]}
                    for m in miembros
                    if m.id in saldos
                ],
                "gastos": fin.gastos_compartidos(conn, grupo.id),
            }
        )

    # Deudas personales (S12): pendientes agrupadas por deudor y moneda, más las
    # ya saldadas, que no desaparecen (S13). Los subtotales los calcula el
    # servicio: acá sólo se agrupan filas, no se suman importes.
    pendientes = fin.deudas(conn)
    deudas_por_persona = [
        {
            "deudor": deudor,
            "deudas": [
                deuda
                for deuda in pendientes
                if deuda.persona == deudor.persona and deuda.moneda == deudor.moneda
            ],
        }
        for deudor in fin.deudores(conn)
    ]

    return {
        "periodo": periodo,
        "cuentas": cuentas,
        "nombres_cuenta": {c.id: c.nombre for c in cuentas},
        "transacciones": fin.transacciones(
            conn, desde=f"{periodo}-01", hasta=f"{periodo}-{ultimo:02d}"
        ),
        "categorias": categorias,
        "nombres_categoria": {c.id: c.nombre for c in categorias},
        "totales": fin.total_mes(conn, periodo),
        "grupos": grupos,
        "deudas": pendientes,
        "deudas_por_persona": deudas_por_persona,
        "saldadas": [
            deuda
            for deuda in fin.deudas(conn, incluir_saldadas=True)
            if deuda.saldada_at is not None
        ],
        "por_cobrar": fin.total_por_cobrar(conn),
        # Presupuesto del mes: el límite de cada categoría contra lo gastado en
        # su misma moneda. El servicio ya lo deriva y lo ordena; acá no se suma.
        "presupuestos": fin.estado_presupuestos(conn, periodo),
        # A14: los dos gráficos del gasto. La proporción de cada categoría y la
        # tendencia de los últimos meses salen del servicio ya calculadas: acá
        # sólo se les pone nombre de mes, que es lo único que necesita la tabla
        # de castellano de este archivo.
        "reparto_categorias": fin.reparto_gasto_por_categoria(conn, periodo),
        "tendencia": _datos_tendencia(conn, periodo),
    }


def _personas(miembros) -> dict[str, int]:
    """Un color por persona, por orden alfabético y estable (S5).

    El orden es el que devuelve el servicio (por nombre), así que el mismo grupo
    se pinta igual en cada visita. Con más de cuatro personas los tokens se
    repiten en orden; el nombre siempre va escrito al lado, así que el color
    nunca es el único dato.
    """
    return {miembro.id: indice % 4 + 1 for indice, miembro in enumerate(miembros)}


def _cada_uno(importe: int, personas: int) -> int:
    """Lo que sale por persona, redondeado a la unidad menor más cercana.

    Es una **aproximación para leer**, no el dato: el reparto guardado es exacto
    y suma el importe (S2, S4). Sin floats: se redondea a la mitad hacia arriba
    con enteros, `(2 * importe + n) // (2 * n)`, así 58,30 € entre cuatro da
    14,58 € y 10,00 € entre tres da 3,33 €.
    """
    return (2 * importe + personas) // (2 * personas)


def _datos_compartido(conn, grupo_elegido: str = "") -> dict:
    """El grupo, sus gastos y las transferencias que lo dejan a cero (S1, S7).

    Todo derivado por el servicio: acá se junta lo que la plantilla pinta y se
    asigna un color por persona. La plantilla no consulta ni suma, y los
    importes viajan como enteros en unidades menores.
    """
    grupos = []
    for grupo in fin.grupos(conn):
        miembros = fin.miembros(conn, grupo.id)
        colores = _personas(miembros)
        nombres = {miembro.id: miembro.nombre for miembro in miembros}

        gastos = []
        total = 0
        for gasto in fin.gastos_compartidos(conn, grupo.id):
            partes = fin.partes(conn, gasto.id)
            # Un borrador todavía no es un gasto: no suma en el total del grupo.
            if gasto.estado == "cerrado":
                total += gasto.importe
            gastos.append(
                {
                    "id": gasto.id,
                    "concepto": gasto.nota or "sin concepto",
                    "fecha": gasto.fecha,
                    "importe": gasto.importe,
                    "moneda": gasto.moneda,
                    "estado": gasto.estado,
                    "pagador": nombres.get(gasto.pagador_id, "quien ya no está"),
                    "persona": colores.get(gasto.pagador_id, 0),
                    "participantes": [parte.nombre for parte in partes],
                    # La regla de «¿son todas iguales?» vive en el servicio: acá
                    # sólo se pregunta, no se vuelve a definir.
                    "desigual": fin.reparto_desigual(conn, gasto.id),
                    "cada_uno": _cada_uno(gasto.importe, len(partes)) if partes else 0,
                }
            )

        grupos.append(
            {
                "id": grupo.id,
                "nombre": grupo.nombre,
                "moneda": grupo.moneda,
                "miembros": [
                    {"id": miembro.id, "nombre": miembro.nombre,
                     "persona": colores[miembro.id]}
                    for miembro in miembros
                ],
                "gastos": gastos,
                "total": total,
                # A14: quién puso el dinero. Lo suma el servicio sobre los
                # gastos cerrados —los mismos que cuentan en el total— y acá
                # sólo se le pone el color de la persona.
                "pagado": [
                    {
                        "miembro_id": fila.miembro_id,
                        "nombre": fila.nombre,
                        "persona": colores.get(fila.miembro_id, 0),
                        "total": fila.total,
                        "porcentaje": fila.porcentaje,
                        "ancho": fila.ancho,
                    }
                    for fila in fin.pagado_por_miembro(conn, grupo.id)
                ],
                "transferencias": [
                    {
                        "de_id": transferencia.de_id,
                        "de_nombre": transferencia.de_nombre,
                        "de_persona": colores.get(transferencia.de_id, 0),
                        "a_id": transferencia.a_id,
                        "a_nombre": transferencia.a_nombre,
                        "a_persona": colores.get(transferencia.a_id, 0),
                        "importe": transferencia.importe,
                    }
                    for transferencia in fin.liquidacion_minima(conn, grupo.id)
                ],
            }
        )

    # El grupo elegido vive lo que dura la petición: no se persiste nada.
    elegido = next(
        (grupo for grupo in grupos if grupo["id"] == grupo_elegido),
        grupos[0] if grupos else None,
    )
    return {"grupos": grupos, "grupo": elegido, "hoy": date.today().isoformat()}


@app.get("/modulo/finance", response_class=HTMLResponse)
def vista_finance(request: Request, grupo: str = ""):
    """La pantalla principal: un grupo, sus gastos y quién debe a quién (S1).

    El grupo elegido viaja en `?grupo=` y no se guarda en ninguna parte: no hay
    nada que recordar entre visitas.
    """
    if _modulo_finance() is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )
    with conexion() as conn:
        datos = _datos_compartido(conn, grupo)
    return plantillas.TemplateResponse(
        request, "finance.html", _contexto(request, activo="finance", datos=datos)
    )


@app.get("/modulo/finance/personal", response_class=HTMLResponse)
def vista_finance_personal(request: Request):
    """Lo personal, en su propia página (S8).

    Cuentas, movimientos, categorías, presupuesto y deudas personales. La
    pantalla principal de Finance es el grupo compartido; esto es lo de antes,
    que no desaparece, sólo se aparta.
    """
    if _modulo_finance() is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )
    with conexion() as conn:
        datos = _datos_finance_personal(conn)
    return plantillas.TemplateResponse(
        request,
        "finance_personal.html",
        _contexto(request, activo="finance", datos=datos),
    )


@app.post("/api/finance/cuentas")
def api_finance_cuenta(cuerpo: dict = Body(...)):
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        ident = fin.crear_cuenta(
            conn,
            _campo(cuerpo, "nombre"),
            _campo(cuerpo, "tipo", "corriente"),
            _campo(cuerpo, "moneda", "EUR"),
        )
        return {"id": ident}

    return _accion_finance(accion)


@app.post("/api/finance/categorias")
def api_finance_categoria(cuerpo: dict = Body(...)):
    """Alta de categoría: sin ella el desplegable de movimientos sólo ofrece «sin categoría»."""
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        ident = fin.crear_categoria(
            conn, _campo(cuerpo, "nombre"), _campo(cuerpo, "tipo", "gasto")
        )
        return {"id": ident}

    return _accion_finance(accion)


@app.post("/api/finance/movimientos")
def api_finance_movimiento(cuerpo: dict = Body(...)):
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        nueva = fin.registrar(
            conn,
            _campo(cuerpo, "cuenta_id"),
            _campo(cuerpo, "fecha"),
            _campo(cuerpo, "tipo", "gasto"),
            _campo(cuerpo, "importe"),
            categoria_id=_campo(cuerpo, "categoria_id") or None,
            nota=_campo(cuerpo, "nota"),
        )
        return {"nueva": nueva}

    return _accion_finance(accion)


@app.post("/api/finance/grupos")
def api_finance_grupo(cuerpo: dict = Body(...)):
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        ident = fin.crear_grupo(
            conn, _campo(cuerpo, "nombre"), _campo(cuerpo, "moneda", "EUR")
        )
        return {"id": ident}

    return _accion_finance(accion)


@app.post("/api/finance/miembros")
def api_finance_miembro(cuerpo: dict = Body(...)):
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        ident = fin.crear_miembro(
            conn, _campo(cuerpo, "grupo_id"), _campo(cuerpo, "nombre")
        )
        return {"id": ident}

    return _accion_finance(accion)


@app.post("/api/finance/gastos")
def api_finance_gasto(cuerpo: dict = Body(...)):
    """Gasto compartido repartido a partes iguales entre los miembros del grupo.

    Se crea en borrador, se reparte y se cierra: los tres pasos son el camino
    que exige la invariante de la base (S2, decisión L3). El importe se lee de
    vuelta del servicio, ya en unidades menores, para que el reparto no haga
    aritmética propia.
    """
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        grupo_id = _campo(cuerpo, "grupo_id")
        gasto_id = fin.crear_gasto_compartido(
            conn,
            grupo_id,
            _campo(cuerpo, "pagador_id"),
            _campo(cuerpo, "fecha"),
            _campo(cuerpo, "importe"),
            nota=_campo(cuerpo, "nota"),
        )
        if gasto_id is None:
            raise fin.ErrorFinanzas("ese gasto ya estaba registrado")

        gasto = fin.gasto_compartido(conn, gasto_id)
        miembros = fin.miembros(conn, grupo_id)
        partes = repartir_igual(gasto.importe, len(miembros))
        fin.repartir_gasto(
            conn, gasto_id, {m.id: parte for m, parte in zip(miembros, partes)}
        )
        fin.cerrar_gasto(conn, gasto_id)
        return {"id": gasto_id, "reparto": partes}

    return _accion_finance(accion)


@app.post("/api/finance/gastos/participantes")
def api_finance_gasto_participantes(cuerpo: dict = Body(...)):
    """Un gasto con quién pagó y quiénes participan, repartido y cerrado de una vez.

    S6: en una cena de cinco puede haber pagado uno y cenado tres, así que el
    reparto va sólo entre los participantes elegidos. Un solo envío hace los tres
    pasos que exige la invariante de la base: crear en borrador, repartir y
    cerrar. El importe se lee de vuelta del servicio, ya en unidades menores.

    Si el reparto falla después de crear el borrador (un participante repetido o
    de otro grupo, que la pantalla no puede mandar), el borrador queda: no suma
    en el total del grupo ni en los saldos, porque sólo los cerrados cuentan.
    """
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    participantes = cuerpo.get("participantes") or []
    if isinstance(participantes, str):
        participantes = [participantes]
    participantes = [str(p).strip() for p in participantes if str(p).strip()]

    def accion(conn):
        # Antes de crear nada: un gasto sin participantes no se crea y no deja
        # un borrador a medias.
        if not participantes:
            raise fin.ErrorFinanzas(
                "hace falta al menos un participante para repartir el gasto"
            )
        gasto_id = fin.crear_gasto_compartido(
            conn,
            _campo(cuerpo, "grupo_id"),
            _campo(cuerpo, "pagador_id"),
            _campo(cuerpo, "fecha"),
            _campo(cuerpo, "importe"),
            nota=_campo(cuerpo, "concepto") or _campo(cuerpo, "nota"),
        )
        if gasto_id is None:
            raise fin.ErrorFinanzas("ese gasto ya estaba registrado")

        fin.repartir_gasto_igual(conn, gasto_id, participantes)
        fin.cerrar_gasto(conn, gasto_id)
        return {
            "id": gasto_id,
            "reparto": [parte.importe for parte in fin.partes(conn, gasto_id)],
        }

    return _accion_finance(accion)


@app.post("/api/finance/liquidaciones/transferencia")
def api_finance_liquidacion_transferencia(cuerpo: dict = Body(...)):
    """Da por hecho uno de los pagos de «quién debe a quién» (S7).

    El importe no lo manda el botón: se lee de `liquidacion_minima`, que es la
    única definición de la transferencia. Si la página está vieja y ese pago ya
    no existe, el error lo dice en vez de apuntar una liquidación inventada.
    """
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        grupo_id = _campo(cuerpo, "grupo_id")
        de_id = _campo(cuerpo, "de_id")
        a_id = _campo(cuerpo, "a_id")
        pendiente = next(
            (
                transferencia
                for transferencia in fin.liquidacion_minima(conn, grupo_id)
                if transferencia.de_id == de_id and transferencia.a_id == a_id
            ),
            None,
        )
        if pendiente is None:
            raise fin.ErrorFinanzas("esa transferencia ya no está pendiente")
        ident = fin.liquidar(
            conn,
            grupo_id,
            de_id,
            a_id,
            _campo(cuerpo, "fecha") or date.today().isoformat(),
            pendiente.importe,
            _campo(cuerpo, "nota"),
        )
        return {"id": ident, "importe": pendiente.importe}

    return _accion_finance(accion)


@app.post("/api/finance/liquidaciones")
def api_finance_liquidacion(cuerpo: dict = Body(...)):
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        ident = fin.liquidar(
            conn,
            _campo(cuerpo, "grupo_id"),
            _campo(cuerpo, "de_id"),
            _campo(cuerpo, "a_id"),
            _campo(cuerpo, "fecha"),
            _campo(cuerpo, "importe"),
            _campo(cuerpo, "nota"),
        )
        return {"id": ident}

    return _accion_finance(accion)


@app.post("/api/finance/presupuestos")
def api_finance_presupuesto(cuerpo: dict = Body(...)):
    """Fija el presupuesto de una categoría de gasto para un mes.

    El periodo vacío significa el mes en curso: el formulario lo trae puesto y el
    usuario no tiene que escribir `AAAA-MM` para lo de siempre.
    """
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        ident = fin.crear_presupuesto(
            conn,
            _campo(cuerpo, "categoria_id"),
            _campo(cuerpo, "periodo") or date.today().strftime("%Y-%m"),
            _campo(cuerpo, "importe"),
            _campo(cuerpo, "moneda", "EUR") or "EUR",
        )
        return {"id": ident}

    return _accion_finance(accion)


@app.post("/api/finance/presupuestos/borrar")
def api_finance_presupuesto_borrar(cuerpo: dict = Body(...)):
    """Quita el presupuesto. Es un borrado suave: la fila queda marcada."""
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        ident = _campo(cuerpo, "id")
        if not fin.borrar_presupuesto(conn, ident):
            raise fin.ErrorFinanzas("ese presupuesto no existe o ya estaba quitado")
        return {"id": ident}

    return _accion_finance(accion)


@app.post("/api/finance/deudas")
def api_finance_deuda(cuerpo: dict = Body(...)):
    """Apunta una deuda personal: un préstamo, no un gasto compartido (S12).

    No pide grupo ni reparto, y no escribe en las tablas del gasto compartido
    (S14). La fecha vacía significa hoy.
    """
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        ident = fin.crear_deuda(
            conn,
            _campo(cuerpo, "persona"),
            _campo(cuerpo, "concepto"),
            _campo(cuerpo, "importe"),
            fecha=_campo(cuerpo, "fecha") or None,
            moneda=_campo(cuerpo, "moneda", "EUR") or "EUR",
        )
        if ident is None:
            raise fin.ErrorFinanzas("esa deuda ya estaba apuntada")
        return {"id": ident}

    return _accion_finance(accion)


@app.post("/api/finance/deudas/saldar")
def api_finance_deuda_saldar(cuerpo: dict = Body(...)):
    """Marca la deuda como cobrada. La fila no se borra (S13)."""
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        ident = _campo(cuerpo, "id")
        if not fin.saldar_deuda(conn, ident):
            raise fin.ErrorFinanzas("esa deuda no existe, ya estaba saldada o se quitó")
        return {"id": ident}

    return _accion_finance(accion)


@app.post("/api/finance/deudas/borrar")
def api_finance_deuda_borrar(cuerpo: dict = Body(...)):
    """Quita la deuda porque se cargó mal. Es un borrado suave (S13)."""
    if _modulo_finance() is None:
        return {"ok": False, "error": "módulo no disponible"}

    def accion(conn):
        ident = _campo(cuerpo, "id")
        if not fin.borrar_deuda(conn, ident):
            raise fin.ErrorFinanzas("esa deuda no existe o ya estaba quitada")
        return {"id": ident}

    return _accion_finance(accion)


# --- Lector -------------------------------------------------------------------
#
# S5: cero JavaScript. El reproductor es un `<audio>` nativo y los controles son
# formularios que hacen POST y redirigen; no hay una línea de script.
#
# `guardar` no es idempotente (dos envíos del mismo formulario son dos
# documentos), así que después de guardar se redirige: recargar el reproductor no
# duplica nada. Un fallo de extracción no se guarda y se dice en la pantalla.

# Las siete velocidades que ofrece la pantalla. El servicio acepta de "0.90" a
# "1.20" con dos decimales: el desplegable no puede mandar otra cosa, y lo que
# llegue por fuera lo sigue rechazando el servicio, no la plantilla.
VELOCIDADES_LECTOR = ("0.90", "0.95", "1.00", "1.05", "1.10", "1.15", "1.20")

# El WAV de cada párrafo se guarda aquí, con el hash de (texto, voz, velocidad)
# como nombre. `data/` está ignorado por git. Sale de `config.datos` y no de una
# ruta fija: así otro equipo —o un test— no escribe en el repo.
CARPETA_AUDIO = config.datos / "models" / "kokoro" / "cache"


def _modulo_lector():
    """El módulo Lector, o None: el shell no lo conoce de antemano."""
    return _modulo("lector")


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


def _datos_lector(documento_id: int | None = None) -> dict:
    """Lo que pinta la pantalla: el documento en curso, su párrafo y la lista.

    Todo lo deriva el servicio; acá sólo se recorta a lo que la plantilla pinta.
    Levanta `lectura.ErrorLector` si el documento no existe: quien llama decide
    si eso es la pantalla con el error o un 404.
    """
    datos = {
        "documento": None,
        "parrafo": None,
        "velocidad": lectura.VELOCIDAD_POR_DEFECTO,
        "velocidades": VELOCIDADES_LECTOR,
        "documentos": [],
        "error": "",
        # Lo que el usuario escribió, para no perderlo si la extracción falla.
        "origen": "",
        "tipo": "url",
    }
    lector = _modulo_lector()
    if lector is None:
        return datos

    consultas = lector.queries()
    datos["documentos"] = [
        {**documento, "estado": consultas["estado"](documento["id"])}
        for documento in consultas["documentos"]()
    ]
    if documento_id is None:
        return datos

    documento = consultas["documento"](documento_id)
    estado = consultas["estado"](documento_id)
    parrafos = documento["parrafos"]
    total = len(parrafos)
    # El servicio ya recorta al avanzar; esto es por si un documento guardado
    # antes tuviera un estado que no cabe en sus párrafos.
    indice = min(max(estado["parrafo"], 0), max(total - 1, 0))
    datos["documento"] = {
        "id": documento["id"],
        "titulo": documento["titulo"] or "Sin título",
        "fuente": documento["fuente"],
    }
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
    return plantillas.TemplateResponse(
        request, "lector.html", _contexto(request, activo="lector", datos=datos)
    )


def _lector_con_error(request: Request, error: str, documento_id: int | None = None):
    """La pantalla con un error del servicio: un mensaje, nunca un 500.

    Si el documento existe, se pinta igual y el error va arriba: el usuario ve
    qué pasó sin perder el párrafo en el que estaba.
    """
    datos = _datos_lector()
    if documento_id is not None:
        try:
            datos = _datos_lector(documento_id)
        except lectura.ErrorLector:
            pass  # el documento no existe: queda la pantalla con el formulario
    datos["error"] = error
    return _pantalla_lector(request, datos)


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


@app.get("/modulo/lector", response_class=HTMLResponse)
def vista_lector(request: Request, documento: str = ""):
    """El formulario si no hay documento; el reproductor si lo hay.

    `?documento=N` es el único estado de la pantalla: no se guarda en ninguna
    parte, así que abrir dos documentos en dos pestañas no se pisa.
    """
    if _modulo_lector() is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )
    if not documento.strip():
        return _pantalla_lector(request, _datos_lector())
    try:
        datos = _datos_lector(_entero(documento, "documento"))
    except lectura.ErrorLector as error:
        return _lector_con_error(request, str(error))
    return _pantalla_lector(request, datos)


@app.post("/modulo/lector/guardar")
async def guardar_lector(request: Request):
    """Extrae la fuente, la guarda y redirige al reproductor.

    Redirige porque `guardar` no es idempotente: dos envíos del mismo formulario
    son dos documentos. Un fallo de extracción no se guarda y se dice en la
    pantalla, sin redirigir a ningún reproductor.
    """
    if _modulo_lector() is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )

    campos = _formulario(await request.body())
    origen = campos.get("origen", "").strip()
    tipo = campos.get("tipo", "url").strip() or "url"

    try:
        extraccion = _extraer_lector(origen, tipo)
    except lectura.ErrorLector as error:
        datos = _datos_lector()
        datos.update({"error": str(error), "origen": origen, "tipo": tipo})
        return _pantalla_lector(request, datos)

    if extraccion["error"]:
        datos = _datos_lector()
        datos.update({"error": extraccion["error"], "origen": origen, "tipo": tipo})
        return _pantalla_lector(request, datos)

    resultado = _modulo_lector().commands()["guardar"](extraccion)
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


@app.post("/modulo/lector/avanzar")
async def avanzar_lector(request: Request):
    """Mueve el párrafo y vuelve al reproductor. En los bordes, no se mueve."""
    if _modulo_lector() is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )

    campos = _formulario(await request.body())
    documento_id = None
    try:
        documento_id = _entero(campos.get("documento", ""), "documento")
        delta = _entero(campos.get("delta", "1"), "salto")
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


@app.post("/modulo/lector/velocidad")
async def velocidad_lector(request: Request):
    """Cambia la velocidad de lectura y vuelve al reproductor.

    Una velocidad que el servicio no acepta es un mensaje en la pantalla: la
    velocidad se rechaza, nunca se recorta en silencio.
    """
    if _modulo_lector() is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )

    campos = _formulario(await request.body())
    documento_id = None
    try:
        documento_id = _entero(campos.get("documento", ""), "documento")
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


@app.get("/api/lector/audio")
def audio_lector(documento: str = "", parrafo: str = ""):
    """El WAV del párrafo, sintetizado la primera vez y guardado en disco.

    Sin JavaScript, el `<audio>` pide esto directamente. La síntesis es lenta
    (RTF ~5 en este equipo), así que el WAV se cachea por hash de (texto, voz,
    velocidad): el mismo párrafo no se sintetiza dos veces.

    `no-store` porque la URL no lleva la velocidad: si se cambia la velocidad y
    el navegador sirviera su copia, se oiría la anterior.
    """
    if _modulo_lector() is None:
        return JSONResponse(
            status_code=404, content={"error": "módulo no disponible"}
        )

    consultas = _modulo_lector().queries()
    try:
        documento_id = _entero(documento, "documento")
        indice = _entero(parrafo, "párrafo")
        datos = consultas["documento"](documento_id)
        estado = consultas["estado"](documento_id)
    except lectura.ErrorLector as error:
        return JSONResponse(status_code=404, content={"error": str(error)})

    parrafos = datos["parrafos"]
    if not 0 <= indice < len(parrafos):
        return JSONResponse(
            status_code=404,
            content={"error": f"El documento no tiene un párrafo {indice + 1}"},
        )

    try:
        wav = lectura.sintetizar_cacheado(
            parrafos[indice], velocidad=estado["velocidad"], carpeta=CARPETA_AUDIO
        )
    except (RuntimeError, ValueError) as error:
        # Falta el modelo o no hay texto: se dice, no se devuelve un WAV vacío.
        return JSONResponse(status_code=503, content={"error": str(error)})

    return Response(
        content=wav, media_type="audio/wav", headers={"Cache-Control": "no-store"}
    )


# --- Papers -------------------------------------------------------------------
#
# T1 dejó el contrato y el esqueleto; T3 trae el feed, T4 el resumen y T5 la
# nota. La pantalla lee las queries del módulo —las tarjetas, que ya traen su
# resumen, el estado y qué papers tienen ya su nota— y no calcula nada: el orden,
# el recorte de la fecha, los autores y qué paper tiene síntesis ya vienen
# resueltos. Los tres botones son POST de verdad, sin JavaScript, y redirigen
# para que un refresco del navegador no vuelva a pedirle la lista a arXiv, a
# mandar el abstract al proveedor ni a escribir la nota otra vez. La ruta trata
# el módulo ausente igual que las demás (ADR 003, regla 1): si falta, el
# dashboard sigue.


def _datos_papers(
    papers, refresco: str = "", resumen: str = "", nota: str = ""
) -> dict:
    """Lo que pinta la pantalla: las tarjetas, el estado y el último resultado.

    `refresco`, `resumen` y `nota` llegan de la URL y no de la base: el resultado
    de cada POST no se guarda en ninguna parte, igual que el `?informe=` del
    Análisis, así que dos pestañas no se pisan. Un fallo de red, un rechazo del
    router o un vault que no está se leen en la pantalla siguiente en vez de
    perderse (S5).

    `notas` es qué papers ya tienen su nota en el vault (T5), con la ruta que la
    tarjeta enseña. Se resuelve por consulta y no en la plantilla: la pantalla no
    sabe de archivos.

    `niveles` es la lista de las tres lecturas con su nombre y su línea de para
    qué sirve cada una. Va en los datos y no en la plantilla para que la tarjeta
    y el pedido no puedan discrepar sobre cuáles hay: la lista vive en el
    servicio, que es quien la guarda.
    """
    consultas = papers.queries()
    return {
        "papers": consultas["tarjetas"](),
        "motivo": consultas["estado"](),
        "notas": consultas["notas"](),
        "niveles": consultas["niveles"](),
        "refresco": refresco.strip(),
        "resumen": resumen.strip(),
        "nota": nota.strip(),
    }


def _resultado_resumen(resultado: dict) -> str:
    """El resultado de resumir un paper en una frase, para leerla a la vuelta.

    El comando devuelve el nivel, el modelo que escribió esa lectura o el motivo
    por el que no se pudo. La frase se arma acá y no en la plantilla porque la
    plantilla no tiene por qué saber qué claves trae el comando. El nivel va
    delante porque con tres lecturas «escrito por Mistral» no dice cuál se
    escribió. No se repite el texto del resumen: ya está en su tarjeta, y la URL
    no es sitio para un párrafo.
    """
    if not resultado.get("ok"):
        return resultado.get("motivo") or "No se pudo resumir el paper"
    modelo = resultado.get("modelo") or "el modelo"
    nombre = resultado.get("nivel_nombre") or "resumen"
    return f"{nombre.lower()} escrito por {modelo}"


def _resultado_nota(resultado: dict) -> str:
    """El resultado de guardar la nota en una frase, para leerla a la vuelta.

    El comando devuelve la ruta de la nota dentro del vault, o el motivo por el
    que no se pudo. Se enseña la ruta relativa —`Papers/<id>.md`— y no la del
    equipo: lo que el usuario necesita es encontrarla en Obsidian, y una ruta
    absoluta en la URL no le dice nada a nadie más.
    """
    if not resultado.get("ok"):
        return resultado.get("motivo") or "No se pudo guardar la nota"
    return f"guardada en {resultado.get('relativa') or 'el vault'}"


def _resumen_refresco(resultado: dict) -> str:
    """El resultado del refresco en una frase, para leerla a la vuelta.

    El comando devuelve cuántos vinieron y cuántos eran nuevos, o el motivo por
    el que no se pudo. La frase se arma acá y no en la plantilla porque la
    plantilla no tiene por qué saber qué claves trae el comando.
    """
    if not resultado.get("ok"):
        return resultado.get("motivo") or "No se pudo refrescar el feed"
    recibidos = resultado.get("recibidos") or 0
    nuevos = resultado.get("nuevos") or 0
    return (
        f"{recibidos} paper{'' if recibidos == 1 else 's'} de arXiv, "
        f"{nuevos} nuevo{'' if nuevos == 1 else 's'}"
    )


@app.get("/modulo/papers", response_class=HTMLResponse)
def vista_papers(
    request: Request, refresco: str = "", resumen: str = "", nota: str = ""
):
    """El feed de papers, de uno en uno (S2).

    `?refresco=`, `?resumen=` y `?nota=` son el resultado del último POST de cada
    botón: la pantalla los enseña y no los guarda, así que abrir dos pestañas no
    se pisa.
    """
    papers = _modulo("papers")
    if papers is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )

    return plantillas.TemplateResponse(
        request,
        "papers.html",
        _contexto(
            request,
            activo="papers",
            datos=_datos_papers(papers, refresco, resumen, nota),
        ),
    )


@app.post("/modulo/papers/refrescar")
def refrescar_papers():
    """Pide papers a arXiv y vuelve al feed con 303.

    Redirige porque el refresco no es idempotente en el sentido que importa: un
    refresco del navegador sobre el POST volvería a pedirle la lista a arXiv. El
    resultado —cuántos vinieron o por qué no se pudo— viaja en la URL y se lee en
    la pantalla siguiente. Sin red el módulo no se rompe y la caché se queda como
    estaba (S5), así que el fallo se cuenta, no se convierte en un 500.
    """
    papers = _modulo("papers")
    if papers is None:
        # Sin módulo no hay nada que refrescar: la vuelta cae en el estado vacío
        # del shell, igual que el GET (ADR 003, regla 1).
        return RedirectResponse("/modulo/papers", status_code=303)

    resultado = papers.commands()["refrescar"]()
    return RedirectResponse(
        "/modulo/papers?"
        + urllib.parse.urlencode({"refresco": _resumen_refresco(resultado)}),
        status_code=303,
    )


@app.post("/modulo/papers/resumir")
async def resumir_paper(request: Request):
    """Resume un paper y vuelve al feed con 303.

    Redirige como el refresco, y por el mismo motivo: un refresco del navegador
    sobre el POST volvería a mandar el abstract al proveedor y a pagar otra
    llamada. El resultado —quién escribió la síntesis o por qué no se pudo— viaja
    en la URL y se lee en la pantalla siguiente; el resumen se lee en su tarjeta,
    que es donde vive.

    El id y el nivel llegan en campos ocultos del formulario y se leen con
    `_formulario`, como los demás POST de la app: `request.form()` de Starlette
    pide `python-multipart`, que no está en `requirements.txt`. Un id que no es
    un número no es un 500: se cuenta a la vuelta, en la misma pantalla. El nivel
    viaja tal cual y el comando dice si no existe; vacío es el básico, así que un
    formulario viejo —el que sólo mandaba el id— sigue funcionando.
    """
    papers = _modulo("papers")
    if papers is None:
        # Sin módulo no hay nada que resumir: la vuelta cae en el estado vacío
        # del shell, igual que el GET (ADR 003, regla 1).
        return RedirectResponse("/modulo/papers", status_code=303)

    campos = _formulario(await request.body())
    try:
        paper_id = _entero(campos.get("paper_id", ""), "paper")
    except lectura.ErrorLector as error:
        return RedirectResponse(
            "/modulo/papers?" + urllib.parse.urlencode({"resumen": str(error)}),
            status_code=303,
        )

    # El comando nunca levanta: un nivel que no existe, un rechazo del router o
    # un proveedor caído vuelven como motivo, y el feed sigue en pie (S5,
    # ADR 003 regla 1).
    resultado = papers.commands()["resumir"](
        paper_id, nivel=campos.get("nivel", "")
    )
    return RedirectResponse(
        "/modulo/papers?"
        + urllib.parse.urlencode({"resumen": _resultado_resumen(resultado)}),
        status_code=303,
    )


@app.post("/modulo/papers/guardar_nota")
async def guardar_nota_paper(request: Request):
    """Guarda la síntesis de un paper como nota en el vault, y vuelve con 303.

    Redirige como el refresco y el resumen, y por el mismo motivo: un refresco
    del navegador sobre el POST volvería a escribir la nota. El resultado —dónde
    quedó o por qué no se pudo— viaja en la URL y se lee en la pantalla
    siguiente. La nota se escribe en la carpeta que el módulo posee, nunca en las
    del usuario (regla dura 3).

    El id llega en un campo oculto del formulario y se lee con `_formulario`,
    como los demás POST de la app. Sin vault configurado, con el vault ausente o
    con un disco que no deja escribir el comando devuelve el motivo: no es un
    500 (S5, ADR 003 regla 1).
    """
    papers = _modulo("papers")
    if papers is None:
        # Sin módulo no hay nada que guardar: la vuelta cae en el estado vacío
        # del shell, igual que el GET (ADR 003, regla 1).
        return RedirectResponse("/modulo/papers", status_code=303)

    campos = _formulario(await request.body())
    try:
        paper_id = _entero(campos.get("paper_id", ""), "paper")
    except lectura.ErrorLector as error:
        return RedirectResponse(
            "/modulo/papers?" + urllib.parse.urlencode({"nota": str(error)}),
            status_code=303,
        )

    resultado = papers.commands()["guardar_nota"](paper_id)
    return RedirectResponse(
        "/modulo/papers?"
        + urllib.parse.urlencode({"nota": _resultado_nota(resultado)}),
        status_code=303,
    )


# --- TutorIA ------------------------------------------------------------------
#
# S8: el tutor tiene módulo propio y su ruta, como los demás. La pantalla lee las
# dos cosas que el módulo sabe —el estado del modelo y el resumen— y no calcula
# nada: las partes ya vienen ordenadas y con su título, y el motivo del fallo ya
# viene en castellano.
#
# El texto sale de dos sitios y de ninguno más: lo que el usuario pega, o lo que el
# Lector tiene guardado. Lo segundo se lee por la query pública del Lector y no
# importando su servicio: el shell ya junta módulos así en la portada, y un módulo
# no importa a otro (ADR 003). Sin el Lector en el registro, el desplegable no se
# pinta y el tutor sigue con el cuadro de texto (S3, S7).
#
# El POST no redirige, al revés que en Papers y en el Lector: el resumen no se
# guarda en ninguna parte (S9), así que una redirección se lo llevaría por delante.
# Recargar la página vuelve a pedir la pasada, y eso es honesto: cada pasada es
# explícita y cuesta lo suyo (S10).


def _documentos_lector() -> list[dict]:
    """Lo que el Lector tiene guardado, para resumirlo sin copiar y pegar.

    La lista la da el módulo; acá no se ordena ni se recorta. Sin el Lector en el
    registro es una lista vacía y no un error: el tutor no depende de él.
    """
    lector = _modulo("lector")
    if lector is None:
        return []
    return lector.queries()["documentos"]()


def _texto_del_lector(documento_id: int) -> tuple[str, str]:
    """El texto de un documento del Lector y de dónde sale.

    Los párrafos se unen con una línea en blanco, que es la misma frontera que el
    tutor usa para separar párrafos: así el texto que se manda se lee igual que el
    que se guardó. Levanta `ErrorLector` si el documento no está o no tiene texto,
    y quien llama lo convierte en el motivo de la pantalla.
    """
    lector = _modulo("lector")
    if lector is None:
        raise lectura.ErrorLector(
            "El Lector no está disponible: no hay documento que resumir"
        )
    documento = lector.queries()["documento"](documento_id)
    titulo = documento["titulo"] or "Sin título"
    texto = "\n\n".join(
        parrafo for parrafo in documento["parrafos"] if parrafo.strip()
    )
    if not texto.strip():
        raise lectura.ErrorLector(f"«{titulo}» no tiene texto que resumir")
    return texto, f"Lector · {titulo}"


def _datos_tutor(tutor, *, resumen: dict | None = None, texto: str = "") -> dict:
    """Lo que pinta la pantalla: el estado del modelo, el resumen y las fuentes.

    `estado` se consulta en cada render y hace el chequeo de salud de los locales
    (ADR 007 §3): es la única forma de que la pantalla diga «el modelo no está
    levantado» antes de que el usuario pida nada (S6). Cuesta como mucho el plazo
    del chequeo, y sin modelo no hay pantalla que valga la pena pintar sin él.

    `texto` vuelve al cuadro de texto para que un fallo no se lleve lo que el
    usuario pegó: perder lo escrito por un modelo apagado sería el peor de los
    fallos posibles.
    """
    return {
        "estado": tutor.queries()["estado"](),
        "resumen": resumen,
        "texto": texto,
        "documentos": _documentos_lector(),
    }


def _pantalla_tutor(request: Request, datos: dict):
    """La pantalla del tutor, con el estado que se haya podido derivar."""
    return plantillas.TemplateResponse(
        request, "tutor.html", _contexto(request, activo="tutor", datos=datos)
    )


@app.get("/modulo/tutor", response_class=HTMLResponse)
def vista_tutor(request: Request):
    """El tutor: el estado del modelo, el cuadro de texto y lo que hay en el Lector.

    Sin módulo, el estado vacío del shell con 200, como las demás pantallas
    (ADR 003, regla 1; S7).
    """
    tutor = _modulo("tutor")
    if tutor is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )
    return _pantalla_tutor(request, _datos_tutor(tutor))


@app.post("/modulo/tutor/resumir")
async def resumir_tutor(request: Request):
    """Una pasada sobre el texto y la explicación por partes, en la misma pantalla.

    El texto llega de uno de los dos formularios: `texto` (lo que el usuario pegó)
    o `documento` (un id del Lector). Son formularios distintos, así que nunca
    llegan los dos y no hay precedencia que adivinar.

    No redirige: el resumen no se guarda (S9) y una redirección se lo llevaría.
    Un documento que no existe, un texto vacío o un modelo caído vuelven como
    motivo en la misma pantalla, con el texto intacto (S6).
    """
    tutor = _modulo("tutor")
    if tutor is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )

    campos = _formulario(await request.body())
    pegado = campos.get("texto", "")
    documento = campos.get("documento", "").strip()

    if pegado.strip():
        texto, fuente = pegado, "Texto pegado"
    elif documento:
        try:
            texto, fuente = _texto_del_lector(_entero(documento, "documento"))
        except lectura.ErrorLector as error:
            # El motivo vuelve con la forma del comando para que la plantilla no
            # tenga dos maneras de pintar un fallo.
            return _pantalla_tutor(
                request, _datos_tutor(tutor, resumen=tutoria.fallo(str(error)))
            )
        # Lo que vino del Lector no se copia al cuadro de texto: el cuadro es de
        # lo que el usuario escribe, y duplicarlo lo haría parecer suyo.
        pegado = ""
    else:
        texto, fuente = "", ""

    resumen = tutor.commands()["resumir"](texto, fuente=fuente)
    return _pantalla_tutor(
        request, _datos_tutor(tutor, resumen=resumen, texto=pegado)
    )


# --- Análisis: el informe, su coste y sus dos auditorías ----------------------
#
# T8. La pantalla lee las dos queries del módulo y no calcula nada: los textos ya
# vienen renderizados en español y el coste ya viene medido (S3). Lo que se deriva
# acá es sólo lo que la plantilla necesita para pintar sin lógica: el título de
# cada sección, qué etapas fallaron y qué líneas de la auditoría no tienen
# respaldo.
#
# El orden es el del análisis: los cuatro analistas, el debate y —justo después—
# las dos auditorías, que son la razón del módulo (L10). Enterrarlas al pie sería
# desperdiciar lo único que este módulo hace y TradingAgents no.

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
# El consejo sobre la cartera va entre el debate y las auditorías: es lo último
# que se produce y lo único que puede llevar datos `private` (L13). No se pinta
# si el usuario no pidió la cartera, porque una tarjeta vacía se leería como «el
# modelo no tenía nada que decir».
SECCION_CONSEJO = ("consejo", "El consejo sobre tu cartera")

# «1 sin respaldo» y no «0 sin respaldo»: la marca es para lo que no tiene
# respaldo, no para lo que sí. Se lee el mismo número que lee el usuario; no se
# recalcula nada.
_SIN_RESPALDO = re.compile(r"\b[1-9]\d* sin respaldo\b")


def _modulo_trading():
    """El módulo Análisis, o None: el shell no lo conoce de antemano."""
    return _modulo("trading")


def _fallos(error: str) -> set[str]:
    """Las etapas que fallaron, leídas del error del informe.

    El servicio junta los motivos como «etapa: motivo» separados por «; », así
    que la etapa que falló se puede nombrar sin adivinar: se parte por «; » y se
    mira lo que hay antes de los dos puntos. Un motivo que llevara «; » deja un
    trozo de más, que no coincide con ninguna sección y se ignora: el fallo ya
    quedó marcado por el primer trozo.
    """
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
    """Una sección lista para pintar: su título, sus líneas y si falló.

    El texto llega ya formateado por el servicio; se parte en líneas porque cada
    una es un párrafo y el informe se lee de arriba abajo.
    """
    texto = str(secciones.get(clave) or "")
    return {
        "clave": clave,
        "titulo": titulo,
        "lineas": [linea for linea in texto.splitlines() if linea.strip()],
        "fallo": clave in fallos,
    }


def _lineas_auditoria(texto: str) -> tuple[str, list[dict]]:
    """La cabecera de una auditoría y una línea por texto auditado.

    El servicio ya decidió qué está respaldado y lo escribió con su número; acá
    sólo se separa lo que la pantalla pinta distinto —la cabecera del recuento y
    el veredicto de cada texto del debate— para que lo que no tiene respaldo
    lleve el borde de aviso. La cifra se lee del propio texto: no se recalcula.
    """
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


def _datos_trading(informe_id: int | None = None) -> dict:
    """Lo que pinta la pantalla: el informe en curso y la lista de los guardados.

    Todo lo deriva el servicio; acá sólo se recorta a lo que la plantilla pinta.
    Un id que no existe no levanta: el módulo devuelve la forma con `error` y sin
    secciones, y eso es un mensaje en la pantalla, nunca un 500.
    """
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
        # El consejo de la cartera entera no sale de acá: lo arma
        # `_datos_consejo()` y `_datos_analisis()` lo superpone cuando la pantalla
        # principal pinta las dos cosas. Acá van en su forma vacía para que la
        # plantilla nunca lea un indefinido.
        "corrida": None,
        "redes": {},
    }
    modulo = _modulo_trading()
    if modulo is None:
        return datos

    consultas = modulo.queries()
    # El total de tokens lo suma el shell y no la plantilla: una cuenta en Jinja
    # es una cuenta que nadie prueba.
    datos["informes"] = [
        {**informe, "tokens": informe["tokens_entrada"] + informe["tokens_salida"]}
        for informe in consultas["informes"]()
    ]
    if informe_id is None:
        return datos

    informe = consultas["informe"](informe_id)
    secciones = informe.get("secciones") or {}
    if not secciones:
        # No existe: el mensaje del servicio es el que se pinta, y la pantalla
        # sigue con el formulario y la lista de los que sí existen.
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
        # La insignia lee el informe, no el texto: `escalado` es lo que quedó
        # guardado cuando el pedido salió del equipo, y es lo que hay que decir.
        consejo["escalado"] = bool(informe.get("escalado"))
        datos["consejo"] = consejo
    datos["auditorias"] = []
    for clave, titulo in SECCIONES_AUDITORIA:
        cabecera, lineas = _lineas_auditoria(str(secciones.get(clave) or ""))
        datos["auditorias"].append(
            {"clave": clave, "titulo": titulo, "cabecera": cabecera,
             "lineas": lineas}
        )
    return datos


def _pantalla_trading(request: Request, datos: dict):
    """La pantalla del Análisis, con el estado que se haya podido derivar."""
    return plantillas.TemplateResponse(
        request, "trading.html", _contexto(request, activo="trading", datos=datos)
    )


def _datos_consejo() -> dict:
    """Lo que pinta la pantalla del consejo por posición.

    **Lee la última corrida guardada y no corre nada.** Mirar no cuesta dinero;
    correr cuesta llamadas al modelo, y por eso correr es un POST. Sin corridas
    `corrida` queda en `None` y la pantalla ofrece correrla, que es lo único que
    se puede hacer con una base que todavía no tiene consejo.

    `redes` lo deriva el módulo con la regla del análisis: la pantalla no decide
    qué clase pide lectura de redes, sólo la muestra.

    `posiciones` es la lista de «lo que tengo» (S2) y `hoy` el aviso de la
    corrida del día (S4). Los dos se derivan acá porque los dos necesitan la
    fecha o la cartera de hoy, y la plantilla no sabe de ninguna de las dos.
    """
    datos = {
        "modo": "consejo", "corrida": None, "redes": {}, "error": "",
        "composicion": [], "bloques": [], "sin_analizar": [],
        "posiciones": [], "hoy": {"es_de_hoy": False, "hora": ""},
    }
    modulo = _modulo_trading()
    if modulo is None:
        return datos
    leido = modulo.queries()["consejo"]() or {}
    corrida = leido.get("consejo") or {}
    datos["redes"] = leido.get("redes") or {}
    datos["composicion"] = leido.get("composicion") or []
    datos["error"] = str(corrida.get("error") or "")
    if corrida.get("id") is not None:
        datos["corrida"] = corrida
        datos["bloques"], datos["sin_analizar"] = _agrupar_consejo(
            corrida.get("posiciones") or []
        )
        datos["posiciones"] = _posiciones_en_cartera(
            corrida.get("posiciones") or [], leido.get("en_cartera")
        )
        datos["hoy"] = _corrida_de_hoy(corrida.get("creado"))
    return datos


def _posiciones_en_cartera(posiciones: list, en_cartera: object) -> list:
    """Las posiciones de la corrida que el usuario todavía tiene (S2).

    La corrida es una foto del día que se corrió, y es de donde sale el
    veredicto; la cartera de hoy la lee el módulo para la composición. La lista
    de «lo que tengo» es lo que está en las dos: una posición vendida después de
    la corrida no se sigue mostrando como propia, y una comprada después no
    entra con un veredicto que no tiene. No se inventa ninguna fila.

    Si la cartera no se pudo leer, el módulo devuelve `None` y no se recorta
    nada: la corrida es lo único que consta, y esconderla entera por una lectura
    que falló sería perder lo que sí se sabe.
    """
    if en_cartera is None:
        return list(posiciones)
    vivas = {str(nombre) for nombre in en_cartera}
    return [
        p for p in posiciones if str(p.get("instrumento") or "") in vivas
    ]


def _corrida_de_hoy(creado: object) -> dict:
    """Si la última corrida es de hoy, y a qué hora, en hora del equipo (S4).

    El `creado` se guarda en UTC con su zona. Compararlo con la fecha del equipo
    sin convertir diría «ayer» de una corrida de las 00:30 y «hoy» de una de las
    23:30 del día anterior. La conversión se hace acá y no en la plantilla: Jinja
    no sabe de zonas horarias. Un `creado` que no se puede leer no es de hoy.
    """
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


# El orden de los bloques es el de la decisión: primero lo que se vende, después
# lo que se compra, y al final lo que se queda quieto. Es el orden en que alguien
# quiere leer un consejo, no el alfabético.
ORDEN_VEREDICTOS = ("vender", "comprar", "mantener")


def _agrupar_consejo(posiciones: list) -> tuple[list, list]:
    """Los veredictos en sus tres bloques, y lo no analizado agrupado por motivo.

    **El veredicto es la sección.** Con 32 filas planas las tres palabras se leen
    igual y hay que leerlas una por una; en bloques, la sección ya dice qué hacer
    y la fila sólo dice a quién.

    **Lo que no se pudo analizar se agrupa por motivo, no por posición.** Trece
    fondos con el mismo «serie insuficiente» son una línea con un trece, no trece
    filas idénticas que hay que saltear una por una.
    """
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
        # La primera frase es la etiqueta del grupo y **agrupa**: «0 de 20» y
        # «15 de 20» son dos motivos distintos y no se pueden fundir. El resto es
        # la explicación larga, que se repite igual en las trece y no aporta en
        # una cabecera.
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


def _datos_analisis() -> dict:
    """La pantalla principal del módulo: el consejo primero y el instrumento debajo.

    **El consejo de la cartera es lo que se viene a leer, así que es lo primero y
    no un enlace a otra URL.** El usuario lo pidió con estas palabras: «falta el
    poder analizar mi cartera facilmente del tiron, y debería de ser opcion
    principal, no un enlace». La pantalla se arma con las dos formas que ya
    existían —la del informe y la del consejo— sin inventar datos: lo que la
    plantilla pinta en el consejo es exactamente lo que pinta `_datos_consejo()`.

    **El formulario de un instrumento no se va.** Sigue en la misma pantalla, con
    su lista de informes, porque el usuario sigue queriendo analizar un ticker;
    lo que cambia es quién manda en la página.

    El modo es `"analisis"`, distinto de `"consejo"` y de `"informe"`: la
    plantilla necesita saber que tiene que pintar las dos cosas, y sobrecargar
    uno de los dos modos que ya existen haría que la misma clave dijera dos cosas
    según por dónde se entró.
    """
    datos = _datos_trading()
    consejo = _datos_consejo()
    datos.update({
        clave: consejo[clave]
        for clave in ("corrida", "redes", "composicion", "bloques",
                      "sin_analizar", "posiciones", "hoy")
    })
    datos["modo"] = "analisis"
    # El error del consejo se dice en la misma tarjeta que el del informe: la
    # pantalla tiene una sola forma de decir «no se pudo», y no se duplica.
    if not datos["error"]:
        datos["error"] = consejo["error"]
    return datos


def _pantalla_consejo(request: Request, datos: dict):
    """La pantalla del consejo por posición, con lo que se haya podido leer."""
    return plantillas.TemplateResponse(
        request, "trading.html", _contexto(request, activo="trading", datos=datos)
    )


@app.get("/modulo/trading/consejo")
def vista_consejo():
    """La URL vieja del consejo, que ahora vive en la pantalla principal (A13).

    **Redirige con 302 y no se queda con el contenido.** El consejo es lo primero
    de `/modulo/trading`, así que esta dirección ya no dice nada que la otra no
    diga; mantenerla con una copia serían dos pantallas que hay que arreglar dos
    veces. No se rompe la URL porque el usuario la tiene marcada: se redirige.

    **302 y no 301.** Un 301 lo cachean el navegador y los intermediarios para
    siempre, y esta decisión —dónde vive el consejo— es de la pantalla, no del
    protocolo: si mañana el consejo vuelve a tener su propia dirección, un 301
    dejaría a los navegadores yendo al sitio viejo sin poder preguntar.

    No lee nada y no corre nada: el GET de la pantalla principal es el que lee la
    última corrida guardada, y correr sigue siendo el POST.
    """
    return RedirectResponse("/modulo/trading", status_code=302)


@app.post("/modulo/trading/consejo")
def correr_consejo(request: Request):
    """Corre el consejo de la cartera y redirige con 303 a la corrida guardada.

    Redirige porque la corrida no es idempotente y cuesta: dos POST son dos
    corridas —igual que dos análisis son dos informes—, así que un refresco del
    navegador sobre el POST no puede crear una segunda por accidente. Un fallo
    —una cartera que no se pudo leer, un guardado que no entra— no redirige: se
    dice en la pantalla y la corrida anterior sigue siendo la última.
    """
    if _modulo_trading() is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )
    resultado = _modulo_trading().commands()["consejo"]()
    if not resultado.get("ok"):
        datos = _datos_consejo()
        datos["error"] = resultado.get("error") or "No se pudo correr el consejo"
        return _pantalla_consejo(request, datos)
    return RedirectResponse("/modulo/trading/consejo", status_code=303)


@app.get("/modulo/trading", response_class=HTMLResponse)
def vista_trading(request: Request, informe: str = ""):
    """El consejo de la cartera y, debajo, el formulario; el informe si lo hay.

    Sin `?informe=N` la pantalla abre con el consejo de la cartera ya pintado y
    el formulario de un instrumento debajo (A13). Con `?informe=N` se pinta el
    informe y nada más: ese parámetro sigue siendo el único estado de la vista
    del informe, no se guarda en ninguna parte, así que abrir dos informes en dos
    pestañas no se pisa. Un id que no es un número o que no existe se dice en la
    pantalla, no se convierte en 500.

    Un GET no corre nada: la corrida del consejo cuesta llamadas al modelo y la
    escribe el POST, igual que el análisis.
    """
    if _modulo_trading() is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )
    if not informe.strip():
        return _pantalla_trading(request, _datos_analisis())
    try:
        datos = _datos_trading(_entero(informe, "informe"))
    except lectura.ErrorLector as error:
        datos = _datos_trading()
        datos["error"] = str(error)
    return _pantalla_trading(request, datos)


@app.post("/modulo/trading/analizar")
async def analizar_trading(request: Request):
    """Corre el análisis y redirige al informe nuevo con 303.

    Redirige porque `analizar` no es idempotente y cuesta dinero: un refresco del
    navegador sobre el POST volvería a llamar al modelo y a pagar otra corrida,
    que además tarda alrededor de un minuto. Un fallo —un ticker vacío, un
    guardado que no entra— no redirige a ningún informe: se dice en la pantalla y
    el usuario no pierde lo que escribió.
    """
    if _modulo_trading() is None:
        return plantillas.TemplateResponse(
            request, "vacio.html", _contexto(request, activo="")
        )

    campos = _formulario(await request.body())
    ticker = campos.get("ticker", "").strip()
    # Dos decisiones y en este orden: incluir la posición y, sólo con ella dentro,
    # dejar que salga del equipo. `escalar` sin `incluir_cartera` se descarta acá,
    # en el servidor: la casilla apagada por CSS es la señal visual, no el guard.
    incluir_cartera = _marcado(campos, "incluir_cartera")
    escalar = incluir_cartera and _marcado(campos, "escalar")
    resultado = _modulo_trading().commands()["analizar"](
        ticker, incluir_cartera=incluir_cartera, escalar=escalar
    )
    if not resultado.get("ok"):
        datos = _datos_trading()
        datos["error"] = resultado.get("error") or "No se pudo completar el análisis"
        datos["ticker"] = ticker
        return _pantalla_trading(request, datos)
    return RedirectResponse(
        f"/modulo/trading?informe={resultado['id']}", status_code=303
    )


@app.get("/api/bandeja")
def api_bandeja():
    """La bandeja en JSON, con la forma de siempre.

    `libros` y `enlaces` son listas de texto y lo siguen siendo: la pantalla usa
    la versión con origen de cada línea, pero cambiar el contrato de un endpoint
    que ya existía no lo pidió nadie. Lo que se añade —`origen`, `en_vault`— va
    en `notas`, que ya era una lista de objetos.
    """
    captura = next((m for m in modulos if m.nombre == "captura"), None)
    if captura is None:
        return {"error": "módulo no disponible"}
    datos = captura.queries()["bandeja"]()
    return {
        **datos,
        "libros": [linea["texto"] for linea in datos.get("libros") or []],
        "enlaces": [linea["texto"] for linea in datos.get("enlaces") or []],
    }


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
