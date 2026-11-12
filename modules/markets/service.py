"""Cartera: posiciones derivadas de operaciones.

Las reglas monetarias vienen de `gestor-inversion-v2/src/gestor_patrimonial/money.py`,
que las tenía bien resueltas. Se aplican como reglas, no se copia el código:

  - Un importe es `Decimal`. **`float` está prohibido** y se rechaza.
  - Suma y comparación son exactas: no redondean.
  - Toda operación que pueda ser inexacta termina en `redondear`, con exponente
    y modo **explícitos**. No hay exponente por defecto.
  - Modo por defecto `ROUND_HALF_EVEN` (bancario): determinista, sin sesgo.

Decisión de coste: **coste medio ponderado**, no FIFO. Es más simple, es lo que
se usa para fondos en España, y una venta reduce el coste en proporción. Queda
anotado porque es una decisión, no una obviedad.

Sin LLM: sumar cantidades no necesita modelo (regla dura 7).
"""

from __future__ import annotations

import difflib
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_EVEN, localcontext

from .precios import a_eur

CENTIMOS = "0.01"
UNIDADES = "0.00000001"  # 8 decimales, suficiente para cripto
DECIMAS = "0.1"  # un peso se muestra con una décima: más precisión no se lee

TABLAS = [
    """
    CREATE TABLE IF NOT EXISTS markets_operacion (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        clave       TEXT NOT NULL UNIQUE,   -- idempotencia: fecha|instr|tipo|cant|precio
        fecha       TEXT NOT NULL,
        instrumento TEXT NOT NULL,
        clase       TEXT NOT NULL,          -- fondo | accion | cripto | materia
        tipo        TEXT NOT NULL,          -- compra | venta
        cantidad    TEXT NOT NULL,          -- Decimal serializado
        precio      TEXT NOT NULL,
        comisiones  TEXT NOT NULL DEFAULT '0',
        moneda      TEXT NOT NULL DEFAULT 'EUR'
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS markets_precio (
        instrumento TEXT PRIMARY KEY,
        precio      TEXT NOT NULL,
        moneda      TEXT NOT NULL DEFAULT 'EUR',
        actualizado TEXT NOT NULL
    );
    """,
]

# `efectivo` y `gestionado` no cotizan: su valor es el declarado y no se
# actualiza solo. Un robo-advisor no publica desglose, así que tampoco se puede
# descomponer.
CLASES = ("fondo", "accion", "cripto", "materia", "efectivo", "gestionado")
TIPOS = ("compra", "venta")

# El nombre que se lee para cada código. El código es lo que se guarda —una base
# con operaciones no se migra por una etiqueta— y el nombre es lo que se pinta:
# la pantalla no traduce, pregunta. Vive aquí, junto a `CLASES`, porque es el
# mismo vocabulario: quien añada una clase añade su nombre al lado, y
# `tests/test_cartera_ui.py` comprueba que no se quede ninguna sin él.
NOMBRES_CLASE = {
    "fondo": "Fondo",
    "accion": "Acción",
    "cripto": "Cripto",
    "materia": "Materia prima",
    "efectivo": "Efectivo",
    "gestionado": "Gestionado",
}


class ErrorMonetario(ValueError):
    """Un importe mal formado. Nunca se corrige en silencio."""


COLUMNA_NOMBRE = "nombre"


def es_nombre_legible(texto: str) -> bool:
    """¿Lo guardado ya es un nombre que se lee, o es un código?

    Un nombre lleva minúsculas o espacios —«Vanguard Global Stock», «Revolut
    Robo-advisor»—; un código —un ISIN, un ticker— es mayúsculas, dígitos y
    signos: `IE00BYX5MX67`, `NVDA`, `OCI1.DE`. La regla no inventa nada: sirve
    para no escribir un código en la columna del nombre.
    """
    limpio = (texto or "").strip()
    return bool(limpio) and any(c.islower() or c.isspace() for c in limpio)


def nombre_clase(clase: str) -> str:
    """El nombre legible de una clase; el código tal cual si no está en el mapa.

    Un código desconocido —una fila escrita a mano, una clase de una versión
    futura— se pinta como venga: es lo que hay, y una etiqueta vacía sería peor
    que el código.
    """
    return NOMBRES_CLASE.get(clase, clase)


# La rampa de series de `ui/static/tokens.css`: `.serie-1` … `.serie-6`. Son
# seis pasos, no una paleta abierta, así que quien tenga más porciones que pasos
# los repite en orden en vez de inventar un color nuevo.
SERIES_RAMPA = 6


def serie_de(clase: str) -> int:
    """El número de la rampa de series de una clase, estable entre pantallas.

    Se numera por la clase, no por el orden en que sale en el gráfico: si se
    numerara por peso, esconder el efectivo recolorearía el resto y el mismo
    dato aparecería con otro color. Una clase que el mapa no conoce cae en la
    última serie: se pinta con lo que hay, no se inventa un color nuevo.
    """
    return CLASES.index(clase) + 1 if clase in CLASES else len(CLASES)


def serie_ciclica(indice: int) -> int:
    """El paso de la rampa que le toca a la porción que ocupa el puesto `indice`.

    La tarta de la composición tiene una porción por posición y una cartera puede
    tener más de seis, así que la rampa se repite en orden. Repetir el color no
    pierde dato: el nombre y el importe van escritos en cada porción y en su fila,
    y lo que se sigue es el orden del anillo, no el color.
    """
    return indice % SERIES_RAMPA + 1


# --- Dinero ------------------------------------------------------------------

def a_decimal(valor: object) -> Decimal:
    """Convierte a Decimal rechazando float.

    Un float ya perdió precisión antes de llegar acá: aceptarlo sería heredar el
    error. Se acepta str, int y Decimal.
    """
    if isinstance(valor, Decimal):
        return valor
    if isinstance(valor, bool):
        raise ErrorMonetario("un booleano no es un importe")
    if isinstance(valor, int):
        return Decimal(valor)
    if isinstance(valor, float):
        raise ErrorMonetario(
            f"float prohibido ({valor!r}): usá str o Decimal. "
            "Un float ya perdió precisión."
        )
    if isinstance(valor, str):
        limpio = valor.strip().replace(" ", "").replace(",", ".")
        if not limpio:
            raise ErrorMonetario("importe vacío")
        try:
            return Decimal(limpio)
        except InvalidOperation as exc:
            raise ErrorMonetario(f"importe no válido: {valor!r}") from exc
    raise ErrorMonetario(f"tipo no admitido para un importe: {type(valor).__name__}")


def redondear(valor: Decimal, exponente: str) -> Decimal:
    """Redondeo explícito. Sin exponente por defecto: no se inventa precisión."""
    if not exponente:
        raise ErrorMonetario("hace falta un exponente explícito")
    with localcontext() as ctx:
        # Contexto derivado del tamaño de los operandos: no depende del llamante.
        ctx.prec = max(28, len(valor.as_tuple().digits) + abs(valor.as_tuple().exponent) + 8)
        ctx.rounding = ROUND_HALF_EVEN
        return valor.quantize(Decimal(exponente))


def a_centimos(valor: Decimal) -> Decimal:
    return redondear(valor, CENTIMOS)


def a_unidades(valor: Decimal) -> Decimal:
    return redondear(valor, UNIDADES)


# --- Modelo ------------------------------------------------------------------

@dataclass(frozen=True)
class Operacion:
    fecha: str
    instrumento: str
    clase: str
    tipo: str
    cantidad: Decimal
    precio: Decimal
    comisiones: Decimal = Decimal("0")
    moneda: str = "EUR"

    def clave(self) -> str:
        """Idempotencia: la misma operación no se registra dos veces."""
        return "|".join([
            self.fecha, self.instrumento.lower(), self.tipo,
            str(self.cantidad.normalize()), str(self.precio.normalize()),
            str(self.comisiones.normalize()), self.moneda,
        ])

    def validar(self) -> None:
        if self.tipo not in TIPOS:
            raise ErrorMonetario(f"tipo no válido: {self.tipo!r}")
        if self.clase not in CLASES:
            raise ErrorMonetario(f"clase no válida: {self.clase!r}")
        if self.cantidad <= 0:
            raise ErrorMonetario("la cantidad tiene que ser mayor que cero")
        if self.precio < 0:
            raise ErrorMonetario("el precio no puede ser negativo")
        if self.comisiones < 0:
            raise ErrorMonetario("las comisiones no pueden ser negativas")
        try:
            date.fromisoformat(self.fecha)
        except ValueError as exc:
            raise ErrorMonetario(f"fecha no válida: {self.fecha!r}") from exc


@dataclass
class Posicion:
    instrumento: str
    clase: str
    cantidad: Decimal = Decimal("0")
    coste: Decimal = Decimal("0")      # coste total de lo que queda
    moneda: str = "EUR"

    @property
    def coste_medio(self) -> Decimal:
        if self.cantidad == 0:
            return Decimal("0")
        with localcontext() as ctx:
            ctx.prec = 28
            return redondear(self.coste / self.cantidad, "0.0001")

    def valor(self, precio: Decimal | None) -> Decimal | None:
        if precio is None:
            return None
        with localcontext() as ctx:
            ctx.prec = 28
            return a_centimos(self.cantidad * precio)


@dataclass
class Cartera:
    posiciones: list[Posicion] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)

    def coste_total_eur(self, tipos: dict[str, Decimal] | None = None) -> Decimal | None:
        """Coste sumado en euros. Sin tipo de cambio devuelve None, no 1:1."""
        tipos = tipos if tipos is not None else {"EUR": Decimal("1")}
        total = Decimal("0")
        for p in self.posiciones:
            en_eur = a_eur(p.coste, p.moneda, tipos)
            if en_eur is None:
                return None
            total += en_eur
        return a_centimos(total)

    @property
    def coste_total(self) -> Decimal:
        """Suma sin convertir. Sólo vale si todas las posiciones son en euros."""
        return a_centimos(sum((p.coste for p in self.posiciones), Decimal("0")))

    def valor_total(self, precios: dict[str, Decimal],
                    tipos: dict[str, Decimal] | None = None) -> Decimal | None:
        """Suma en euros. Sin tipo de cambio devuelve None: no se asume 1:1."""
        tipos = tipos if tipos is not None else {"EUR": Decimal("1")}
        total = Decimal("0")
        for p in self.posiciones:
            v = p.valor(precios.get(p.instrumento))
            if v is None:
                return None
            en_eur = a_eur(v, p.moneda, tipos)
            if en_eur is None:
                return None
            total += en_eur
        return a_centimos(total)


# --- Composición por peso ----------------------------------------------------

@dataclass(frozen=True)
class FilaComposicion:
    """Una posición que sí se puede valorar en euros, con su peso ya calculado.

    `nombre` es lo que se lee del instrumento y llega vacío cuando la base no lo
    conoce: quien pinte decide con qué sustituirlo, y nunca se rellena con el
    código, que ya viaja en `ticker`.
    """

    instrumento: str
    ticker: str
    clase: str
    valor_eur: Decimal
    peso: Decimal    # % del total valorado en euros
    ancho: Decimal   # % del mayor, para la barra
    nombre: str = ""
    desde: Decimal = Decimal("0.0")  # % donde empieza su trozo de la tarta
    serie: int = 1                   # paso de la rampa de series


@dataclass(frozen=True)
class Composicion:
    """Reparto por peso, y lo que quedó fuera, con el motivo de cada cosa.

    `sin_precio` y `sin_divisa` son problemas distintos y no se mezclan: uno se
    arregla poniendo el precio, el otro esperando (o consiguiendo) un tipo de
    cambio. Una posición sin precio cae en `sin_precio` aunque además le falte
    la divisa: sin precio no hay nada que convertir.
    """

    filas: list[FilaComposicion]
    total_eur: Decimal
    sin_precio: list[str]
    sin_divisa: list[dict]


def _repartir_pesos(valores: list[Decimal], total: Decimal) -> list[Decimal]:
    """Reparte 100 % en décimas, con el método del mayor resto.

    Redondear cada peso por separado no suma 100: los errores se acumulan y el
    pie de la tabla miente por una décima. Se trunca a la décima (exponente y
    modo explícitos) y las décimas que sobran van a las filas con mayor resto,
    así el total es exactamente 100.0 y ninguna fila se mueve más de una décima.
    """
    with localcontext() as ctx:
        ctx.prec = 28
        exactos = [valor / total * 100 for valor in valores]
    decimas = Decimal(DECIMAS)
    with localcontext() as ctx:
        ctx.prec = 28
        base = [e.quantize(decimas, rounding=ROUND_FLOOR) for e in exactos]
        sobran = int((Decimal("100.0") - sum(base, Decimal("0"))) / decimas)
    if sobran > 0:
        # Mayor resto primero. El empate se rompe por valor y luego por el orden
        # de entrada, que ya viene ordenado: el resultado es determinista.
        orden = sorted(
            range(len(valores)),
            key=lambda i: (-(exactos[i] - base[i]), -valores[i], i),
        )
        for i in orden[:sobran]:
            base[i] += decimas
    return base


def composicion(cartera: Cartera, precios: dict[str, Decimal],
                tipos: dict[str, Decimal] | None = None,
                mapeos: dict[str, dict] | None = None) -> Composicion:
    """Peso de cada posición sobre el total valorado en euros.

    Se convierte a euros con los tipos del BCE antes de pesar: sumar monedas
    distintas sin tasa es el error que `valor_total` ya se niega a cometer. Una
    posición sin precio o sin tasa no recibe peso ni un 0 %: se nombra aparte.
    """
    tipos = tipos if tipos is not None else {"EUR": Decimal("1")}
    mapeos = mapeos or {}

    valoradas: list[tuple[Posicion, Decimal]] = []
    sin_precio: list[str] = []
    sin_divisa: list[dict] = []

    for pos in cartera.posiciones:
        valor = pos.valor(precios.get(pos.instrumento))
        if valor is None:
            sin_precio.append(pos.instrumento)
            continue
        en_eur = a_eur(valor, pos.moneda, tipos)
        if en_eur is None:
            sin_divisa.append({"instrumento": pos.instrumento, "moneda": pos.moneda})
            continue
        valoradas.append((pos, a_centimos(en_eur)))

    total = a_centimos(sum((v for _, v in valoradas), Decimal("0")))
    if not valoradas or total <= 0:
        # Sin total no hay reparto: no se inventa un peso sobre cero.
        return Composicion(filas=[], total_eur=total,
                           sin_precio=sin_precio, sin_divisa=sin_divisa)

    valoradas.sort(key=lambda par: (-par[1], par[0].instrumento.lower()))
    mayor = valoradas[0][1]
    pesos = _repartir_pesos([v for _, v in valoradas], total)

    filas: list[FilaComposicion] = []
    # El arranque de cada trozo de la tarta es la suma de los pesos anteriores,
    # con la misma décima que repartió `_repartir_pesos`: recalcularlo aparte
    # dejaría el anillo sin cerrar por una décima.
    desde = Decimal("0.0")
    for indice, ((pos, valor_eur), peso) in enumerate(zip(valoradas, pesos)):
        with localcontext() as ctx:
            ctx.prec = 28
            ancho = redondear(valor_eur / mayor * 100, DECIMAS)
        info = mapeos.get(pos.instrumento) or {}
        filas.append(FilaComposicion(
            instrumento=pos.instrumento,
            ticker=str(info.get("ticker") or ""),
            clase=pos.clase,
            valor_eur=valor_eur,
            peso=peso,
            ancho=ancho,
            nombre=str(info.get("nombre") or ""),
            desde=desde,
            serie=serie_ciclica(indice),
        ))
        desde += peso

    return Composicion(filas=filas, total_eur=total,
                       sin_precio=sin_precio, sin_divisa=sin_divisa)


# --- Reparto por clase y por acción ------------------------------------------

@dataclass(frozen=True)
class FilaClase:
    """Una clase con su peso sobre el total valorado en euros."""

    clase: str
    nombre: str
    serie: int       # número de la rampa de series, estable por clase
    valor_eur: Decimal
    peso: Decimal    # % del total visible
    ancho: Decimal   # % del mayor, para la barra


@dataclass(frozen=True)
class Reparto:
    """El peso de cada clase sobre el total valorado en euros.

    Se calcula sobre una `Composicion` ya resuelta: la conversión a euros y las
    dos listas de lo que quedó fuera son las mismas, no se recalculan. `ocultas`
    son las clases que la pantalla pidió esconder; se aplican **antes** de
    repartir, así que el total y los pesos son los de lo que se está viendo y no
    los de la cartera entera.
    """

    clases: list[FilaClase]
    total_eur: Decimal
    ocultas: tuple[str, ...]
    sin_precio: list[str]
    sin_divisa: list[dict]


def reparto_por_clase(comp: Composicion,
                      ocultas: tuple[str, ...] = ()) -> Reparto:
    """Agrupa por clase lo que `composicion` ya valoró en euros.

    No se vuelve a convertir ni a decidir qué queda fuera: se parte de `comp`,
    que ya dejó en `sin_precio` y `sin_divisa` lo que no se puede sumar. Sumar
    monedas distintas sin tasa es el error que `a_eur` se niega a cometer, y acá
    no se reintroduce por la puerta de atrás.

    `ocultas` quita clases antes de repartir. El total baja con ellas: esconder
    el efectivo no puede dejar un 100 % que incluya el efectivo escondido.
    """
    visibles = [f for f in comp.filas if f.clase not in ocultas]

    por_clase: dict[str, Decimal] = {}
    for fila in visibles:
        por_clase[fila.clase] = por_clase.get(fila.clase, Decimal("0")) + fila.valor_eur

    total = a_centimos(sum(por_clase.values(), Decimal("0")))
    if not por_clase or total <= 0:
        # Sin nada visible no hay reparto: ni un 0 % ni un 100 % de nada.
        return Reparto(clases=[], total_eur=total, ocultas=tuple(ocultas),
                       sin_precio=comp.sin_precio, sin_divisa=comp.sin_divisa)

    orden = sorted(por_clase.items(), key=lambda par: (-par[1], par[0]))
    mayor = orden[0][1]
    pesos = _repartir_pesos([valor for _, valor in orden], total)

    clases: list[FilaClase] = []
    for (clase, valor), peso in zip(orden, pesos):
        with localcontext() as ctx:
            ctx.prec = 28
            ancho = redondear(valor / mayor * 100, DECIMAS)
        clases.append(FilaClase(
            clase=clase,
            nombre=nombre_clase(clase),
            serie=serie_de(clase),
            valor_eur=a_centimos(valor),
            peso=peso,
            ancho=ancho,
        ))

    return Reparto(clases=clases, total_eur=total, ocultas=tuple(ocultas),
                   sin_precio=comp.sin_precio, sin_divisa=comp.sin_divisa)


def variacion_sobre_coste(pos: Posicion, precio: Decimal | None) -> Decimal | None:
    """Cuánto va la posición por encima (o por debajo) de su coste medio, en %.

    Se mide contra el coste medio porque es el precio al que está comprada: la
    cifra que la tabla ya enseña al lado. Sin precio **no hay variación**, ni un
    0 % que afirmaría que está en tablas; sin coste medio tampoco, porque
    dividir por cero no es una variación.

    El signo lo lleva el número; quien lo pinta decide además la palabra, para
    que el sentido no dependa sólo del color (WCAG 1.4.1).
    """
    if precio is None:
        return None
    medio = pos.coste_medio
    if medio <= 0:
        return None
    with localcontext() as ctx:
        ctx.prec = 28
        return redondear((precio - medio) / medio * 100, DECIMAS)


# --- Derivación --------------------------------------------------------------

def derivar(operaciones: list[Operacion]) -> Cartera:
    """Reconstruye las posiciones desde las operaciones.

    El coste es medio ponderado. Una venta reduce cantidad y coste en la misma
    proporción, así que el coste medio no cambia al vender.
    """
    por_instrumento: dict[str, Posicion] = {}
    avisos: list[str] = []

    for op in sorted(operaciones, key=lambda o: o.fecha):
        pos = por_instrumento.get(op.instrumento)
        if pos is None:
            pos = Posicion(instrumento=op.instrumento, clase=op.clase, moneda=op.moneda)
            por_instrumento[op.instrumento] = pos

        if op.tipo == "compra":
            with localcontext() as ctx:
                ctx.prec = 28
                bruto = op.cantidad * op.precio
            pos.coste += a_centimos(bruto) + a_centimos(op.comisiones)
            pos.cantidad = a_unidades(pos.cantidad + op.cantidad)
        else:
            if op.cantidad > pos.cantidad:
                avisos.append(
                    f"{op.instrumento}: venta de {op.cantidad} con sólo {pos.cantidad} "
                    f"en cartera el {op.fecha}"
                )
            proporcion = (op.cantidad / pos.cantidad) if pos.cantidad > 0 else Decimal("1")
            with localcontext() as ctx:
                ctx.prec = 28
                coste_que_sale = a_centimos(pos.coste * proporcion)
            pos.coste = max(Decimal("0"), pos.coste - coste_que_sale)
            pos.cantidad = a_unidades(max(Decimal("0"), pos.cantidad - op.cantidad))

    activas = [p for p in por_instrumento.values() if p.cantidad > 0]
    activas.sort(key=lambda p: p.instrumento.lower())
    return Cartera(posiciones=activas, avisos=avisos)


# --- Persistencia ------------------------------------------------------------

def _fila_a_operacion(fila: sqlite3.Row) -> Operacion:
    return Operacion(
        fecha=fila["fecha"],
        instrumento=fila["instrumento"],
        clase=fila["clase"],
        tipo=fila["tipo"],
        cantidad=Decimal(fila["cantidad"]),
        precio=Decimal(fila["precio"]),
        comisiones=Decimal(fila["comisiones"]),
        moneda=fila["moneda"],
    )


def registrar(conn: sqlite3.Connection, op: Operacion) -> bool:
    """Registra una operación. Devuelve False si ya estaba (idempotente)."""
    op.validar()
    try:
        conn.execute(
            "INSERT INTO markets_operacion "
            "(clave, fecha, instrumento, clase, tipo, cantidad, precio, comisiones, moneda) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (
                op.clave(), op.fecha, op.instrumento, op.clase, op.tipo,
                str(op.cantidad), str(op.precio), str(op.comisiones), op.moneda,
            ),
        )
        return True
    except sqlite3.IntegrityError:
        return False


def operaciones(conn: sqlite3.Connection) -> list[Operacion]:
    filas = conn.execute("SELECT * FROM markets_operacion ORDER BY fecha, id").fetchall()
    return [_fila_a_operacion(f) for f in filas]


def guardar_precio(conn: sqlite3.Connection, instrumento: str, precio: Decimal,
                   moneda: str = "EUR") -> None:
    conn.execute(
        "INSERT INTO markets_precio (instrumento, precio, moneda, actualizado) "
        "VALUES (?,?,?, datetime('now')) "
        "ON CONFLICT(instrumento) DO UPDATE SET precio=excluded.precio, "
        "moneda=excluded.moneda, actualizado=excluded.actualizado",
        (instrumento, str(precio), moneda),
    )


def precios(conn: sqlite3.Connection) -> dict[str, Decimal]:
    return {
        f["instrumento"]: Decimal(f["precio"])
        for f in conn.execute("SELECT instrumento, precio FROM markets_precio")
    }


def aplicar_monedas(cartera: Cartera, mapa: dict[str, dict]) -> Cartera:
    """La moneda la manda el instrumento, no la operación.

    Una compra de BTC se registra en euros, pero cotiza en dólares. Si la
    posición conservara la moneda de la operación, el total sumaría dólares como
    si fueran euros.
    """
    for pos in cartera.posiciones:
        info = mapa.get(pos.instrumento)
        if info and info.get("moneda"):
            pos.moneda = info["moneda"].upper()
    return cartera


def cartera(conn: sqlite3.Connection) -> Cartera:
    return aplicar_monedas(derivar(operaciones(conn)), mapeos(conn))


# --- Precios e histórico -----------------------------------------------------

TABLAS_PRECIOS = [
    """
    CREATE TABLE IF NOT EXISTS markets_instrumento (
        instrumento TEXT PRIMARY KEY,
        ticker      TEXT NOT NULL DEFAULT '',
        nombre      TEXT,                  -- lo que se lee; nulo mientras no se sepa
        clase       TEXT NOT NULL DEFAULT 'accion',
        moneda      TEXT NOT NULL DEFAULT 'EUR'
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS markets_precio_historial (
        instrumento TEXT NOT NULL,
        fecha       TEXT NOT NULL,
        precio      TEXT NOT NULL,
        maximo      TEXT,              -- nulo si la fuente no lo trajo
        minimo      TEXT,              -- nulo si la fuente no lo trajo
        PRIMARY KEY (instrumento, fecha)
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS markets_valoracion (
        fecha        TEXT PRIMARY KEY,
        valor_total  TEXT NOT NULL,
        coste_total  TEXT NOT NULL,
        actualizado  TEXT NOT NULL
    );
    """,
    # Los tipos del BCE se guardan para que abrir una pantalla no dependa de que
    # el BCE conteste. El BCE publica una vez al día: guardarlos no inventa nada.
    """
    CREATE TABLE IF NOT EXISTS markets_tipo_cambio (
        moneda      TEXT PRIMARY KEY,
        unidades    TEXT NOT NULL,
        obtenido_en TEXT NOT NULL
    );
    """,
]

TABLAS.extend(TABLAS_PRECIOS)


def _asegurar_columna_nombre(conn: sqlite3.Connection) -> None:
    """Añade `nombre` a una base creada antes de que existiera, y la siembra.

    `CREATE TABLE IF NOT EXISTS` no toca una tabla que ya existe, así que una
    base vieja se quedaría sin la columna y la pantalla sin nombre que pintar.
    Se añade y se rellena **sólo** con lo que la fila ya tiene: cuando el
    `instrumento` guardado ya es un nombre legible se copia; cuando es un código
    —un ISIN, un ticker— se queda en NULL, que es la verdad: ese nombre no está
    en la base y no se inventa.
    """
    columnas = {
        fila[1]  # (cid, name, type, notnull, dflt_value, pk)
        for fila in conn.execute("PRAGMA table_info(markets_instrumento)")
    }
    if not columnas:
        return  # la tabla todavía no existe: la crea el DDL, ya con la columna
    if COLUMNA_NOMBRE in columnas:
        return
    conn.execute(f"ALTER TABLE markets_instrumento ADD COLUMN {COLUMNA_NOMBRE} TEXT")
    for instrumento, ticker in conn.execute(
        "SELECT instrumento, ticker FROM markets_instrumento"
    ):
        if es_nombre_legible(instrumento) and instrumento.strip() != (ticker or "").strip():
            conn.execute(
                "UPDATE markets_instrumento SET nombre = ? WHERE instrumento = ?",
                (instrumento.strip(), instrumento),
            )


def mapear(conn: sqlite3.Connection, instrumento: str, ticker: str,
           clase: str = "accion", moneda: str = "EUR", nombre: str = "") -> None:
    """Asocia el nombre que usa el usuario con el ticker de Yahoo.

    `nombre` es lo que se lee en la pantalla. Si no llega se copia el
    `instrumento` cuando ya es un nombre legible; un código no se convierte en
    nombre. Al reasignar el ticker **no se borra** el nombre que ya estaba: una
    consulta de precios que no traiga nombre no puede perder el que había.
    """
    if clase not in CLASES:
        raise ErrorMonetario(f"clase no válida: {clase!r}")
    _asegurar_columna_nombre(conn)
    nuevo = (nombre or "").strip() or (
        instrumento.strip() if es_nombre_legible(instrumento) else ""
    )
    conn.execute(
        "INSERT INTO markets_instrumento (instrumento, ticker, nombre, clase, moneda) "
        "VALUES (?,?,?,?,?) ON CONFLICT(instrumento) DO UPDATE SET "
        "ticker=excluded.ticker, clase=excluded.clase, moneda=excluded.moneda, "
        "nombre=COALESCE(NULLIF(excluded.nombre, ''), markets_instrumento.nombre)",
        (instrumento, ticker.strip(), nuevo, clase, moneda),
    )


def leer_tipos(conn: sqlite3.Connection) -> tuple[dict[str, Decimal], datetime | None]:
    """Los tipos de cambio guardados y cuándo se obtuvieron.

    Devuelve `({}, None)` si nunca se guardaron. Quien sume decide qué hacer con
    un diccionario vacío: nunca se asume 1:1 (ver `a_eur`).
    """
    filas = conn.execute(
        "SELECT moneda, unidades, obtenido_en FROM markets_tipo_cambio"
    ).fetchall()
    if not filas:
        return {}, None
    tipos = {fila["moneda"]: Decimal(fila["unidades"]) for fila in filas}
    return tipos, datetime.fromisoformat(filas[0]["obtenido_en"])


def guardar_tipos(conn: sqlite3.Connection, tipos: dict[str, Decimal]) -> None:
    """Reemplaza los tipos guardados por los que acaban de llegar del BCE."""
    if not tipos:
        return
    ahora = datetime.now(timezone.utc).isoformat()
    conn.executemany(
        "INSERT INTO markets_tipo_cambio (moneda, unidades, obtenido_en) "
        "VALUES (?,?,?) ON CONFLICT(moneda) DO UPDATE SET "
        "unidades=excluded.unidades, obtenido_en=excluded.obtenido_en",
        [(moneda, str(unidades), ahora) for moneda, unidades in tipos.items()],
    )


def sugerencias_ticker(ticker: str, conocidos, limite: int = 3) -> list[str]:
    """Tickers parecidos al que falló, sacados de los que ya funcionan acá.

    No sale a la red: compara contra los tickers que el usuario ya tiene
    asignados. Cubre el caso frecuente, que es el error de tipeo sobre un
    ticker que sí existe en esta misma cartera.
    """
    buscado = (ticker or "").strip().upper()
    if not buscado:
        return []
    por_mayuscula = {
        str(c).strip().upper(): str(c).strip()
        for c in conocidos
        if str(c).strip()
    }
    por_mayuscula.pop(buscado, None)
    parecidos = difflib.get_close_matches(
        buscado, list(por_mayuscula), n=limite, cutoff=0.6,
    )
    return [por_mayuscula[p] for p in parecidos]


def mapeos(conn: sqlite3.Connection) -> dict[str, dict]:
    """El ticker de cada instrumento y, si se conoce, el nombre que se lee."""
    _asegurar_columna_nombre(conn)
    return {
        f["instrumento"]: {
            "ticker": f["ticker"],
            "clase": f["clase"],
            "moneda": f["moneda"],
            "nombre": f["nombre"] or "",
        }
        for f in conn.execute(
            "SELECT instrumento, ticker, clase, moneda, nombre FROM markets_instrumento"
        )
    }


COLUMNAS_OHLC = ("maximo", "minimo")


def _asegurar_columnas_ohlc(conn: sqlite3.Connection) -> None:
    """Añade `maximo` y `minimo` a una base creada antes de que existieran.

    `CREATE TABLE IF NOT EXISTS` no toca una tabla que ya existe, así que una
    base vieja se quedaría sin las columnas y el guardado fallaría. Se añaden
    como nulas y **no se rellenan**: las filas que ya estaban quedan en NULL,
    que es la verdad — ese día no se guardó el máximo ni el mínimo.
    """
    columnas = {
        fila[1]  # (cid, name, type, notnull, dflt_value, pk)
        for fila in conn.execute("PRAGMA table_info(markets_precio_historial)")
    }
    if not columnas:
        return  # la tabla todavía no existe: la crea el DDL, ya con las columnas
    for columna in COLUMNAS_OHLC:
        if columna not in columnas:
            conn.execute(
                f"ALTER TABLE markets_precio_historial ADD COLUMN {columna} TEXT"
            )


def guardar_cierres(conn: sqlite3.Connection, instrumento: str,
                    cierres: list) -> int:
    """Guarda el histórico. Idempotente: el mismo día no se duplica.

    `maximo` y `minimo` se guardan si el cierre los trae. Un cierre sin ellos
    actualiza el precio y **no borra** el máximo y el mínimo que ya estuvieran
    guardados para ese día: un refresco con menos datos no puede perder los que
    había.
    """
    _asegurar_columnas_ohlc(conn)
    nuevos = 0
    for c in cierres:
        maximo = getattr(c, "maximo", None)
        minimo = getattr(c, "minimo", None)
        conn.execute(
            "INSERT INTO markets_precio_historial "
            "(instrumento, fecha, precio, maximo, minimo) "
            "VALUES (?,?,?,?,?) ON CONFLICT(instrumento, fecha) DO UPDATE SET "
            "precio=excluded.precio, "
            "maximo=COALESCE(excluded.maximo, markets_precio_historial.maximo), "
            "minimo=COALESCE(excluded.minimo, markets_precio_historial.minimo)",
            (
                instrumento, c.fecha, str(c.precio),
                str(maximo) if maximo is not None else None,
                str(minimo) if minimo is not None else None,
            ),
        )
        nuevos += 1
    return nuevos


def historial_precios(conn: sqlite3.Connection, instrumento: str) -> list[dict]:
    """Cierres guardados de un instrumento, en orden, con su máximo y mínimo.

    `maximo` y `minimo` son `None` en las filas anteriores a que se guardaran y
    cuando la fuente no los trajo. No se rellenan con el cierre: `None` quiere
    decir «no se sabe», y el ATR necesita poder distinguirlo.
    """
    _asegurar_columnas_ohlc(conn)
    return [
        {
            "fecha": fila["fecha"],
            "precio": Decimal(fila["precio"]),
            "maximo": Decimal(fila["maximo"]) if fila["maximo"] is not None else None,
            "minimo": Decimal(fila["minimo"]) if fila["minimo"] is not None else None,
        }
        for fila in conn.execute(
            "SELECT fecha, precio, maximo, minimo FROM markets_precio_historial "
            "WHERE instrumento = ? ORDER BY fecha",
            (instrumento,),
        )
    ]


def historial(conn: sqlite3.Connection) -> list[dict]:
    """Serie de valoración diaria, para el gráfico."""
    return [
        {"fecha": f["fecha"], "valor": f["valor_total"], "coste": f["coste_total"]}
        for f in conn.execute(
            "SELECT fecha, valor_total, coste_total FROM markets_valoracion ORDER BY fecha"
        )
    ]


def guardar_valoracion(conn: sqlite3.Connection, fecha: str,
                       valor: Decimal, coste: Decimal) -> None:
    conn.execute(
        "INSERT INTO markets_valoracion (fecha, valor_total, coste_total, actualizado) "
        "VALUES (?,?,?, datetime('now')) ON CONFLICT(fecha) DO UPDATE SET "
        "valor_total=excluded.valor_total, coste_total=excluded.coste_total, "
        "actualizado=excluded.actualizado",
        (fecha, str(valor), str(coste)),
    )


def valor_por_fecha(conn: sqlite3.Connection, fecha: str,
                    tipos: dict[str, Decimal] | None = None) -> Decimal | None:
    """Valor de la cartera con los precios de una fecha concreta.

    Usa el último cierre conocido hasta esa fecha, no el de ese día exacto: si un
    instrumento no cotizó, vale lo que valía la última vez.
    """
    ops = operaciones(conn)
    hasta = [o for o in ops if o.fecha <= fecha]
    if not hasta:
        return None
    cartera_ = derivar(hasta)
    if not cartera_.posiciones:
        return Decimal("0")

    total = Decimal("0")
    for pos in cartera_.posiciones:
        fila = conn.execute(
            "SELECT precio FROM markets_precio_historial WHERE instrumento = ? "
            "AND fecha <= ? ORDER BY fecha DESC LIMIT 1",
            (pos.instrumento, fecha),
        ).fetchone()
        if fila is None:
            return None  # sin precio no se inventa
        v = pos.valor(Decimal(fila["precio"]))
        if v is None:
            return None
        en_eur = a_eur(v, pos.moneda, tipos or {"EUR": Decimal("1")})
        if en_eur is None:
            return None
        total += en_eur
    return a_centimos(total)


# --- Fondos: participaciones derivadas del valor declarado -------------------

TABLAS_FONDOS = [
    """
    CREATE TABLE IF NOT EXISTS markets_fondo (
        isin           TEXT PRIMARY KEY,
        participaciones TEXT NOT NULL,
        sembrado_en    TEXT NOT NULL
    );
    """,
]
TABLAS.extend(TABLAS_FONDOS)


def guardar_participaciones(conn: sqlite3.Connection, isin: str,
                            participaciones: Decimal) -> None:
    conn.execute(
        "INSERT INTO markets_fondo (isin, participaciones, sembrado_en) "
        "VALUES (?,?, datetime('now')) ON CONFLICT(isin) DO UPDATE SET "
        "participaciones=excluded.participaciones, sembrado_en=excluded.sembrado_en",
        (isin, str(participaciones)),
    )


def participaciones_de(conn: sqlite3.Connection) -> dict[str, Decimal]:
    return {
        f["isin"]: Decimal(f["participaciones"])
        for f in conn.execute("SELECT isin, participaciones FROM markets_fondo")
    }
