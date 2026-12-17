"""Módulo Cartera: posiciones derivadas de operaciones.

Clasificación `private`: las posiciones son datos financieros del usuario. No
salen del equipo (regla dura 1).

No necesita LLM: sumar cantidades no requiere modelo (regla dura 7).

No depende de `gestor-inversion-v2`, que está roto. Aplica sus reglas
monetarias, que sí estaban bien resueltas.
"""

from __future__ import annotations
from pathlib import Path

import os
import sys
import threading
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, localcontext
from typing import Callable

from core.module import ModuloBase

from . import fondos as gestora
from . import mosaico
from . import precios as fuente
from . import service

# El BCE publica los tipos una vez al día: guardarlos 24 h no envejece el dato.
TTL_TIPOS = timedelta(hours=24)

# --- El refresco automático de precios al abrir Cartera ----------------------
#
# El usuario lo pidió así: «Si no cuesta nada de dinero, solos cada vez que se
# abra». Las tres fuentes son gratuitas y sin clave —Yahoo, quefondos, BCE—, así
# que no cuesta dinero. Lo que sí cuesta es tiempo y una salida a la red, y por
# eso el refresco corre en un hilo aparte: la petición espera un presupuesto
# corto y, si la descarga no entra en él, pinta lo que hay y el hilo sigue. La
# pantalla no se cuelga esperando a la red.
#
# El intervalo cuenta **intentos** y no aciertos: con la red caída la pantalla
# no reintenta en cada visita, y el aviso de antigüedad sigue diciendo la verdad
# mientras tanto.
CERROJO_REFRESCO = threading.Lock()
INTERVALO_REFRESCO = timedelta(minutes=30)
PRESUPUESTO_REFRESCO = 2.5
_ultimo_refresco: datetime | None = None


def _refresco_activo() -> bool:
    """Si el refresco automático está encendido.

    Se apaga con `VICTORIA_REFRESCO_PRECIOS=0`, y la suite lo apaga en los
    módulos que siembran tickers: una prueba no puede salir a la red.
    """
    return os.environ.get("VICTORIA_REFRESCO_PRECIOS", "1").strip().lower() not in (
        "0", "no", "false", "off",
    )

# Un precio de hace tres días ya no es un precio: es un recuerdo. El umbral
# cubre el fin de semana largo —un cierre del viernes leído el lunes tiene tres
# días y sigue siendo el último dato que existe— y a partir de ahí la cifra es
# de un mercado que ya se movió. La cartera se mira para decidir, así que desde
# el umbral la edad se pinta como aviso y no como nota al pie.
UMBRAL_DIAS_PRECIO = 3

# La clase de la pieza que reúne las posiciones de menos del 2 % del mosaico
# (`mosaico.agrupar_menores`). No es una clase de instrumento: no está en
# `NOMBRES_CLASE` ni se ofrece como botón de filtro, así que la pieza se ve
# siempre —esconderla dejaría su peso sin ninguna pieza que lo midiera—.
CLASE_GRUPO = "otros"

# Las clases que esta pantalla enseña: el mercado. Los fondos, el efectivo y lo
# gestionado siguen en la base y en su propia lectura, pero no en Cartera
# (`odd/tasks/ajustes-20-11.md`, S4).
CLASES_DE_CARTERA = ("accion", "materia")


def _variacion(pct) -> dict:
    """La variación ya resuelta: texto con signo, palabra y estado.

    La plantilla no calcula ni compara nada: recibe el signo decidido. La palabra
    —«arriba», «abajo»— viaja con el número porque el sentido no puede depender
    sólo del color (WCAG 1.4.1), y el estado es lo que elige la marca.

    Sin variación devuelve el texto vacío: la pantalla no pinta un 0 % donde no
    hay dato.
    """
    if pct is None:
        return {"texto": "", "palabra": "", "estado": ""}
    if pct > 0:
        estado, palabra = "sube", "arriba"
    elif pct < 0:
        estado, palabra = "baja", "abajo"
    else:
        estado, palabra = "igual", "en el coste"
    # El signo se pone acá y no con un formato de `float`: el `Decimal` ya viene
    # redondeado a la décima por el servicio.
    signo = "+" if pct > 0 else ""
    return {"texto": f"{signo}{pct}", "palabra": palabra, "estado": estado}


def _etiqueta(instrumento: str, info: dict | None) -> tuple[str, str]:
    """El nombre que se pinta y el código que lo acompaña.

    El nombre es lo que se lee; el código —el ticker o, en un fondo, su ISIN— va
    debajo como contexto. Cuando no hay nombre guardado se pinta el código, que
    es lo único que se sabe, y entonces no se repite en el pie: la misma cadena
    dos veces en la misma fila no informa de nada. Un nombre inventado sería
    peor que el código, así que aquí no se adivina ninguno.
    """
    info = info or {}
    nombre = str(info.get("nombre") or "").strip() or instrumento
    codigo = str(info.get("ticker") or "").strip() or instrumento
    return nombre, ("" if codigo == nombre else codigo)


def _texto_variacion(valor) -> str:
    """La variación de hoy en texto, con coma decimal y signo.

    Sin dato es un guion largo, no un cero: un precio suelto no dice hacia dónde
    va, y un 0 % afirmaría un día plano.
    """
    if valor is None:
        return "—"
    numero = float(valor)
    signo = "+" if numero > 0 else ("\u2212" if numero < 0 else "")
    return f"{signo}{abs(numero):.1f}".replace(".", ",") + " %"


def _clase_variacion(valor) -> str:
    """`up`, `dn` o `eq`: el color del borde de la pieza y de la cifra."""
    if valor is None or float(valor) == 0:
        return "eq"
    return "up" if float(valor) > 0 else "dn"


def _grupo_otros(menores: list[str], filas: dict, variaciones: dict) -> dict | None:
    """La pieza que reúne las posiciones que no caben en su rectángulo.

    Su peso y su importe son la **suma** de los que agrupa: el área tiene que
    seguir midiendo lo que pesan entre todas. La variación es la de esas
    posiciones ponderada por su peso —una media simple daría lo mismo a una de
    1,9 % que a una de 0,1 %—, y sin ninguna variación conocida se queda en el
    guion de siempre en vez de inventar un número.

    Lleva `nombre` —«Otros (N)», que dice cuántas agrupó— y `codigo` vacío: no
    hay un código que la identifique, y el enlace de la pieza va a la tabla de
    posiciones, que es donde se lee qué hay dentro.

    Sin menores devuelve `None`: no hay grupo que pintar.
    """
    if not menores:
        return None
    agrupadas = [filas[clave] for clave in menores]
    peso = sum((f.peso for f in agrupadas), Decimal("0"))
    valor = sum((f.valor_eur for f in agrupadas), Decimal("0"))
    conocidas = [
        (variaciones[f.instrumento], f.peso)
        for f in agrupadas
        if variaciones.get(f.instrumento) is not None
    ]
    variacion = None
    if conocidas:
        con_peso = sum((p for _, p in conocidas), Decimal("0"))
        if con_peso > 0:
            variacion = service.redondear(
                sum((v * p for v, p in conocidas), Decimal("0")) / con_peso,
                service.DECIMAS,
            )
    return {
        # La plantilla pide `peso` y `valor_eur` a la fila de la pieza; el grupo
        # no tiene fila propia, así que lleva la suya sumada.
        "fila": {"peso": peso, "valor_eur": valor},
        "nombre": f"Otros ({len(menores)})",
        "codigo": "",
        "clase": CLASE_GRUPO,
        "variacion": variacion,
        "grupo": True,
    }


def _reparto_texto(reparto) -> dict:
    """El reparto por clase, ya en texto y sin aritmética pendiente."""
    return {
        "clases": [
            {
                "clase": f.clase,
                "nombre": f.nombre,
                "serie": f.serie,
                "valor_eur": str(f.valor_eur),
                "peso": str(f.peso),
                "ancho": str(f.ancho),
            }
            for f in reparto.clases
        ],
        "total_eur": str(reparto.total_eur),
        # El nombre de la clase escondida, para que el pie pueda decir cuál es y
        # ofrecer la vuelta. Vacío cuando se ven todas.
        "oculta": service.nombre_clase(reparto.ocultas[0]) if reparto.ocultas else "",
        "sin_precio": reparto.sin_precio,
        "sin_divisa": reparto.sin_divisa,
    }


def _con_sugerencia(mensaje: str, ticker: str, conocidos: list[str]) -> str:
    """Añade al error los tickers parecidos que sí funcionan en esta cartera."""
    alternativas = service.sugerencias_ticker(ticker, conocidos)
    if not alternativas:
        return mensaje
    return f"{mensaje} — ¿quisiste decir {', '.join(alternativas)}?"


def _fecha_de_sello(sello: str) -> date | None:
    """La fecha de un sello de SQLite (`YYYY-MM-DD HH:MM:SS`, en UTC).

    Lo que no se entiende devuelve `None`: no se inventa un día. Un precio con
    un sello ilegible se dice como tal en la pantalla, no se da por de hoy.
    """
    texto = (sello or "").strip()
    if not texto:
        return None
    try:
        return datetime.fromisoformat(texto.replace(" ", "T")).date()
    except ValueError:
        return None


def _fechas_de_precio(conn) -> dict[str, str]:
    """De cuándo es cada precio guardado, según `markets_precio.actualizado`.

    El precio **sí** trae la fecha en la que se buscó: la escribe
    `service.guardar_precio` con `datetime('now')`, que en SQLite es UTC. Se lee
    de ahí y no del histórico de cierres, que es otra cosa: el cierre lo publica
    la fuente y puede ser de otro día que el de la consulta.

    La consulta vive acá y no en el servicio porque `service.precios` devuelve
    sólo el importe, y esta pantalla necesita además el sello; el esquema no se
    toca.
    """
    return {
        fila["instrumento"]: fila["actualizado"]
        for fila in conn.execute("SELECT instrumento, actualizado FROM markets_precio")
    }


def _edad_precios(fechas: dict[str, str], instrumentos: list[str],
                  refrescables: set[str] | None = None) -> dict:
    """La edad de los precios de la cartera, ya resuelta en una frase.

    La edad es la del precio **más viejo** del grupo que se mide: una cartera no
    está más fresca que su dato más viejo, y decir la del más nuevo afirmaría
    una frescura que el total no tiene. Se mide contra la fecha UTC, la misma en
    la que se sella el precio; compararla con la fecha local diría «de ayer» a un
    precio de hace un rato en cuanto la zona horaria va por delante de UTC.

    **Qué se mide: lo que el refresco puede tocar.** Un instrumento sin ticker no
    se puede refrescar —su precio es manual—, así que su edad no es un fallo del
    refresco y no puede disparar el aviso. Sin esto, una cartera con 16 fondos por
    ISIN y 16 acciones al día firmaba «Precios de hace 6 días» teniendo todo lo
    actualizable actualizado, que es justo lo que el usuario reportó. Los manuales
    se nombran aparte, con su fecha, y sin alarma. Si no hay ninguno refrescable,
    lo único que hay es lo manual y se mide eso: no hay nada mejor que decir.

    Cuatro estados, y ninguno inventa:
      - hay precios con fecha → «Precios de hoy» / «Precios de hace N días»;
      - hay precios sin fecha legible → lo dice y no se da por al día;
      - hay posiciones sin precio → nombra el hueco y da la fecha en vez de
        firmar «hoy», porque el total que se está mirando no las incluye;
      - hay precios manuales junto a los refrescables → se añaden al final con
        su fecha, sin convertir su edad en aviso.

    Sin posiciones no hay nada que envejezca y la frase va vacía: la pantalla
    no pinta un estado de precios en una cartera que todavía no tiene ninguno.
    """
    if not instrumentos:
        return {"texto": "", "dias": "", "fecha": "", "aviso": False}

    con_precio = [i for i in instrumentos if i in fechas]
    sin_precio = [i for i in instrumentos if i not in fechas]

    if not con_precio:
        return {
            "texto": "Sin precios guardados",
            "dias": "", "fecha": "", "aviso": True,
        }

    # Lo que el refresco puede tocar. Un instrumento sin ticker no se puede
    # refrescar: su precio es manual y su edad no es un fallo del refresco.
    refrescables = refrescables or set()
    automaticos = [i for i in con_precio if i in refrescables]
    manuales = [i for i in con_precio if i not in refrescables]
    medidos = automaticos or manuales

    hoy = datetime.now(timezone.utc).date()
    edades: dict[str, int] = {}
    dias_de: dict[str, date] = {}
    sin_fecha: list[str] = []
    for instrumento in medidos:
        fecha = _fecha_de_sello(fechas[instrumento])
        if fecha is None:
            sin_fecha.append(instrumento)
            continue
        dias_de[instrumento] = fecha
        # Un sello en el futuro es un reloj desajustado, no un precio más
        # fresco: se cuenta como de hoy y no como un día negativo.
        edades[instrumento] = max(0, (hoy - fecha).days)

    hueco = f" · sin precio: {', '.join(sin_precio)}" if sin_precio else ""

    if sin_fecha:
        # Con un precio sin fecha no se puede decir la edad de todos, así que no
        # se dice ninguna: se nombra lo que falta.
        return {
            "texto": f"Precios sin fecha registrada: {', '.join(sin_fecha)}{hueco}",
            "dias": "", "fecha": "", "aviso": True,
        }

    # El más viejo manda. El empate se rompe por nombre para que la frase no
    # cambie de una consulta a otra.
    viejo = max(edades, key=lambda i: (edades[i], i))
    dias = edades[viejo]
    fecha = dias_de[viejo].isoformat()

    if sin_precio:
        # Con una posición sin precio el total no está al día, así que la frase
        # da la fecha en vez de firmar «hoy»: la fecha es un dato, «hoy» sería
        # una promesa.
        texto = f"Precios del {fecha}{hueco}"
    elif dias == 0:
        texto = "Precios de hoy"
    elif dias == 1:
        texto = "Precios de hace 1 día"
    else:
        texto = f"Precios de hace {dias} días"

    # Los manuales, aparte y sin alarma: no están viejos por un fallo del
    # refresco, están viejos porque nadie los ha vuelto a escribir. Sólo se
    # nombran cuando hay otra cosa que sí se refresca; si son lo único que hay,
    # el texto de arriba ya los está midiendo.
    if automaticos and manuales:
        # Su fecha no sale de `dias_de`: ese diccionario sólo tiene lo que se
        # midió, y lo manual se mide aparte justamente para no contaminar la
        # edad.
        fechas_manual = [
            fecha for fecha in (_fecha_de_sello(fechas[i]) for i in manuales)
            if fecha is not None
        ]
        if fechas_manual:
            cuantos = len(fechas_manual)
            # Los dos plurales no se forman igual —«precios» pero «manuales»—, así
            # que se escriben enteros en vez de pegar una terminación a los dos.
            cuanto = "1 precio manual" if cuantos == 1 else f"{cuantos} precios manuales"
            texto += f" · {cuanto} del {min(fechas_manual).isoformat()}"

    return {
        "texto": texto,
        "dias": dias,
        "fecha": fecha,
        "aviso": dias >= UMBRAL_DIAS_PRECIO or bool(sin_precio),
    }


def _geometria_svg_evolucion(evo: dict) -> dict | None:
    """Calcula en el servidor las coordenadas del gráfico SVG de evolución.

    Sin JavaScript el SVG queda dibujado por completo; con menos de dos puntos
    devuelve ``None`` para no inventar ninguna curva.
    """
    puntos = evo.get("puntos") or []
    n = len(puntos)
    if n < 2:
        return None

    ancho = Decimal("820")
    alto = Decimal("240")
    izq = Decimal("66")
    der = Decimal("18")
    sup = Decimal("18")
    inf = Decimal("30")
    uso_w = ancho - izq - der
    uso_h = alto - sup - inf
    y_base = alto - inf

    valores = [Decimal(p["valor_eur"]) for p in puntos]
    v_min = min(valores)
    v_max = max(valores)
    rango = v_max - v_min
    with localcontext() as ctx:
        ctx.prec = 28
        margen = (
            max(Decimal("10"), v_max * Decimal("0.05"))
            if rango == 0
            else rango * Decimal("0.08")
        )
        y_min = max(Decimal("0"), v_min - margen)
        y_max = v_max + margen
        y_rango = y_max - y_min
        if y_rango <= 0:
            y_rango = Decimal("1")

        coords: list[tuple[Decimal, Decimal, str, str]] = []
        for idx, val in enumerate(valores):
            x = izq + Decimal(idx) * uso_w / Decimal(n - 1)
            y = sup + (y_max - val) * uso_h / y_rango
            x_s = f"{x:.1f}"
            y_s = f"{y:.1f}"
            coords.append((x, y, x_s, y_s))

    area_pts = " ".join(f"L {c[2]},{c[3]}" for c in coords[1:])
    area_path = (
        f"M {coords[0][2]},{coords[0][3]} {area_pts} "
        f"L {coords[-1][2]},{y_base:.1f} L {coords[0][2]},{y_base:.1f} Z"
    )

    def _paths_por_origen(es_real: bool) -> list[str]:
        rutas: list[str] = []
        actual: list[tuple[str, str]] = []
        for i in range(1, n):
            borde_real = (
                puntos[i - 1]["origen"] == "real"
                and puntos[i]["origen"] == "real"
            )
            if borde_real == es_real:
                if not actual:
                    actual.append((coords[i - 1][2], coords[i - 1][3]))
                actual.append((coords[i][2], coords[i][3]))
            elif actual:
                rutas.append(
                    "M " + " L ".join(f"{px},{py}" for px, py in actual)
                )
                actual = []
        if actual:
            rutas.append("M " + " L ".join(f"{px},{py}" for px, py in actual))
        return rutas

    rejilla = []
    for paso, val_ref in (
        (Decimal("0"), y_max),
        (Decimal("0.5"), (y_min + y_max) / Decimal("2")),
        (Decimal("1"), y_min),
    ):
        y_line = sup + paso * uso_h
        val_txt = str(service.redondear(val_ref, "1")) if val_ref >= 100 else str(service.a_centimos(val_ref))
        rejilla.append({
            "y": f"{y_line:.1f}",
            "etiqueta": f"{val_txt} €",
        })

    indices_x = [0, n - 1] if n == 2 else [0, n // 2, n - 1]
    etiquetas_x = [
        {
            "x": coords[idx][2],
            "fecha": puntos[idx]["fecha"],
            "alinear": "start" if idx == 0 else ("end" if idx == n - 1 else "middle"),
        }
        for idx in indices_x
    ]

    marcadores_hitos = []
    for idx, p in enumerate(puntos):
        if p.get("hito") in ("subida", "caida"):
            motor = p.get("motor") or {}
            motor_txt = f" · motor: {motor['nombre']}" if motor.get("nombre") else ""
            marcadores_hitos.append({
                "x": coords[idx][2],
                "y": coords[idx][3],
                "tipo": p["hito"],
                "fecha": p["fecha"],
                "valor_eur": p["valor_eur"],
                "retorno_dia_pct": p["retorno_dia_pct"],
                "titulo": (
                    f"{p['fecha']}: {p['retorno_dia_pct']} % · "
                    f"{p['valor_eur']} €{motor_txt}"
                ),
            })

    puntos_reales = [
        {
            "x": coords[idx][2],
            "y": coords[idx][3],
            "fecha": p["fecha"],
            "valor_eur": p["valor_eur"],
        }
        for idx, p in enumerate(puntos)
        if p.get("origen") == "real"
    ]

    return {
        "viewbox": "0 0 820 240",
        "area_path": area_path,
        "trazos_reconstruidos": _paths_por_origen(False),
        "trazos_reales": _paths_por_origen(True),
        "rejilla": rejilla,
        "etiquetas_x": etiquetas_x,
        "marcadores_hitos": marcadores_hitos,
        "puntos_reales": puntos_reales,
        "ultimo": {
            "x": coords[-1][2],
            "y": coords[-1][3],
            "origen": puntos[-1]["origen"],
            "fecha": puntos[-1]["fecha"],
            "valor_eur": puntos[-1]["valor_eur"],
        },
        "coords": [
            {"x": coords[idx][2], "y": coords[idx][3]}
            for idx in range(n)
        ],
    }


class Cartera(ModuloBase):
    def __init__(self, conn_provider: Callable[[], object]) -> None:
        super().__init__(
            nombre="cartera",
            titulo="Cartera",
            clasificacion="private",
            necesita_llm=False,
            tablas=service.TABLAS,
            prefijo_tablas="markets",
        )
        self._conn_provider = conn_provider

    def _con(self, fn):
        """El proveedor entrega un gestor de contexto, no una conexión suelta.

        Así el módulo no cierra una conexión que no creó: en la app cada llamada
        abre y cierra la suya; en los tests se comparte una en memoria.
        """
        with self._conn_provider() as conn:
            return fn(conn)

    def queries(self):
        return {
            "cartera": self.cartera,
            "operaciones": self.operaciones,
            "precios": self.precios,
            "mapeos": self.mapeos,
            "historial": self.historial,
            "evolucion": self.evolucion,
            "participaciones": self.participaciones,
        }

    def commands(self):
        return {
            "registrar": self.registrar,
            "guardar_precio": self.guardar_precio,
            "mapear": self.mapear,
            "actualizar": self.actualizar,
            "sembrar_fondo": self.sembrar_fondo,
            "actualizar_fondos": self.actualizar_fondos,
            "importar_valoraciones": self.importar_valoraciones,
        }

    def _evolucion_con(self, conn, *, solo_mercado: bool,
                       tipos: dict[str, Decimal], mapa: dict[str, dict]) -> dict:
        clases = CLASES_DE_CARTERA if solo_mercado else None
        evo = service.serie_evolucion(conn, clases=clases, tipos=tipos, mapa=mapa)
        evo["ambito"] = "mercado" if solo_mercado else "total"
        evo["svg"] = _geometria_svg_evolucion(evo)
        return evo

    def evolucion(self, solo_mercado: bool = True, refrescar: bool = False) -> dict:
        """Serie histórica de evolución, hitos y geometría SVG."""
        def _hacer(conn):
            mapa = service.mapeos(conn)
            tipos, _ = self._tipos(conn, refrescar)
            return self._evolucion_con(
                conn, solo_mercado=solo_mercado, tipos=tipos, mapa=mapa,
            )

        return self._con(_hacer)

    def _tipos(self, conn, refrescar: bool) -> tuple[dict[str, Decimal], str]:
        """Los tipos del BCE, de la caché o de la red, según `refrescar`.

        `refrescar=False` no sale a la red: sirve lo guardado aunque sea viejo.
        Es lo que usa la portada, que se abre todos los días y no puede quedarse
        esperando a un servidor que quizá no conteste. Devuelve también la fecha
        de los tipos, para que la pantalla pueda decir de cuándo son.

        Sin red y sin caché devuelve un diccionario vacío: quien sume decide, y
        nunca se asume 1:1 (ver `a_eur`).
        """
        guardados, obtenido = service.leer_tipos(conn)
        fecha = obtenido.date().isoformat() if obtenido else ""
        fresco = obtenido is not None and datetime.now(obtenido.tzinfo) - obtenido <= TTL_TIPOS

        if guardados and (fresco or not refrescar):
            return guardados, fecha
        if not refrescar:
            return guardados, fecha

        tipos = fuente.tipos_ecb()
        if tipos:
            service.guardar_tipos(conn, tipos)
            return tipos, date.today().isoformat()
        # Sin red se sigue con lo guardado: un tipo viejo es un dato, no una
        # invención. La pantalla dice de cuándo es.
        return guardados, fecha

    def cartera(self, refrescar: bool = True, solo_mercado: bool = True) -> dict:
        """La cartera de la pantalla, o el patrimonio entero para la portada.

        `solo_mercado` es la decisión del usuario (`ajustes-20-11.md`, S4): la
        pantalla de Cartera enseña acciones y materias, y su total es el de esas
        posiciones. La **portada** sigue leyendo el patrimonio completo con
        `solo_mercado=False`, porque si no los fondos y el efectivo —hoy el 79 %
        del total— desaparecerían de la app entera y el usuario dejaría de ver
        dónde está su dinero.
        """
        def _hacer(conn):
            # Cartera es la del **mercado**: acciones y materias primas. Los
            # fondos, el efectivo y lo gestionado no cotizan con precio de hoy y
            # el usuario los sacó de la vista (`odd/tasks/ajustes-20-11.md`, S4),
            # sabiendo que el total baja a lo que hay en el mercado. Se filtra
            # aquí, antes de valorar, para que el total, los pesos, la
            # composición, la tabla y el mosaico midan todos lo mismo: filtrar
            # después de repartir dejaría los porcentajes sobre un total que
            # incluye lo que no se pinta.
            completa = service.cartera(conn)
            if solo_mercado:
                c = service.Cartera(
                    posiciones=[
                        p
                        for p in completa.posiciones
                        if p.clase in CLASES_DE_CARTERA
                    ],
                    avisos=completa.avisos,
                )
            else:
                c = completa
            pr = service.precios(conn)
            mapa = service.mapeos(conn)
            # De cuándo es cada precio guardado. Se lee una vez y se resuelve
            # abajo en una frase: la plantilla no resta fechas.
            fechas = _fechas_de_precio(conn)
            # Los mismos tipos que valora el total: una sola salida a la red.
            tipos, tipos_el = self._tipos(conn, refrescar)
            reparto = service.composicion(c, pr, tipos, mapa)
            completo = service.reparto_por_clase(reparto)
            # Los importes viajan como texto ya redondeado con exponente explícito.
            # La plantilla no convierte a float para redondear: eso perdería la
            # precisión que el resto del módulo cuida (ver `redondear`).
            def _texto(valor, exponente: str) -> str:
                return str(service.redondear(valor, exponente)) if valor is not None else ""

            # El nombre que se lee y el código que lo acompaña, resueltos una vez
            # por instrumento: la plantilla pinta y no decide etiquetas.
            etiquetas = {
                p.instrumento: _etiqueta(p.instrumento, mapa.get(p.instrumento))
                for p in c.posiciones
            }

            # El mosaico de la dirección A: cada posición es una pieza y su área
            # es su peso. Se reparte acá y no en la plantilla porque el cálculo
            # tiene que ser determinista y estar probado (`mosaico.mosaico`), y
            # porque los pesos cambian con los precios: no se pueden escribir a
            # mano como en el tablero del encargo.
            # Lo gestionado no entra (S9). Su valor es declarado, no cotiza, así
            # que no tiene variación de hoy que enseñar: su pieza sería un bloque
            # de color plano sin dato dentro. Sigue en la tabla de posiciones y en
            # la composición por clase, que es donde se lee su peso y su importe.
            en_mosaico = [f for f in reparto.filas if f.clase in CLASES_DE_CARTERA]
            # Las posiciones que no caben en su propio rectángulo se funden en
            # una sola pieza antes del reparto (`mosaico.agrupar_menores`): por
            # debajo del 2 % no queda sitio para un nombre y una cifra, y once
            # tiras de color sin dato rompen la regla de que el color nunca es
            # la única señal. Se hace acá, en el servidor, y no en el script.
            agrupadas, menores = mosaico.agrupar_menores(
                [(f.instrumento, f.peso) for f in en_mosaico]
            )
            piezas = mosaico.mosaico(agrupadas)
            por_instrumento = {f.instrumento: f for f in en_mosaico}
            # La variación **de hoy**, del historial de precios: los dos últimos
            # cierres. Sin dos cierres no hay variación y la pieza sale sin color
            # de cambio, en vez de un 0 % que afirmaría un día plano.
            variaciones = {
                p.instrumento: service.variacion_del_dia(
                    service.historial_precios(conn, p.instrumento)
                )
                for p in c.posiciones
            }

            # Las clases que hay en el mosaico, con cuántas posiciones tiene cada
            # una: son los botones de filtro del tablero. Se cuentan sobre las
            # piezas y no sobre `reparto.clases` porque una clase sin peso —sin
            # precio— no puede filtrar nada. El grupo no se cuenta: no es una
            # clase de instrumento, así que no tiene botón y el filtro no puede
            # esconderlo —su peso se quedaría sin pieza que lo mida—.
            cuentas: dict[str, int] = {}
            for pieza in piezas:
                if pieza["clave"] == mosaico.CLAVE_GRUPO:
                    continue
                clase = por_instrumento[pieza["clave"]].clase
                cuentas[clase] = cuentas.get(clase, 0) + 1

            # Una entrada por pieza: las de siempre resuelven su fila y su
            # etiqueta por el instrumento; el grupo trae las suyas ya sumadas.
            # La plantilla pinta lo que recibe y no decide ninguna de las dos.
            grupo = _grupo_otros(menores, por_instrumento, variaciones)
            entradas = []
            for pieza in piezas:
                clave = pieza["clave"]
                if clave == mosaico.CLAVE_GRUPO:
                    extra = grupo
                else:
                    fila = por_instrumento[clave]
                    extra = {
                        "fila": fila,
                        "nombre": etiquetas[clave][0],
                        "codigo": etiquetas[clave][1],
                        "clase": fila.clase,
                        "variacion": variaciones.get(clave),
                        "grupo": False,
                    }
                entradas.append({
                    **pieza,
                    **extra,
                    "variacion_texto": _texto_variacion(extra["variacion"]),
                    "variacion_clase": _clase_variacion(extra["variacion"]),
                })

            return {
                "clases_mosaico": [
                    (clase, service.nombre_clase(clase), total)
                    for clase, total in cuentas.items()
                ],
                "mosaico": entradas,
                # `clase` es el código que vive en la base y `clase_nombre` el
                # nombre que se lee. Los dos viajan: la pantalla pinta el
                # nombre y no traduce, y el código sigue disponible para quien
                # lo necesite sin volver a consultar.
                "posiciones": [
                    {
                        "instrumento": p.instrumento,
                        "nombre": etiquetas[p.instrumento][0],
                        "codigo": etiquetas[p.instrumento][1],
                        "clase": p.clase,
                        "clase_nombre": service.nombre_clase(p.clase),
                        "cantidad": str(p.cantidad),
                        "coste": str(p.coste),
                        "coste_medio": str(p.coste_medio),
                        "precio": str(pr.get(p.instrumento)) if p.instrumento in pr else "",
                        "valor": str(p.valor(pr.get(p.instrumento)) or ""),
                        "moneda": p.moneda,
                        # Lo que se pinta, ya redondeado donde se decide la precisión.
                        "cantidad_texto": _texto(p.cantidad, "0.0001"),
                        "coste_medio_texto": _texto(p.coste_medio, "0.01"),
                        "valor_texto": _texto(p.valor(pr.get(p.instrumento)), "0.01"),
                        # Arriba o abajo de su coste medio, en %. Se recalcula en
                        # cada render con el precio guardado, así que «Actualizar
                        # precios» y recargar es todo lo que hace falta: no hay
                        # programador ni trabajo de fondo.
                        "variacion": _variacion(
                            service.variacion_sobre_coste(p, pr.get(p.instrumento))
                        ),
                    }
                    for p in c.posiciones
                ],
                "coste_total": str(c.coste_total_eur(tipos) or ""),
                "valor_total": str(c.valor_total(pr, tipos) or ""),
                "coste_total_texto": _texto(c.coste_total_eur(tipos), "0.01"),
                "valor_total_texto": _texto(c.valor_total(pr, tipos), "0.01"),
                # Cuánto tienen los precios, al lado del botón que los refresca.
                # La pantalla no busca precios sola —una fuente que no contesta
                # colgaría la cartera—, así que dice la edad y deja el arreglo
                # donde ya estaba.
                "precios_edad": _edad_precios(
                    fechas,
                    [p.instrumento for p in c.posiciones],
                    {
                        p.instrumento for p in c.posiciones
                        if str((mapa.get(p.instrumento) or {}).get("ticker") or "").strip()
                    },
                ),
                # De cuándo son los tipos con los que se convirtió a euros. Si no
                # son de hoy, la pantalla lo dice: el total es real, pero con el
                # cambio de otro día.
                "tipos_el": tipos_el,
                "tipos_viejos": bool(tipos_el) and tipos_el != date.today().isoformat(),
                "avisos": c.avisos,
                "composicion": {
                    "filas": [
                        {
                            "instrumento": f.instrumento,
                            "ticker": f.ticker,
                            "nombre": etiquetas[f.instrumento][0],
                            "codigo": etiquetas[f.instrumento][1],
                            "clase": f.clase,
                            "clase_nombre": service.nombre_clase(f.clase),
                            "valor_eur": str(f.valor_eur),
                            "peso": str(f.peso),
                            "ancho": str(f.ancho),
                            # La tarta: dónde empieza el trozo y qué paso de la
                            # rampa le toca. Los dos vienen resueltos para que
                            # la plantilla no reste ni numere.
                            "desde": str(f.desde),
                            "serie": f.serie,
                        }
                        for f in reparto.filas
                    ],
                    "total_eur": str(reparto.total_eur),
                    "sin_precio": reparto.sin_precio,
                    "sin_divisa": reparto.sin_divisa,
                },
                # El reparto por clase, ya resuelto. Las variantes son el mismo
                # reparto con una clase escondida, precalculadas porque la ruta
                # que leería `?sin=` vive en `app.py`, que este cambio no toca:
                # la pantalla elige la variante por su clave y no hace
                # aritmética de dinero.
                "reparto": {
                    "base": _reparto_texto(completo),
                    "variantes": {
                        f.clase: _reparto_texto(
                            service.reparto_por_clase(reparto, (f.clase,))
                        )
                        for f in completo.clases
                    },
                },
                # Cuántos instrumentos tienen ticker de verdad, y cuáles no: un
                # instrumento puede tener nombre y ningún ticker —un fondo, que
                # se valora por ISIN—, y contarlo como mapeado ofrecería pedir
                # un precio que no se puede pedir.
                "con_ticker": sum(
                    1 for info in mapa.values()
                    if str(info.get("ticker") or "").strip()
                ),
                "sin_ticker": [
                    {"instrumento": p.instrumento, "nombre": etiquetas[p.instrumento][0]}
                    for p in c.posiciones
                    if not str((mapa.get(p.instrumento) or {}).get("ticker") or "").strip()
                ],
                # Las referencias de mercado, para que el formulario de «Nueva
                # operación» las ofrezca al lado de lo que ya tenés: el usuario
                # pidió «que aparezcan también en vender o en comprar». No son
                # posiciones, así que no entran en `posiciones` ni en el total.
                "referencias": list(service.REFERENCIAS_DE_MERCADO),
                "evolucion": self._evolucion_con(
                    conn, solo_mercado=solo_mercado, tipos=tipos, mapa=mapa,
                ),
            }
        return self._con(_hacer)

    def operaciones(self) -> list[dict]:
        def _hacer(conn):
            return [
                {
                    "fecha": o.fecha, "instrumento": o.instrumento, "clase": o.clase,
                    "tipo": o.tipo, "cantidad": str(o.cantidad), "precio": str(o.precio),
                    "comisiones": str(o.comisiones), "moneda": o.moneda,
                }
                for o in service.operaciones(conn)
            ]
        return self._con(_hacer)

    def precios(self) -> dict:
        return self._con(lambda conn: {k: str(v) for k, v in service.precios(conn).items()})

    def registrar(self, datos: dict) -> dict:
        try:
            op = service.Operacion(
                fecha=str(datos.get("fecha", "")).strip(),
                instrumento=str(datos.get("instrumento", "")).strip(),
                clase=str(datos.get("clase", "")).strip(),
                tipo=str(datos.get("tipo", "")).strip(),
                cantidad=service.a_decimal(datos.get("cantidad", "0")),
                precio=service.a_decimal(datos.get("precio", "0")),
                comisiones=service.a_decimal(datos.get("comisiones", "0") or "0"),
                moneda=str(datos.get("moneda", "EUR")).strip() or "EUR",
            )
        except service.ErrorMonetario as exc:
            return {"ok": False, "error": str(exc)}

        try:
            nuevo = self._con(lambda conn: service.registrar(conn, op))
        except service.ErrorMonetario as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "nueva": nuevo, "clave": op.clave()}

    def participaciones(self) -> dict:
        return self._con(lambda conn: {k: str(v) for k, v in service.participaciones_de(conn).items()})

    def sembrar_fondo(self, isin: str, valor: str, transporte=None) -> dict:
        """Fija las participaciones a partir de un valor declarado y el NAV de hoy.

        Se hace una sola vez por fondo. Después el valor se recalcula solo.
        """
        try:
            importe = service.a_decimal(valor)
            nav = gestora.obtener(isin, transporte=transporte)
        except (service.ErrorMonetario, gestora.ErrorDeFondo) as exc:
            return {"ok": False, "error": str(exc)}

        partes = gestora.participaciones(importe, nav.valor)
        self._con(lambda conn: service.guardar_participaciones(conn, isin, partes))
        return {
            "ok": True, "isin": isin, "nav": str(nav.valor), "fecha": nav.fecha,
            "participaciones": str(partes),
            "valor_comprobado": str(gestora.valor_de(partes, nav.valor)),
        }

    def actualizar_fondos(self, transporte=None) -> dict:
        """Pide el NAV de cada fondo sembrado y actualiza su valor."""
        def _hacer(conn):
            partes = service.participaciones_de(conn)
            if not partes:
                return {"ok": False, "error": "ningún fondo tiene participaciones fijadas"}

            actualizados, fallos = [], []
            for isin, n in partes.items():
                try:
                    nav = gestora.obtener(isin, transporte=transporte)
                except gestora.ErrorDeFondo as exc:
                    fallos.append(str(exc))
                    continue
                valor = gestora.valor_de(n, nav.valor)
                service.guardar_precio(conn, isin, nav.valor, "EUR")
                # El NAV es el único cierre que tiene un fondo: sin él en el
                # histórico no hay serie, y sin serie no hay lectura técnica.
                # La fecha la publica quefondos; si no se entiende, no se
                # escribe la fila en vez de inventarse el día.
                fecha = gestora.fecha_iso(nav.fecha)
                if fecha:
                    service.guardar_cierres(
                        conn, isin, [fuente.Cierre(fecha, nav.valor)]
                    )
                actualizados.append({
                    "isin": isin, "nav": str(nav.valor), "fecha": nav.fecha,
                    "valor": str(valor),
                })

            cartera_ = service.cartera(conn)
            pr = service.precios(conn)
            tipos = fuente.tipos_ecb(transporte=transporte)
            total = cartera_.valor_total(pr, tipos)
            if total is not None:
                coste = cartera_.coste_total_eur(tipos) or Decimal("0")
                service.guardar_valoracion(conn, fuente.hoy(), total, coste)

            return {"ok": bool(actualizados), "actualizados": actualizados,
                    "fallos": fallos, "valor": str(total) if total is not None else ""}

        return self._con(_hacer)

    def mapeos(self) -> dict:
        return self._con(lambda conn: service.mapeos(conn))

    def historial(self) -> list[dict]:
        return self._con(lambda conn: service.historial(conn))

    def mapear(self, instrumento: str, ticker: str, clase: str = "accion",
               moneda: str = "EUR") -> dict:
        try:
            self._con(lambda conn: service.mapear(conn, instrumento, ticker, clase, moneda))
        except service.ErrorMonetario as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True}

    def refrescar_si_toca(self, presupuesto: float = PRESUPUESTO_REFRESCO,
                          transporte=None) -> bool:
        """Pide precios en segundo plano si el último intento ya caducó.

        Devuelve `True` si lanzó un refresco. Es la misma llamada que hace el
        botón «Actualizar precios», sólo que sin que haya que pulsarla, así que
        lo único que sale del equipo siguen siendo los tickers.

        El hilo se espera como mucho `presupuesto` segundos: si termina dentro,
        la pantalla que se está armando ya pinta los precios nuevos; si no,
        pinta lo que hay y el hilo termina igual. Un fallo del refresco no llega
        a la pantalla —se anota en `stderr`— porque una cartera que se ve no
        puede romperse por no poder salir a la red.
        """
        global _ultimo_refresco
        if not _refresco_activo():
            return False

        ahora = datetime.now(timezone.utc)
        with CERROJO_REFRESCO:
            if (_ultimo_refresco is not None
                    and ahora - _ultimo_refresco < INTERVALO_REFRESCO):
                return False
            _ultimo_refresco = ahora

        def _trabajo() -> None:
            try:
                self.actualizar(transporte=transporte)
            except Exception as exc:  # noqa: BLE001 — la pantalla no se rompe
                print(f"refresco de precios: {exc}", file=sys.stderr)

        hilo = threading.Thread(
            target=_trabajo, name="refresco-precios", daemon=True
        )
        hilo.start()
        hilo.join(presupuesto)
        return True

    def actualizar(self, transporte=None) -> dict:
        """Pide los precios y guarda la valoración del día.

        Lo único que sale del equipo son los tickers. Si un instrumento falla,
        se conserva el último precio conocido y se avisa: nunca se pone a cero.

        **Las referencias de mercado también se descargan (S4).** BTC y Ethereum
        entran siempre al análisis y sin serie no hay lectura técnica, así que
        este refresco —el único que trae series— las pide y guarda su histórico
        bajo el ticker. **No escribe `markets_precio`**: una referencia no es una
        posición de Cartera, y un precio sin posición sería una fila que miente.
        """
        def _hacer(conn):
            mapa = service.mapeos(conn)
            conocidos = [info["ticker"] for info in mapa.values()]
            actualizados, fallos, avisos = [], [], []
            # Los tickers que ya se pidieron como posición en esta pasada. Una
            # referencia que también sea posición no se pide dos veces (S4).
            pedidos: set[str] = set()
            for instrumento, info in mapa.items():
                if not str(info.get("ticker") or "").strip():
                    # Un instrumento con nombre y sin ticker no tiene precio que
                    # pedir a Yahoo: se queda como está, no se cuenta como fallo.
                    continue
                pedidos.add(str(info["ticker"]).strip().upper())
                try:
                    cot = fuente.obtener(info["ticker"], transporte=transporte)
                except fuente.ErrorDePrecio as exc:
                    fallos.append(
                        _con_sugerencia(str(exc), info["ticker"], conocidos)
                    )
                    continue
                service.guardar_precio(conn, instrumento, cot.actual, cot.moneda)
                # El nombre que publica la fuente se guarda con el precio, en la
                # misma consulta: es lo que la pantalla pinta en vez del ticker.
                # Sin nombre en la respuesta, `mapear` conserva el que hubiera.
                service.mapear(conn, instrumento, info["ticker"], info["clase"],
                               cot.moneda, nombre=cot.nombre)
                service.guardar_cierres(conn, instrumento, cot.cierres)
                actualizados.append({
                    "instrumento": instrumento, "ticker": info["ticker"],
                    "precio": str(cot.actual), "moneda": cot.moneda,
                    "cierres": len(cot.cierres),
                })
                if cot.aviso:
                    avisos.append(f"{instrumento}: {cot.aviso}")

            # S4: las referencias de mercado —BTC y Ethereum— se descargan aunque
            # no sean posiciones. Sin serie no hay lectura técnica, y el usuario
            # las pidió en el análisis. El histórico se guarda bajo el **ticker**,
            # que es el nombre con el que la referencia existe y el que
            # `historial_precios(conn, "BTC-USD")` busca. **No se escribe
            # `markets_precio`**: una referencia no es una posición de Cartera y
            # un precio sin posición sería una fila que miente.
            for ticker in service.REFERENCIAS_DE_MERCADO:
                if ticker.upper() in pedidos:
                    continue
                try:
                    cot = fuente.obtener(ticker, transporte=transporte)
                except fuente.ErrorDePrecio as exc:
                    # El mismo trato que una posición: el fallo se dice y la
                    # corrida sigue. Una referencia caída no rompe el refresco.
                    fallos.append(_con_sugerencia(str(exc), ticker, conocidos))
                    continue
                service.guardar_cierres(conn, ticker, cot.cierres)
                if cot.aviso:
                    avisos.append(f"{ticker}: {cot.aviso}")

            if not mapa:
                # Sin ningún ticker de cartera no hay valoración que guardar. Las
                # referencias ya tienen su serie, así que el motivo se dice y no
                # se pierde el trabajo hecho.
                return {
                    "ok": False,
                    "error": "ningún instrumento tiene ticker asignado",
                    "actualizados": actualizados,
                    "fallos": fallos,
                    "avisos": avisos,
                    "valor": "",
                }

            cartera_ = service.cartera(conn)
            pr = service.precios(conn)
            tipos = fuente.tipos_ecb(transporte=transporte)
            valor = cartera_.valor_total(pr, tipos)
            faltan_divisas = sorted({
                p.moneda for p in cartera_.posiciones
                if p.moneda != "EUR" and p.moneda not in tipos
            })
            if faltan_divisas:
                avisos.append(f"sin tipo de cambio para {', '.join(faltan_divisas)}")
            if valor is not None:
                coste_eur = cartera_.coste_total_eur(tipos) or Decimal('0')
                service.guardar_valoracion(conn, fuente.hoy(), valor, coste_eur)
            else:
                avisos.append("faltan precios: no se guardó la valoración del día")

            mercado = service.Cartera(
                posiciones=[
                    p for p in cartera_.posiciones if p.clase in CLASES_DE_CARTERA
                ],
                avisos=cartera_.avisos,
            )
            if mercado.posiciones:
                valor_m = mercado.valor_total(pr, tipos)
                if valor_m is not None:
                    coste_m = mercado.coste_total_eur(tipos) or Decimal("0")
                    service.guardar_valoracion_mercado(
                        conn, fuente.hoy(), valor_m, coste_m, origen="real",
                    )

            return {
                "ok": bool(actualizados),
                "actualizados": actualizados,
                "fallos": fallos,
                "avisos": avisos,
                "valor": str(valor) if valor is not None else "",
            }

        return self._con(_hacer)

    def importar_valoraciones(self, puntos: list[dict], ambito: str = "mercado") -> dict:
        """Importa una serie histórica de valoraciones declaradas (p. ej. foto manual)."""
        if ambito not in ("mercado", "total"):
            return {"ok": False, "error": f"ámbito no válido: {ambito!r}"}
        if not isinstance(puntos, list) or not puntos:
            return {"ok": False, "error": "falta la lista de puntos a importar"}

        limpios: list[tuple[str, Decimal, Decimal]] = []
        for idx, item in enumerate(puntos):
            if not isinstance(item, dict):
                return {"ok": False, "error": f"punto {idx + 1}: formato no válido"}
            fecha = str(item.get("fecha", "")).strip()
            try:
                date.fromisoformat(fecha)
            except ValueError:
                return {"ok": False, "error": f"punto {idx + 1}: fecha no válida {fecha!r}"}
            try:
                valor = service.a_centimos(service.a_decimal(item.get("valor", "")))
                coste_raw = item.get("coste", "0")
                coste = service.a_centimos(
                    service.a_decimal("0" if coste_raw in (None, "") else coste_raw)
                )
            except service.ErrorMonetario as exc:
                return {"ok": False, "error": f"punto {idx + 1}: {exc}"}
            if valor < 0 or coste < 0:
                return {"ok": False, "error": f"punto {idx + 1}: importe negativo no válido"}
            limpios.append((fecha, valor, coste))

        def _hacer(conn):
            for fecha, valor, coste in limpios:
                if ambito == "total":
                    service.guardar_valoracion(conn, fecha, valor, coste)
                else:
                    service.guardar_valoracion_mercado(
                        conn, fecha, valor, coste, origen="real",
                    )
            return {"ok": True, "ambito": ambito, "importadas": len(limpios)}

        return self._con(_hacer)

    def guardar_precio(self, instrumento: str, precio: str, moneda: str = "EUR") -> dict:
        try:
            valor = service.a_decimal(precio)
        except service.ErrorMonetario as exc:
            return {"ok": False, "error": str(exc)}
        self._con(lambda conn: service.guardar_precio(conn, instrumento, valor, moneda))
        return {"ok": True}

    def consultas_de_telegram(self):
        """Consultas que el bot puede leer de Cartera e inversiones para Telegram."""
        def consultar_cartera(_texto: str = ""):
            datos = self.queries()["cartera"](refrescar=False, solo_mercado=False)
            total = datos.get("total_eur") or "0,00"
            posiciones = datos.get("posiciones") or []
            reparto = (datos.get("reparto") or {}).get("base", {}).get("clases") or []

            # Sin `*`: ni `sendMessage` ni `sendPhoto` llevan `parse_mode`,
            # así que unos asteriscos no ponen nada en negrita: se leen tal cual.
            lineas = [
                "📊 Resumen de Inversiones · VictorIA",
                "",
                f"💰 Patrimonio Total: {total} €",
                f"📈 Posiciones activas: {len(posiciones)}",
                "",
                "🏷️ Distribución por Clase:",
            ]
            for cl in reparto[:4]:
                nom = cl.get("nombre", cl.get("clase", ""))
                peso = cl.get("peso", "0")
                val = cl.get("valor_eur", "0")
                lineas.append(f"  • {nom}: {peso}% ({val} €)")

            if posiciones:
                lineas.append("")
                lineas.append("⭐ Principales activos:")
                for pos in posiciones[:3]:
                    nom = pos.get("nombre") or pos.get("instrumento") or ""
                    peso = pos.get("peso", "0")
                    val = pos.get("valor_eur", "0")
                    lineas.append(f"  • {nom}: {peso}% ({val} €)")

            texto_resp = "\n".join(lineas)

            from core import visual_cards
            import tempfile
            ruta_foto = Path(tempfile.gettempdir()) / "victoria_cartera.png"
            try:
                visual_cards.generar_tarjeta_cartera(datos, ruta_foto)
                return {"texto": texto_resp, "foto": ruta_foto}
            except Exception:
                return texto_resp

        return {
            "cartera": {
                "descripcion": "resumen de inversiones, patrimonio y tarjeta visual",
                "leer": consultar_cartera,
            }
        }

    def comandos_telegram(self):
        """Comando /cartera en Telegram."""
        from core.telegram import Comando
        consultas = self.consultas_de_telegram()
        leer_cartera = consultas["cartera"]["leer"]

        def manejar_cartera(_texto: str, **_kw):
            return leer_cartera()

        return [
            Comando(
                nombre="cartera",
                descripcion="resumen de cartera e inversiones visual",
                manejar=manejar_cartera,
                alias=("patrimonio", "inversiones"),
            )
        ]
