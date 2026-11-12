"""Módulo Cartera: posiciones derivadas de operaciones.

Clasificación `private`: las posiciones son datos financieros del usuario. No
salen del equipo (regla dura 1).

No necesita LLM: sumar cantidades no requiere modelo (regla dura 7).

No depende de `gestor-inversion-v2`, que está roto. Aplica sus reglas
monetarias, que sí estaban bien resueltas.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable

from core.module import ModuloBase

from . import fondos as gestora
from . import precios as fuente
from . import service

# El BCE publica los tipos una vez al día: guardarlos 24 h no envejece el dato.
TTL_TIPOS = timedelta(hours=24)

# Un precio de hace tres días ya no es un precio: es un recuerdo. El umbral
# cubre el fin de semana largo —un cierre del viernes leído el lunes tiene tres
# días y sigue siendo el último dato que existe— y a partir de ahí la cifra es
# de un mercado que ya se movió. La cartera se mira para decidir, así que desde
# el umbral la edad se pinta como aviso y no como nota al pie.
UMBRAL_DIAS_PRECIO = 3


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


def _edad_precios(fechas: dict[str, str], instrumentos: list[str]) -> dict:
    """La edad de los precios de la cartera, ya resuelta en una frase.

    La edad es la del precio **más viejo** de los que hay: una cartera no está
    más fresca que su dato más viejo, y decir la del más nuevo afirmaría una
    frescura que el total no tiene. Se mide contra la fecha UTC, la misma en la
    que se sella el precio; compararla con la fecha local diría «de ayer» a un
    precio de hace un rato en cuanto la zona horaria va por delante de UTC.

    Tres estados, y ninguno inventa:
      - hay precios con fecha → «Precios de hoy» / «Precios de hace N días»;
      - hay precios sin fecha legible → lo dice y no se da por al día;
      - hay posiciones sin precio → nombra el hueco y da la fecha en vez de
        firmar «hoy», porque el total que se está mirando no las incluye.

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

    hoy = datetime.now(timezone.utc).date()
    edades: dict[str, int] = {}
    dias_de: dict[str, date] = {}
    sin_fecha: list[str] = []
    for instrumento in con_precio:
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

    return {
        "texto": texto,
        "dias": dias,
        "fecha": fecha,
        "aviso": dias >= UMBRAL_DIAS_PRECIO or bool(sin_precio),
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
        }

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

    def cartera(self, refrescar: bool = True) -> dict:
        def _hacer(conn):
            c = service.cartera(conn)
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

            return {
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
                    fechas, [p.instrumento for p in c.posiciones]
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

    def actualizar(self, transporte=None) -> dict:
        """Pide los precios y guarda la valoración del día.

        Lo único que sale del equipo son los tickers. Si un instrumento falla,
        se conserva el último precio conocido y se avisa: nunca se pone a cero.
        """
        def _hacer(conn):
            mapa = service.mapeos(conn)
            if not mapa:
                return {"ok": False, "error": "ningún instrumento tiene ticker asignado"}

            conocidos = [info["ticker"] for info in mapa.values()]
            actualizados, fallos, avisos = [], [], []
            for instrumento, info in mapa.items():
                if not str(info.get("ticker") or "").strip():
                    # Un instrumento con nombre y sin ticker no tiene precio que
                    # pedir a Yahoo: se queda como está, no se cuenta como fallo.
                    continue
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

            return {
                "ok": bool(actualizados),
                "actualizados": actualizados,
                "fallos": fallos,
                "avisos": avisos,
                "valor": str(valor) if valor is not None else "",
            }

        return self._con(_hacer)

    def guardar_precio(self, instrumento: str, precio: str, moneda: str = "EUR") -> dict:
        try:
            valor = service.a_decimal(precio)
        except service.ErrorMonetario as exc:
            return {"ok": False, "error": str(exc)}
        self._con(lambda conn: service.guardar_precio(conn, instrumento, valor, moneda))
        return {"ok": True}
