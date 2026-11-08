"""VictorIA · shell del dashboard.

Arranque:
    uvicorn app:app --reload --port 8000

El shell no conoce ningún módulo por su nombre: los recorre desde el registro.
Si un módulo falta, el dashboard sigue funcionando (ADR 003, regla 1).
"""

from __future__ import annotations

import calendar
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable

from fastapi import Body, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from core import config as cfg
from core import db
from core import router as rt
from core.money import ErrorDinero, formatear, repartir_igual
from modules.designer import service as dsp
from modules.finance import service as fin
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

app = FastAPI(title="VictorIA", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=UI / "static"), name="static")
plantillas = Jinja2Templates(directory=str(UI / "templates"))


def _dinero(centimos: int, moneda: str = "EUR") -> str:
    """Filtro de plantilla: unidades menores a texto, sin cuentas en el HTML.

    La aritmética de dinero vive en `core/money.py`, no en Jinja: la plantilla
    recibe el entero ya derivado y sólo lo muestra.
    """
    return formatear(centimos, moneda)


plantillas.env.filters["dinero"] = _dinero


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


def _datos_portada() -> dict:
    """Los cuatro bloques de la portada, ya recortados a lo que se pinta.

    Todas las claves pueden venir vacías: la plantilla tiene un estado vacío por
    bloque y no pinta un `None` en ninguno.
    """
    return {
        "ahora": _ahora(),
        "clima": _portada_clima(),
        "cartera": _portada_cartera(),
        "notas": _portada_notas(),
        "pendientes": _portada_pendientes(),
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
    return plantillas.TemplateResponse(
        request, "portada.html",
        _contexto(request, activo="portada", datos=_datos_portada()),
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
