"""Esquema de Finance: nueve tablas, la invariante del reparto y las deudas.

Auditoría §3.6: «**Finance:** `account`, `category`, `transaction`, `budget`,
`group`, `member`, `shared_expense`, `split`, `settlement`.»

La décima tabla, `finance_deuda`, es un desvío declarado (S12): una deuda
personal es un préstamo, no un gasto compartido. Forzarla al modelo de grupos
exigiría un grupo por persona y una parte que no existe.

**Por qué la invariante es un trigger y no un `CHECK`.** La auditoría pide
«`CHECK` en repartos», pero `sum(split) = amount` suma varias filas y un `CHECK`
de SQLite es por fila: no admite subconsultas (`subqueries prohibited in CHECK
constraints`, comprobado). Así que la invariante se hace cumplir con triggers y
un estado:

  - El gasto compartido nace en `borrador` y ahí se le cargan los repartos.
  - Al pasarlo a `cerrado`, un trigger exige que la suma sea exactamente el
    importe. Un gasto sin repartos no cierra.
  - Con el gasto cerrado, los repartos quedan congelados: no se añaden, no se
    cambian, no se borran. Tampoco cambia el importe ni se borra el gasto.

Reabrir (volver a `borrador`) sí se permite: es el camino para corregir, y deja
el rastro en `rev`. Un gasto cerrado no se edita nunca en silencio.

Los importes son enteros en unidades menores (`core/money.py`). La moneda la fija
el grupo y aquí sólo se valida su forma: este módulo no convierte.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from typing import Sequence

from core import ids
from core.money import (  # noqa: F401  (ErrorDinero se reexporta)
    ErrorDinero,
    a_centimos,
    repartir_igual,
)

__all__ = [
    "TABLAS",
    "ESTADOS",
    "TIPOS_TRANSACCION",
    "TIPOS_CUENTA",
    "ErrorFinanzas",
    "ErrorDinero",
    "Cuenta",
    "Categoria",
    "Transaccion",
    "crear_cuenta",
    "cuentas",
    "borrar_cuenta",
    "crear_categoria",
    "categorias",
    "REGLAS_CATEGORIA",
    "deducir_nombre_categoria",
    "deducir_categoria",
    "guardar_regla_categoria",
    "listar_reglas_categoria",
    "cambiar_categoria_transaccion",
    "registrar",
    "transacciones",
    "saldo",
    "GastoCategoria",
    "gasto_por_categoria",
    "total_mes",
    "PorcionGasto",
    "RepartoGasto",
    "reparto_gasto_por_categoria",
    "MesGasto",
    "SerieMes",
    "Tendencia",
    "gasto_por_mes",
    "borrar_transaccion",
    "Grupo",
    "Miembro",
    "Gasto",
    "Liquidacion",
    "Saldo",
    "crear_grupo",
    "grupos",
    "crear_miembro",
    "miembros",
    "crear_gasto_compartido",
    "repartir_gasto",
    "repartir_gasto_igual",
    "cerrar_gasto",
    "gasto_compartido",
    "gastos_compartidos",
    "Parte",
    "partes",
    "reparto_desigual",
    "liquidar",
    "liquidaciones",
    "saldos",
    "Transferencia",
    "liquidacion_minima",
    "PagadoMiembro",
    "pagado_por_miembro",
    "Deuda",
    "Deudor",
    "crear_deuda",
    "deudas",
    "deudas_de",
    "deudores",
    "total_por_cobrar",
    "saldar_deuda",
    "borrar_deuda",
    "Presupuesto",
    "EstadoPresupuesto",
    "crear_presupuesto",
    "presupuestos",
    "borrar_presupuesto",
    "estado_presupuestos",
]

ESTADOS = ("borrador", "cerrado")
TIPOS_TRANSACCION = ("gasto", "ingreso")
TIPOS_CUENTA = ("corriente", "ahorro", "efectivo", "tarjeta")

# Nombres distintos de los fragmentos SQL de abajo a propósito: `_MONEDA` y
# `_FECHA` son trozos de DDL, y reutilizar el nombre deja el servicio llamando
# a `.match()` sobre una cadena.
_MONEDA_RE = re.compile(r"^[A-Z]{3}$")
_FECHA_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PERIODO_RE = re.compile(r"^\d{4}-\d{2}$")

_MONEDA = "CHECK (moneda GLOB '[A-Z][A-Z][A-Z]')"
_FECHA = "CHECK (fecha GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')"

_CUENTA = f"""
CREATE TABLE IF NOT EXISTS finance_cuenta (
    id         TEXT PRIMARY KEY,
    nombre     TEXT NOT NULL,
    tipo       TEXT NOT NULL DEFAULT 'corriente'
               CHECK (tipo IN ('corriente', 'ahorro', 'efectivo', 'tarjeta')),
    moneda     TEXT NOT NULL DEFAULT 'EUR' {_MONEDA},
    rev        INTEGER NOT NULL DEFAULT 1,
    deleted_at TEXT,
    creada     TEXT NOT NULL
);
"""

_CATEGORIA = """
CREATE TABLE IF NOT EXISTS finance_categoria (
    id         TEXT PRIMARY KEY,
    nombre     TEXT NOT NULL,
    tipo       TEXT NOT NULL CHECK (tipo IN ('gasto', 'ingreso')),
    padre_id   TEXT REFERENCES finance_categoria(id),
    rev        INTEGER NOT NULL DEFAULT 1,
    deleted_at TEXT
);
"""

_GRUPO = f"""
CREATE TABLE IF NOT EXISTS finance_grupo (
    id         TEXT PRIMARY KEY,
    nombre     TEXT NOT NULL UNIQUE,
    moneda     TEXT NOT NULL DEFAULT 'EUR' {_MONEDA},
    rev        INTEGER NOT NULL DEFAULT 1,
    deleted_at TEXT
);
"""

_MIEMBRO = """
CREATE TABLE IF NOT EXISTS finance_miembro (
    id         TEXT PRIMARY KEY,
    grupo_id   TEXT NOT NULL REFERENCES finance_grupo(id) ON DELETE CASCADE,
    nombre     TEXT NOT NULL,
    rev        INTEGER NOT NULL DEFAULT 1,
    deleted_at TEXT,
    UNIQUE (grupo_id, nombre)
);
"""

_TRANSACCION = f"""
CREATE TABLE IF NOT EXISTS finance_transaccion (
    id           TEXT PRIMARY KEY,
    cuenta_id    TEXT NOT NULL REFERENCES finance_cuenta(id),
    categoria_id TEXT REFERENCES finance_categoria(id),
    fecha        TEXT NOT NULL {_FECHA},
    tipo         TEXT NOT NULL CHECK (tipo IN ('gasto', 'ingreso')),
    importe      INTEGER NOT NULL CHECK (importe > 0),
    moneda       TEXT NOT NULL DEFAULT 'EUR' {_MONEDA},
    nota         TEXT NOT NULL DEFAULT '',
    clave        TEXT UNIQUE,
    rev          INTEGER NOT NULL DEFAULT 1,
    deleted_at   TEXT
);
"""

_GASTO = f"""
CREATE TABLE IF NOT EXISTS finance_gasto_compartido (
    id           TEXT PRIMARY KEY,
    grupo_id     TEXT NOT NULL REFERENCES finance_grupo(id),
    pagador_id   TEXT NOT NULL REFERENCES finance_miembro(id),
    categoria_id TEXT REFERENCES finance_categoria(id),
    fecha        TEXT NOT NULL {_FECHA},
    importe      INTEGER NOT NULL CHECK (importe > 0),
    moneda       TEXT NOT NULL DEFAULT 'EUR' {_MONEDA},
    estado       TEXT NOT NULL DEFAULT 'borrador'
                 CHECK (estado IN ('borrador', 'cerrado')),
    nota         TEXT NOT NULL DEFAULT '',
    clave        TEXT UNIQUE,
    rev          INTEGER NOT NULL DEFAULT 1,
    deleted_at   TEXT
);
"""

_REPARTO = """
CREATE TABLE IF NOT EXISTS finance_reparto (
    id         TEXT PRIMARY KEY,
    gasto_id   TEXT NOT NULL REFERENCES finance_gasto_compartido(id) ON DELETE CASCADE,
    miembro_id TEXT NOT NULL REFERENCES finance_miembro(id),
    importe    INTEGER NOT NULL CHECK (importe >= 0),
    UNIQUE (gasto_id, miembro_id)
);
"""

_LIQUIDACION = f"""
CREATE TABLE IF NOT EXISTS finance_liquidacion (
    id         TEXT PRIMARY KEY,
    grupo_id   TEXT NOT NULL REFERENCES finance_grupo(id),
    de_id      TEXT NOT NULL REFERENCES finance_miembro(id),
    a_id       TEXT NOT NULL REFERENCES finance_miembro(id),
    fecha      TEXT NOT NULL {_FECHA},
    importe    INTEGER NOT NULL CHECK (importe > 0),
    moneda     TEXT NOT NULL DEFAULT 'EUR' {_MONEDA},
    nota       TEXT NOT NULL DEFAULT '',
    rev        INTEGER NOT NULL DEFAULT 1,
    deleted_at TEXT,
    CHECK (de_id <> a_id)
);
"""

_PRESUPUESTO = f"""
CREATE TABLE IF NOT EXISTS finance_presupuesto (
    id           TEXT PRIMARY KEY,
    categoria_id TEXT NOT NULL REFERENCES finance_categoria(id),
    periodo      TEXT NOT NULL CHECK (periodo GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'),
    importe      INTEGER NOT NULL CHECK (importe > 0),
    moneda       TEXT NOT NULL DEFAULT 'EUR' {_MONEDA},
    rev          INTEGER NOT NULL DEFAULT 1,
    deleted_at   TEXT,
    UNIQUE (categoria_id, periodo)
);
"""

# --- Deuda personal: un préstamo, no un gasto compartido (S12) ---------------
#
# No tiene grupo, ni reparto, ni liquidación: yo pagué por otra persona y ella me
# debe el importe entero. Por eso vive en su propia tabla y no toca el reparto
# (S14).

_DEUDA = f"""
CREATE TABLE IF NOT EXISTS finance_deuda (
    id         TEXT PRIMARY KEY,
    persona    TEXT NOT NULL,
    concepto   TEXT NOT NULL DEFAULT '',
    importe    INTEGER NOT NULL CHECK (importe > 0),
    moneda     TEXT NOT NULL DEFAULT 'EUR' {_MONEDA},
    fecha      TEXT NOT NULL {_FECHA},
    saldada_at TEXT,
    clave      TEXT UNIQUE,
    rev        INTEGER NOT NULL DEFAULT 1,
    deleted_at TEXT
);
"""

_REGLA_CATEGORIA = """
CREATE TABLE IF NOT EXISTS finance_regla_categoria (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    patron       TEXT NOT NULL UNIQUE,
    categoria_id TEXT NOT NULL REFERENCES finance_categoria(id),
    tipo         TEXT NOT NULL DEFAULT 'gasto' CHECK (tipo IN ('gasto', 'ingreso')),
    creado_en    TEXT NOT NULL
);
"""


# --- Triggers: la invariante sum(reparto) = importe --------------------------

_REPARTO_CONGELADO = """
CREATE TRIGGER IF NOT EXISTS finance_reparto_{accion}_cerrado
BEFORE {accion} ON finance_reparto
WHEN (SELECT estado FROM finance_gasto_compartido
      WHERE id = {fila}.gasto_id) = 'cerrado'
BEGIN
    SELECT RAISE(ABORT, 'el gasto está cerrado: no se puede {texto} un reparto');
END;
"""

_CERRAR_EXIGE_SUMA = """
CREATE TRIGGER IF NOT EXISTS finance_gasto_cerrar_exige_suma
BEFORE UPDATE OF estado ON finance_gasto_compartido
WHEN NEW.estado = 'cerrado'
BEGIN
    SELECT RAISE(ABORT, 'el reparto no suma el importe del gasto')
    WHERE NEW.importe <> (
        SELECT COALESCE(SUM(importe), 0) FROM finance_reparto WHERE gasto_id = NEW.id
    );
END;
"""

_CERRADO_NO_CAMBIA_IMPORTE = """
CREATE TRIGGER IF NOT EXISTS finance_gasto_cerrado_no_cambia_importe
BEFORE UPDATE OF importe ON finance_gasto_compartido
WHEN OLD.estado = 'cerrado' AND NEW.importe <> OLD.importe
BEGIN
    SELECT RAISE(ABORT, 'el gasto está cerrado: no se puede cambiar el importe');
END;
"""

_CERRADO_NO_SE_BORRA = """
CREATE TRIGGER IF NOT EXISTS finance_gasto_cerrado_no_se_borra
BEFORE DELETE ON finance_gasto_compartido
WHEN OLD.estado = 'cerrado'
BEGIN
    SELECT RAISE(ABORT, 'el gasto está cerrado: no se borra, se marca deleted_at');
END;
"""

_TRIGGERS = [
    _REPARTO_CONGELADO.format(accion="INSERT", fila="NEW", texto="añadir"),
    _REPARTO_CONGELADO.format(accion="UPDATE", fila="OLD", texto="cambiar"),
    _REPARTO_CONGELADO.format(accion="DELETE", fila="OLD", texto="quitar"),
    _CERRAR_EXIGE_SUMA,
    _CERRADO_NO_CAMBIA_IMPORTE,
    _CERRADO_NO_SE_BORRA,
]

_INDICES = [
    "CREATE INDEX IF NOT EXISTS finance_transaccion_fecha ON finance_transaccion (fecha);",
    "CREATE INDEX IF NOT EXISTS finance_transaccion_cuenta ON finance_transaccion (cuenta_id);",
    "CREATE INDEX IF NOT EXISTS finance_transaccion_categoria ON finance_transaccion (categoria_id);",
    "CREATE INDEX IF NOT EXISTS finance_gasto_grupo ON finance_gasto_compartido (grupo_id, fecha);",
    "CREATE INDEX IF NOT EXISTS finance_gasto_estado ON finance_gasto_compartido (estado, deleted_at);",
    "CREATE INDEX IF NOT EXISTS finance_deuda_persona ON finance_deuda (persona, fecha);",
    "CREATE INDEX IF NOT EXISTS finance_deuda_abierta ON finance_deuda (saldada_at, deleted_at, fecha);",
]

TABLAS: list[str] = [
    _CUENTA,
    _CATEGORIA,
    _GRUPO,
    _MIEMBRO,
    _TRANSACCION,
    _GASTO,
    _REPARTO,
    _LIQUIDACION,
    _PRESUPUESTO,
    _DEUDA,
    _REGLA_CATEGORIA,
    *_TRIGGERS,
    *_INDICES,
]


# --- Errores y validación ----------------------------------------------------

class ErrorFinanzas(ValueError):
    """Una operación de Finance no tiene sentido con esos datos."""


def _texto(valor: object, campo: str) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise ErrorFinanzas(f"{campo} no puede estar vacío")
    return valor.strip()


def _moneda(valor: object) -> str:
    if not isinstance(valor, str) or not _MONEDA_RE.match(valor):
        raise ErrorFinanzas(
            f"moneda no válida: {valor!r}. Se espera un código de tres letras mayúsculas"
        )
    return valor


def _fecha(valor: object) -> str:
    if not isinstance(valor, str) or not _FECHA_RE.match(valor):
        raise ErrorFinanzas(f"fecha no válida: {valor!r}. Se espera AAAA-MM-DD")
    try:
        date.fromisoformat(valor)
    except ValueError:
        raise ErrorFinanzas(f"fecha no válida: {valor!r}. Ese día no existe") from None
    return valor


def _periodo(valor: object) -> str:
    """Periodo mensual `AAAA-MM`. Es la forma en la que se guarda y se compara."""
    if not isinstance(valor, str) or not _PERIODO_RE.match(valor):
        raise ErrorFinanzas(f"periodo no válido: {valor!r}. Se espera AAAA-MM")
    if not 1 <= int(valor[5:7]) <= 12:
        raise ErrorFinanzas(f"periodo no válido: {valor!r}. Ese mes no existe")
    return valor


def _importe(valor: object) -> int:
    """Importe en unidades menores, siempre positivo.

    El signo lo pone el tipo (`gasto` o `ingreso`), nunca el importe: un «gasto»
    de -5 sería un ingreso disfrazado, y dos formas de decir lo mismo acaban
    discrepando.
    """
    centimos = a_centimos(valor)
    if centimos <= 0:
        raise ErrorFinanzas(f"el importe tiene que ser mayor que cero, no {centimos}")
    return centimos


def _ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _insertar(conn, sql: str, parametros, *, duplicado: str):
    """Inserta traduciendo el choque de unicidad a un error de dominio.

    Una `UNIQUE` que revienta hacia fuera obliga a la interfaz a adivinar que el
    fallo era un nombre repetido. El llamante recibe `ErrorFinanzas` con un
    mensaje que puede enseñar tal cual.
    """
    try:
        cursor = conn.execute(sql, parametros)
    except sqlite3.IntegrityError as error:
        if "UNIQUE" in str(error):
            raise ErrorFinanzas(duplicado) from None
        raise
    conn.commit()
    return cursor


# --- Cuentas -----------------------------------------------------------------

@dataclass(frozen=True)
class Cuenta:
    id: str
    nombre: str
    tipo: str
    moneda: str
    saldo: int


def crear_cuenta(
    conn, nombre: str, tipo: str = "corriente", moneda: str = "EUR", creada: str | None = None
) -> str:
    nombre = _texto(nombre, "el nombre")
    if tipo not in TIPOS_CUENTA:
        raise ErrorFinanzas(f"tipo de cuenta no válido: {tipo!r}. Usá uno de {TIPOS_CUENTA}")
    moneda = _moneda(moneda)
    ident = ids.uuid7()
    conn.execute(
        "INSERT INTO finance_cuenta (id, nombre, tipo, moneda, creada) VALUES (?, ?, ?, ?, ?)",
        (ident, nombre, tipo, moneda, _fecha(creada) if creada else date.today().isoformat()),
    )
    conn.commit()
    return ident


def cuentas(conn, incluir_borradas: bool = False) -> list[Cuenta]:
    """Las cuentas con su saldo derivado.

    El saldo no se guarda: se calcula sumando ingresos y restando gastos. Una
    sola fuente de verdad, y corregir una transacción recalcula todo.
    """
    filtro = "" if incluir_borradas else "WHERE c.deleted_at IS NULL"
    filas = conn.execute(
        f"""
        SELECT c.id, c.nombre, c.tipo, c.moneda,
               COALESCE(SUM(CASE t.tipo WHEN 'ingreso' THEN t.importe
                                       ELSE -t.importe END), 0) AS saldo
        FROM finance_cuenta c
        LEFT JOIN finance_transaccion t
               ON t.cuenta_id = c.id AND t.deleted_at IS NULL
        {filtro}
        GROUP BY c.id
        ORDER BY c.nombre
        """
    ).fetchall()
    return [
        Cuenta(
            id=fila["id"],
            nombre=fila["nombre"],
            tipo=fila["tipo"],
            moneda=fila["moneda"],
            saldo=fila["saldo"],
        )
        for fila in filas
    ]


def borrar_cuenta(conn, cuenta_id: str) -> bool:
    cursor = conn.execute(
        "UPDATE finance_cuenta SET deleted_at=?, rev=rev+1 WHERE id=? AND deleted_at IS NULL",
        (_ahora(), cuenta_id),
    )
    conn.commit()
    return cursor.rowcount > 0


def _exigir_cuenta(conn, cuenta_id: str) -> None:
    fila = conn.execute(
        "SELECT 1 FROM finance_cuenta WHERE id=? AND deleted_at IS NULL", (cuenta_id,)
    ).fetchone()
    if not fila:
        raise ErrorFinanzas(f"la cuenta no existe o está borrada: {cuenta_id}")


def _moneda_de_cuenta(conn, cuenta_id: str) -> str:
    fila = conn.execute(
        "SELECT moneda FROM finance_cuenta WHERE id=?", (cuenta_id,)
    ).fetchone()
    return fila["moneda"]


# --- Categorías --------------------------------------------------------------

@dataclass(frozen=True)
class Categoria:
    id: str
    nombre: str
    tipo: str
    padre_id: str | None = None


def crear_categoria(conn, nombre: str, tipo: str, padre_id: str | None = None) -> str:
    nombre = _texto(nombre, "el nombre")
    if tipo not in TIPOS_TRANSACCION:
        raise ErrorFinanzas(f"tipo de categoría no válido: {tipo!r}. Usá uno de {TIPOS_TRANSACCION}")
    if padre_id is not None:
        fila = conn.execute(
            "SELECT 1 FROM finance_categoria WHERE id=? AND deleted_at IS NULL", (padre_id,)
        ).fetchone()
        if not fila:
            raise ErrorFinanzas(f"la categoría padre no existe: {padre_id}")
    ident = ids.uuid7()
    _insertar(
        conn,
        "INSERT INTO finance_categoria (id, nombre, tipo, padre_id) VALUES (?, ?, ?, ?)",
        (ident, nombre, tipo, padre_id),
        duplicado=f"ya existe una categoría con el nombre {nombre!r}",
    )
    return ident


def categorias(conn, tipo: str | None = None) -> list[Categoria]:
    sql = "SELECT id, nombre, tipo, padre_id FROM finance_categoria WHERE deleted_at IS NULL"
    parametros: list[object] = []
    if tipo is not None:
        sql += " AND tipo=?"
        parametros.append(tipo)
    sql += " ORDER BY nombre"
    return [
        Categoria(
            id=fila["id"],
            nombre=fila["nombre"],
            tipo=fila["tipo"],
            padre_id=fila["padre_id"],
        )
        for fila in conn.execute(sql, parametros).fetchall()
    ]


# --- Transacciones -----------------------------------------------------------

REGLAS_CATEGORIA: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("comida", ("cafe", "café", "desayuno", "comida", "cena", "almuerzo", "super", "mercadona", "lidl", "aldi", "carrefour", "pan", "burger", "pizza", "tapa", "restaurante", "bar ", "bocadillo", "fruta", "cerveza", "ensaladilla")),
    ("transporte", ("metro", "bus", "autobus", "autobús", "gasolina", "diesel", "uber", "cabify", "taxi", "renfe", "tren", "ave", "parking", "peaje", "bici", "coche")),
    ("suscripciones", ("netflix", "spotify", "icloud", "chatgpt", "claude", "gemini", "youtube", "amazon prime", "gym", "gimnasio", "suscrip", "dominio", "hosting")),
    ("estudios", ("libro", "curso", "master", "máster", "universidad", "fotocop", "apuntes", "matricula", "matrícula", "examen", "papeleria", "papelería")),
    ("salud", ("farmacia", "medico", "médico", "dentista", "fisio", "optica", "óptica", "hospital", "medicina")),
    ("hogar", ("alquiler", "luz", "agua", "internet", "fibra", "ikea", "limpieza", "ferreteria", "ferretería", "casa")),
    ("ocio", ("cine", "concierto", "juego", "steam", "copa", "fiesta", "entrada", "regalo", "ropa", "zapatillas")),
)


def _norm_cat(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", str(texto or "").strip())
    sin_tildes = "".join(c for c in norm if not unicodedata.combining(c))
    return " ".join(sin_tildes.split()).lower()


def deducir_nombre_categoria(nota: str, tipo: str = "gasto") -> str:
    """Deduce un nombre de categoría por palabras clave de la nota (A20)."""
    if tipo != "gasto" or not (nota or "").strip():
        return ""
    txt = f" {_norm_cat(nota)} "
    for cat, kws in REGLAS_CATEGORIA:
        if any(_norm_cat(k) in txt for k in kws):
            return cat
    return ""


def _asegurar_tabla_reglas(conn) -> None:
    from core import db

    db.asegurar_una_vez(conn, "finance_reglas_cat", lambda c: c.execute(_REGLA_CATEGORIA))


def guardar_regla_categoria(
    conn, patron: str, categoria_id: str, tipo: str = "gasto"
) -> dict:
    """Guarda o actualiza una regla aprendida `patron -> categoria_id`."""
    _asegurar_tabla_reglas(conn)
    patron_norm = _norm_cat(patron)
    if len(patron_norm) < 2:
        raise ErrorFinanzas("el patrón de regla necesita al menos 2 caracteres")
    if tipo not in TIPOS_TRANSACCION:
        raise ErrorFinanzas(f"tipo no válido: {tipo}")
    cat_limpia = (categoria_id or "").strip()
    cat = conn.execute(
        "SELECT id, nombre, tipo FROM finance_categoria WHERE id=? AND deleted_at IS NULL",
        (cat_limpia,),
    ).fetchone()
    if not cat:
        raise ErrorFinanzas(f"la categoría no existe: {cat_limpia}")
    if cat["tipo"] != tipo:
        raise ErrorFinanzas(f"esa categoría es de {cat['tipo']}, no de {tipo}")
    ahora = _ahora()
    conn.execute(
        """
        INSERT INTO finance_regla_categoria (patron, categoria_id, tipo, creado_en)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(patron) DO UPDATE SET
            categoria_id = excluded.categoria_id,
            tipo = excluded.tipo,
            creado_en = excluded.creado_en
        """,
        (patron_norm, cat_limpia, tipo, ahora),
    )
    conn.commit()
    fila = conn.execute(
        "SELECT id, patron, categoria_id, tipo, creado_en FROM finance_regla_categoria WHERE patron=?",
        (patron_norm,),
    ).fetchone()
    return {
        "id": int(fila["id"]),
        "patron": fila["patron"],
        "categoria_id": fila["categoria_id"],
        "categoria_nombre": cat["nombre"],
        "tipo": fila["tipo"],
        "creado_en": fila["creado_en"],
    }


def listar_reglas_categoria(conn) -> list[dict]:
    """Lista las reglas aprendidas ordenadas de más específica a más general."""
    _asegurar_tabla_reglas(conn)
    filas = conn.execute(
        """
        SELECT r.id, r.patron, r.categoria_id, COALESCE(c.nombre, '') AS categoria_nombre,
               r.tipo, r.creado_en
        FROM finance_regla_categoria r
        LEFT JOIN finance_categoria c ON c.id = r.categoria_id
        ORDER BY LENGTH(r.patron) DESC, r.id DESC
        """
    ).fetchall()
    return [
        {
            "id": int(f["id"]),
            "patron": f["patron"],
            "categoria_id": f["categoria_id"],
            "categoria_nombre": f["categoria_nombre"],
            "tipo": f["tipo"],
            "creado_en": f["creado_en"],
        }
        for f in filas
    ]


def deducir_categoria(conn, nota: str, tipo: str = "gasto") -> str | None:
    """Devuelve el `categoria_id` existente que mejor encaja con `nota`, o None.

    Prioriza reglas aprendidas en `finance_regla_categoria` antes que `REGLAS_CATEGORIA`.
    """
    nota_norm = _norm_cat(nota)
    if nota_norm:
        try:
            reglas = conn.execute(
                """
                SELECT r.patron, r.categoria_id
                FROM finance_regla_categoria r
                JOIN finance_categoria c ON c.id = r.categoria_id
                WHERE r.tipo = ? AND c.deleted_at IS NULL
                ORDER BY LENGTH(r.patron) DESC, r.id DESC
                """,
                (tipo,),
            ).fetchall()
            for r in reglas:
                if r["patron"] and r["patron"] in nota_norm:
                    return r["categoria_id"]
        except sqlite3.OperationalError:
            pass

    nombre_sugerido = deducir_nombre_categoria(nota, tipo=tipo)
    if not nombre_sugerido:
        return None
    objetivo = _norm_cat(nombre_sugerido)
    for cat in categorias(conn, tipo=tipo):
        if _norm_cat(cat.nombre) == objetivo:
            return cat.id
    return None


def cambiar_categoria_transaccion(
    conn, transaccion_id: str, categoria_id: str | None, *, aprender: bool = False
) -> None:
    """Cambia la categoría de una transacción ya registrada (A20)."""
    fila = conn.execute(
        "SELECT id, tipo, nota FROM finance_transaccion WHERE id=? AND deleted_at IS NULL",
        (transaccion_id,),
    ).fetchone()
    if not fila:
        raise ErrorFinanzas(f"la transacción no existe: {transaccion_id}")

    cat_limpia = (categoria_id or "").strip() or None
    if cat_limpia is not None:
        cat = conn.execute(
            "SELECT tipo FROM finance_categoria WHERE id=? AND deleted_at IS NULL",
            (cat_limpia,),
        ).fetchone()
        if not cat:
            raise ErrorFinanzas(f"la categoría no existe: {cat_limpia}")
        if cat["tipo"] != fila["tipo"]:
            raise ErrorFinanzas(
                f"esa categoría es de {cat['tipo']}, no de {fila['tipo']}"
            )

    conn.execute(
        "UPDATE finance_transaccion SET categoria_id=?, rev=rev+1 WHERE id=?",
        (cat_limpia, transaccion_id),
    )
    if aprender and cat_limpia is not None:
        nota_norm = _norm_cat(fila["nota"] or "")
        if len(nota_norm) >= 2:
            guardar_regla_categoria(conn, nota_norm, cat_limpia, tipo=fila["tipo"])
            return
    conn.commit()


@dataclass(frozen=True)
class Transaccion:
    id: str
    cuenta_id: str
    categoria_id: str | None
    fecha: str
    tipo: str
    importe: int
    moneda: str
    nota: str = ""


def registrar(
    conn,
    cuenta_id: str,
    fecha: str,
    tipo: str,
    importe: object,
    categoria_id: str | None = None,
    moneda: str | None = None,
    nota: str = "",
    clave: str | None = None,
    auto_categorizar: bool = False,
) -> bool:
    """Registra una transacción. Devuelve False si la clave ya estaba.

    La idempotencia va por `clave`: el mismo mensaje de Telegram entregado dos
    veces no registra dos gastos. Sin clave, dos gastos iguales son dos gastos,
    porque dos cafés de 1,50 el mismo día son dos cafés.
    """
    if tipo not in TIPOS_TRANSACCION:
        raise ErrorFinanzas(f"tipo no válido: {tipo!r}. Usá uno de {TIPOS_TRANSACCION}")
    fecha = _fecha(fecha)
    centimos = _importe(importe)
    _exigir_cuenta(conn, cuenta_id)
    if categoria_id is None and auto_categorizar and nota:
        categoria_id = deducir_categoria(conn, nota, tipo=tipo)
    if categoria_id is not None:
        fila = conn.execute(
            "SELECT 1 FROM finance_categoria WHERE id=? AND deleted_at IS NULL", (categoria_id,)
        ).fetchone()
        if not fila:
            raise ErrorFinanzas(f"la categoría no existe: {categoria_id}")
    moneda = _moneda(moneda) if moneda is not None else _moneda_de_cuenta(conn, cuenta_id)

    cursor = conn.execute(
        """INSERT INTO finance_transaccion
           (id, cuenta_id, categoria_id, fecha, tipo, importe, moneda, nota, clave)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(clave) DO NOTHING""",
        (ids.uuid7(), cuenta_id, categoria_id, fecha, tipo, centimos, moneda, nota, clave),
    )
    conn.commit()
    return cursor.rowcount > 0


def transacciones(
    conn,
    desde: str | None = None,
    hasta: str | None = None,
    cuenta_id: str | None = None,
    categoria_id: str | None = None,
) -> list[Transaccion]:
    sql = [
        "SELECT id, cuenta_id, categoria_id, fecha, tipo, importe, moneda, nota",
        "FROM finance_transaccion WHERE deleted_at IS NULL",
    ]
    parametros: list[object] = []
    if desde is not None:
        sql.append("AND fecha >= ?")
        parametros.append(_fecha(desde))
    if hasta is not None:
        sql.append("AND fecha <= ?")
        parametros.append(_fecha(hasta))
    if cuenta_id is not None:
        sql.append("AND cuenta_id = ?")
        parametros.append(cuenta_id)
    if categoria_id is not None:
        sql.append("AND categoria_id = ?")
        parametros.append(categoria_id)
    sql.append("ORDER BY fecha, id")

    return [
        Transaccion(
            id=fila["id"],
            cuenta_id=fila["cuenta_id"],
            categoria_id=fila["categoria_id"],
            fecha=fila["fecha"],
            tipo=fila["tipo"],
            importe=fila["importe"],
            moneda=fila["moneda"],
            nota=fila["nota"],
        )
        for fila in conn.execute(" ".join(sql), parametros).fetchall()
    ]


def saldo(conn, cuenta_id: str) -> int:
    fila = conn.execute(
        """SELECT COALESCE(SUM(CASE tipo WHEN 'ingreso' THEN importe
                                     ELSE -importe END), 0) AS saldo
           FROM finance_transaccion
           WHERE cuenta_id=? AND deleted_at IS NULL""",
        (cuenta_id,),
    ).fetchone()
    return fila["saldo"]


@dataclass(frozen=True)
class GastoCategoria:
    """Gasto de un mes, una entrada por moneda y categoría.

    Lleva la moneda porque las monedas no se suman: 100 EUR de comida y 100 USD
    de comida son dos gastos distintos, no 200 de nada. `categoria_id` vacío es
    «sin categoría».
    """

    moneda: str
    categoria_id: str
    total: int


def gasto_por_categoria(conn, periodo: str) -> list[GastoCategoria]:
    """Gasto del mes agrupado por moneda y categoría.

    Sustituye a `total_por_categoria`, que sumaba todas las divisas en un solo
    número: sumar euros con dólares no da dinero de ninguna de las dos, y este
    módulo no convierte (las tasas viven en Markets y ADR 003 prohíbe el import
    cruzado). El orden es moneda y categoría para que la lista sea reproducible.
    """
    periodo = _periodo(periodo)
    filas = conn.execute(
        """SELECT moneda, COALESCE(categoria_id, '') AS categoria_id,
                  SUM(importe) AS total
           FROM finance_transaccion
           WHERE tipo='gasto' AND deleted_at IS NULL AND substr(fecha, 1, 7) = ?
           GROUP BY moneda, COALESCE(categoria_id, '')
           ORDER BY moneda, categoria_id""",
        (periodo,),
    ).fetchall()
    return [
        GastoCategoria(
            moneda=fila["moneda"], categoria_id=fila["categoria_id"], total=fila["total"]
        )
        for fila in filas
    ]


def total_mes(conn, periodo: str) -> dict[str, dict[str, int]]:
    """Ingresos, gastos y neto del mes, una entrada por moneda.

    Las monedas **no se suman**. Este módulo no convierte: las tasas de cambio
    viven en Markets y ADR 003 prohíbe los imports cruzados, así que sumar 100
    EUR con 100 USD daría un número que no es dinero de ninguna de las dos. Cada
    divisa vuelve en su propia entrada, con las mismas claves de siempre, y quien
    muestre el total decide si las enseña por separado o no las enseña.

    Un mes sin movimientos devuelve un diccionario vacío: no hay ninguna moneda
    de la que decir nada.
    """
    filas = conn.execute(
        """SELECT moneda,
                  COALESCE(SUM(CASE tipo WHEN 'ingreso' THEN importe ELSE 0 END), 0) AS ingresos,
                  COALESCE(SUM(CASE tipo WHEN 'gasto'   THEN importe ELSE 0 END), 0) AS gastos
           FROM finance_transaccion
           WHERE deleted_at IS NULL AND substr(fecha, 1, 7) = ?
           GROUP BY moneda
           ORDER BY moneda""",
        (periodo,),
    ).fetchall()
    return {
        fila["moneda"]: {
            "ingresos": fila["ingresos"],
            "gastos": fila["gastos"],
            "neto": fila["ingresos"] - fila["gastos"],
        }
        for fila in filas
    }


# --- Los gráficos: la parte de un total y cómo se compara -------------------
#
# A14: «En avaricia me falta gráficos». Las tres lecturas de abajo salen de datos
# que ya están guardados; si una no se puede construir, el servicio devuelve una
# lista vacía y la pantalla dice por qué en vez de dibujar un cero inventado.
#
# La proporción se calcula con enteros y se trunca hacia abajo: un porcentaje no
# necesita coma flotante, y truncar deja la suma de las porciones por debajo de
# 100, que es lo único honesto cuando ninguna se redondea hacia arriba. El
# importe exacto va siempre al lado, así que la décima que falta no esconde nada.

# La rampa de series del sistema: `.serie-1` … `.serie-6` (tokens.css). Con más
# porciones que series los colores se repiten; el nombre y el importe escritos en
# cada fila son los que identifican la porción, nunca el color.
_SERIES = 6


def _decimas(parte: int, total: int) -> int:
    """La parte sobre el total, en décimas de punto y truncada hacia abajo."""
    return 0 if total <= 0 else parte * 1000 // total


def _porcentaje(decimas: int) -> str:
    """«42,7»: el porcentaje para leer, con coma decimal."""
    return f"{decimas // 10},{decimas % 10}"


def _ancho(decimas: int) -> str:
    """«42.7»: el mismo número para el `width` del CSS, que quiere punto."""
    return f"{decimas // 10}.{decimas % 10}"


@dataclass(frozen=True)
class PorcionGasto:
    """Una categoría dentro del gasto del mes: importe, proporción y ancho.

    `porcentaje` es sobre el gasto de **su** moneda y `ancho` es lo mismo, ya
    formateado para el `width` de la barra apilada. `serie` es el número de la
    rampa de series, por orden de peso.
    """

    categoria_id: str
    nombre: str
    total: int
    porcentaje: str
    ancho: str
    serie: int


@dataclass(frozen=True)
class RepartoGasto:
    """El gasto de un mes partido por categoría, en una sola moneda."""

    moneda: str
    total: int
    porciones: list[PorcionGasto]


def reparto_gasto_por_categoria(conn, periodo: str) -> list[RepartoGasto]:
    """El gasto del mes partido por categoría, con su proporción real.

    Una entrada por moneda —las monedas no se suman, igual que en `total_mes`— y
    dentro, las categorías de mayor a menor gasto. La proporción es sobre el
    gasto de **esa** moneda, que es el único total del que cada porción es parte.

    `gasto_por_categoria` ya hace la suma: acá sólo se agrupa, se ordena y se
    calcula la parte. El gasto de una transacción sin categoría se llama «Sin
    categoría» y entra en el reparto como una porción más: es dinero real, y
    dejarlo fuera del gráfico escondería justo lo que hay que reclasificar.
    """
    periodo = _periodo(periodo)
    nombres = {
        fila["id"]: fila["nombre"]
        for fila in conn.execute("SELECT id, nombre FROM finance_categoria").fetchall()
    }

    por_moneda: dict[str, list[GastoCategoria]] = {}
    for gasto in gasto_por_categoria(conn, periodo):
        por_moneda.setdefault(gasto.moneda, []).append(gasto)

    repartos = []
    for moneda in sorted(por_moneda):
        gastos = sorted(
            por_moneda[moneda], key=lambda gasto: (-gasto.total, gasto.categoria_id)
        )
        total = sum(gasto.total for gasto in gastos)
        porciones = []
        for indice, gasto in enumerate(gastos):
            decimas = _decimas(gasto.total, total)
            porciones.append(
                PorcionGasto(
                    categoria_id=gasto.categoria_id,
                    nombre=nombres.get(gasto.categoria_id, "Sin categoría"),
                    total=gasto.total,
                    porcentaje=_porcentaje(decimas),
                    ancho=_ancho(decimas),
                    serie=indice % _SERIES + 1,
                )
            )
        repartos.append(RepartoGasto(moneda=moneda, total=total, porciones=porciones))
    return repartos


@dataclass(frozen=True)
class MesGasto:
    """El gasto de un mes dentro de la ventana de la tendencia.

    `porcentaje` es sobre el gasto de toda la ventana y `ancho` sobre el mes
    mayor, que es el que llena la barra: comparar contra el total dejaría todas
    las barras cortas y el mes más alto no se vería.
    """

    periodo: str
    total: int
    porcentaje: str
    ancho: str


@dataclass(frozen=True)
class SerieMes:
    """La tendencia de una moneda: un mes por entrada, del más viejo al actual."""

    moneda: str
    total: int
    meses: list[MesGasto]


@dataclass(frozen=True)
class Tendencia:
    """Los meses que la base cubre y una serie por moneda con gasto.

    `meses` puede tener un solo mes: entonces no hay tendencia que dibujar y la
    pantalla lo dice con ese mes. Una lista vacía es que no hay ningún
    movimiento guardado.
    """

    meses: list[str]
    series: list[SerieMes]


def _ventana(periodo_hasta: str, meses: int) -> list[str]:
    """Los `meses` periodos que acaban en `periodo_hasta`, del viejo al actual."""
    anio, mes = int(periodo_hasta[:4]), int(periodo_hasta[5:7])
    periodos = []
    for _ in range(meses):
        periodos.append(f"{anio:04d}-{mes:02d}")
        mes -= 1
        if mes == 0:
            anio, mes = anio - 1, 12
    return list(reversed(periodos))


def gasto_por_mes(conn, meses: int = 6, hasta: str | None = None) -> Tendencia:
    """El gasto de cada mes de la ventana, para leer la tendencia.

    Una serie por moneda: las monedas no se suman, igual que en `total_mes`. La
    ventana son los `meses` meses que acaban en `hasta` (por defecto, el mes en
    curso), pero **sólo se devuelven los meses que la base cubre**: desde el mes
    del primer movimiento guardado. Un mes anterior a ese no se pinta como cero,
    porque no consta que se gastara nada — no consta nada.

    Dentro de lo cubierto, un mes sin gasto sí es un cero de verdad y va con su
    barra vacía: el usuario usaba la app y no gastó.
    """
    if meses < 2:
        raise ErrorFinanzas("una tendencia necesita al menos dos meses")
    periodo_hasta = (
        _periodo(hasta) if hasta is not None else date.today().strftime("%Y-%m")
    )
    ventana = _ventana(periodo_hasta, meses)

    primera = conn.execute(
        "SELECT MIN(fecha) AS primera FROM finance_transaccion WHERE deleted_at IS NULL"
    ).fetchone()["primera"]
    if primera is None:
        return Tendencia(meses=[], series=[])

    cubiertos = [periodo for periodo in ventana if periodo >= primera[:7]]
    if not cubiertos:
        return Tendencia(meses=[], series=[])

    filas = conn.execute(
        """SELECT moneda, substr(fecha, 1, 7) AS periodo, SUM(importe) AS total
           FROM finance_transaccion
           WHERE tipo='gasto' AND deleted_at IS NULL
             AND substr(fecha, 1, 7) BETWEEN ? AND ?
           GROUP BY moneda, periodo
           ORDER BY moneda, periodo""",
        (cubiertos[0], cubiertos[-1]),
    ).fetchall()
    por_moneda: dict[str, dict[str, int]] = {}
    for fila in filas:
        por_moneda.setdefault(fila["moneda"], {})[fila["periodo"]] = fila["total"]

    series = []
    for moneda in sorted(por_moneda):
        totales = [por_moneda[moneda].get(periodo, 0) for periodo in cubiertos]
        total = sum(totales)
        mayor = max(totales)
        series.append(
            SerieMes(
                moneda=moneda,
                total=total,
                meses=[
                    MesGasto(
                        periodo=periodo,
                        total=gasto,
                        porcentaje=_porcentaje(_decimas(gasto, total)),
                        ancho=_ancho(_decimas(gasto, mayor)),
                    )
                    for periodo, gasto in zip(cubiertos, totales)
                ],
            )
        )
    return Tendencia(meses=cubiertos, series=series)


def borrar_transaccion(conn, transaccion_id: str) -> bool:
    """Borrado suave: sale de los totales, pero no se pierde la historia."""
    cursor = conn.execute(
        """UPDATE finance_transaccion SET deleted_at=?, rev=rev+1
           WHERE id=? AND deleted_at IS NULL""",
        (_ahora(), transaccion_id),
    )
    conn.commit()
    return cursor.rowcount > 0


# --- Grupos y miembros -------------------------------------------------------
#
# El grupo fija la moneda (S1: «moneda por grupo») y el reparto se hace entre sus
# miembros. Ni el pagador ni el repartido pueden ser de otro grupo: un gasto no
# cruza grupos, porque entonces la moneda y la suma dejarían de significar lo
# mismo para todos.

@dataclass(frozen=True)
class Grupo:
    id: str
    nombre: str
    moneda: str


@dataclass(frozen=True)
class Miembro:
    id: str
    grupo_id: str
    nombre: str


def crear_grupo(conn, nombre: str, moneda: str = "EUR") -> str:
    nombre = _texto(nombre, "el nombre")
    moneda = _moneda(moneda)
    ident = ids.uuid7()
    _insertar(
        conn,
        "INSERT INTO finance_grupo (id, nombre, moneda) VALUES (?, ?, ?)",
        (ident, nombre, moneda),
        duplicado=f"ya existe un grupo con el nombre {nombre!r}",
    )
    return ident


def grupos(conn) -> list[Grupo]:
    return [
        Grupo(id=fila["id"], nombre=fila["nombre"], moneda=fila["moneda"])
        for fila in conn.execute(
            """SELECT id, nombre, moneda FROM finance_grupo
               WHERE deleted_at IS NULL
               ORDER BY nombre"""
        ).fetchall()
    ]


def _exigir_grupo(conn, grupo_id: str) -> None:
    fila = conn.execute(
        "SELECT 1 FROM finance_grupo WHERE id=? AND deleted_at IS NULL", (grupo_id,)
    ).fetchone()
    if not fila:
        raise ErrorFinanzas(f"el grupo no existe o está borrado: {grupo_id}")


def _moneda_de_grupo(conn, grupo_id: str) -> str:
    fila = conn.execute(
        "SELECT moneda FROM finance_grupo WHERE id=?", (grupo_id,)
    ).fetchone()
    return fila["moneda"]


def crear_miembro(conn, grupo_id: str, nombre: str) -> str:
    nombre = _texto(nombre, "el nombre")
    _exigir_grupo(conn, grupo_id)
    ident = ids.uuid7()
    _insertar(
        conn,
        "INSERT INTO finance_miembro (id, grupo_id, nombre) VALUES (?, ?, ?)",
        (ident, grupo_id, nombre),
        duplicado=f"ya hay un miembro llamado {nombre!r} en ese grupo",
    )
    return ident


def miembros(conn, grupo_id: str) -> list[Miembro]:
    return [
        Miembro(id=fila["id"], grupo_id=fila["grupo_id"], nombre=fila["nombre"])
        for fila in conn.execute(
            """SELECT id, grupo_id, nombre FROM finance_miembro
               WHERE grupo_id=? AND deleted_at IS NULL
               ORDER BY nombre""",
            (grupo_id,),
        ).fetchall()
    ]


def _exigir_miembro(conn, grupo_id: str, miembro_id: str) -> None:
    """El miembro tiene que existir y ser de ese grupo."""
    fila = conn.execute(
        """SELECT 1 FROM finance_miembro
           WHERE id=? AND grupo_id=? AND deleted_at IS NULL""",
        (miembro_id, grupo_id),
    ).fetchone()
    if not fila:
        raise ErrorFinanzas(f"el miembro no existe o no es del grupo: {miembro_id}")


# --- Gasto compartido --------------------------------------------------------

@dataclass(frozen=True)
class Gasto:
    id: str
    grupo_id: str
    pagador_id: str
    categoria_id: str | None
    fecha: str
    importe: int
    moneda: str
    estado: str
    nota: str = ""


_COLUMNAS_GASTO = (
    "id, grupo_id, pagador_id, categoria_id, fecha, importe, moneda, estado, nota"
)


def _gasto_de_fila(fila) -> Gasto:
    return Gasto(
        id=fila["id"],
        grupo_id=fila["grupo_id"],
        pagador_id=fila["pagador_id"],
        categoria_id=fila["categoria_id"],
        fecha=fila["fecha"],
        importe=fila["importe"],
        moneda=fila["moneda"],
        estado=fila["estado"],
        nota=fila["nota"],
    )


def crear_gasto_compartido(
    conn,
    grupo_id: str,
    pagador_id: str,
    fecha: str,
    importe: object,
    categoria_id: str | None = None,
    nota: str = "",
    clave: str | None = None,
) -> str | None:
    """Crea un gasto compartido en `borrador`. Devuelve None si la clave ya estaba.

    Nace en borrador porque los repartos se cargan después, y la invariante
    `sum(reparto) = importe` sólo se exige al cerrar. La idempotencia va por
    `clave`, igual que en `registrar`: el mismo mensaje de Telegram entregado dos
    veces no crea dos gastos.

    La moneda no se pasa: la fija el grupo, y este módulo no convierte.
    """
    _exigir_grupo(conn, grupo_id)
    _exigir_miembro(conn, grupo_id, pagador_id)
    fecha = _fecha(fecha)
    centimos = _importe(importe)
    if categoria_id is not None:
        fila = conn.execute(
            "SELECT 1 FROM finance_categoria WHERE id=? AND deleted_at IS NULL", (categoria_id,)
        ).fetchone()
        if not fila:
            raise ErrorFinanzas(f"la categoría no existe: {categoria_id}")
    moneda = _moneda_de_grupo(conn, grupo_id)

    ident = ids.uuid7()
    cursor = conn.execute(
        """INSERT INTO finance_gasto_compartido
           (id, grupo_id, pagador_id, categoria_id, fecha, importe, moneda, nota, clave)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(clave) DO NOTHING""",
        (ident, grupo_id, pagador_id, categoria_id, fecha, centimos, moneda, nota, clave),
    )
    conn.commit()
    return ident if cursor.rowcount > 0 else None


def repartir_gasto(conn, gasto_id: str, partes: dict[str, int]) -> None:
    """Carga los repartos de un gasto en borrador.

    `partes` va de id de miembro a importe en unidades menores. La suma tiene que
    ser exactamente el importe del gasto (S2); la base lo vuelve a exigir al
    cerrar, así que esto es el mensaje claro, no la única defensa.
    """
    fila = conn.execute(
        "SELECT grupo_id, importe, estado FROM finance_gasto_compartido WHERE id=?",
        (gasto_id,),
    ).fetchone()
    if not fila:
        raise ErrorFinanzas(f"el gasto compartido no existe: {gasto_id}")
    if fila["estado"] != "borrador":
        raise ErrorFinanzas(
            f"el gasto está {fila['estado']}: sólo se reparte en borrador"
        )
    if not isinstance(partes, dict) or not partes:
        raise ErrorFinanzas("hace falta al menos una parte para repartir el gasto")

    for miembro_id, centimos in partes.items():
        if isinstance(centimos, bool) or not isinstance(centimos, int):
            raise ErrorFinanzas(
                f"la parte de {miembro_id} tiene que ser un entero de unidades "
                f"menores, no {centimos!r}"
            )
        if centimos < 0:
            raise ErrorFinanzas(
                f"la parte de {miembro_id} es negativa: {centimos}. "
                "Un reparto no admite importes negativos"
            )

    total = sum(partes.values())
    if total != fila["importe"]:
        raise ErrorFinanzas(
            f"el reparto suma {total} y el gasto es de {fila['importe']}: "
            "la suma no cuadra"
        )

    for miembro_id in partes:
        _exigir_miembro(conn, fila["grupo_id"], miembro_id)

    conn.executemany(
        """INSERT INTO finance_reparto (id, gasto_id, miembro_id, importe)
           VALUES (?, ?, ?, ?)""",
        [
            (ids.uuid7(), gasto_id, miembro_id, centimos)
            for miembro_id, centimos in partes.items()
        ],
    )
    conn.commit()


def repartir_gasto_igual(conn, gasto_id: str, participantes: Sequence[str]) -> None:
    """Reparte el gasto a partes iguales entre los participantes elegidos (S6).

    `participantes` son los ids de los miembros que comparten **este** gasto, no
    todos los del grupo: en una cena de cinco puede haber pagado uno y cenado
    tres. El reparto va por `core.money.repartir_igual`, así que los céntimos
    sobrantes van por el mayor resto y las partes suman exactamente el importe
    (S2). El céntimo de un empate cae en el primero de la lista, que es el orden
    en que llegan los participantes.

    No cierra el gasto: `cerrar_gasto` es un paso aparte y hasta entonces el
    gasto no cuenta en los saldos.
    """
    fila = conn.execute(
        "SELECT grupo_id, importe, estado FROM finance_gasto_compartido WHERE id=?",
        (gasto_id,),
    ).fetchone()
    if not fila:
        raise ErrorFinanzas(f"el gasto compartido no existe: {gasto_id}")
    if fila["estado"] != "borrador":
        raise ErrorFinanzas(
            f"el gasto está {fila['estado']}: sólo se reparte en borrador"
        )

    lista = list(participantes)
    if not lista:
        raise ErrorFinanzas("hace falta al menos un participante para repartir el gasto")
    if len(set(lista)) != len(lista):
        raise ErrorFinanzas(
            "hay un participante repetido: cada uno comparte el gasto una sola vez"
        )
    for miembro_id in lista:
        _exigir_miembro(conn, fila["grupo_id"], miembro_id)

    # Un gasto se reparte una vez. Sin esta comprobación el choque de la UNIQUE
    # saldría como IntegrityError a medio escribir, que la pantalla no sabe leer.
    if conn.execute(
        "SELECT 1 FROM finance_reparto WHERE gasto_id=?", (gasto_id,)
    ).fetchone():
        raise ErrorFinanzas(f"el gasto ya tiene un reparto cargado: {gasto_id}")

    importes = repartir_igual(fila["importe"], len(lista))
    conn.executemany(
        """INSERT INTO finance_reparto (id, gasto_id, miembro_id, importe)
           VALUES (?, ?, ?, ?)""",
        [
            (ids.uuid7(), gasto_id, miembro_id, importe)
            for miembro_id, importe in zip(lista, importes, strict=True)
        ],
    )
    conn.commit()


def cerrar_gasto(conn, gasto_id: str) -> None:
    """Cierra el gasto: desde aquí cuenta en los saldos y sus repartos se congelan.

    La suma no se valida aquí a propósito. La invariante la sostiene el trigger
    de la base (S6, decisión L3), y comprobarla también en Python daría dos
    definiciones de la misma regla, que es justo lo que se quería evitar.
    """
    cursor = conn.execute(
        """UPDATE finance_gasto_compartido SET estado='cerrado', rev=rev+1
           WHERE id=? AND estado='borrador'""",
        (gasto_id,),
    )
    conn.commit()
    if cursor.rowcount == 0:
        raise ErrorFinanzas(f"el gasto no existe o ya no está en borrador: {gasto_id}")


def gasto_compartido(conn, gasto_id: str) -> Gasto:
    fila = conn.execute(
        f"SELECT {_COLUMNAS_GASTO} FROM finance_gasto_compartido WHERE id=?", (gasto_id,)
    ).fetchone()
    if not fila:
        raise ErrorFinanzas(f"el gasto compartido no existe: {gasto_id}")
    return _gasto_de_fila(fila)


def gastos_compartidos(conn, grupo_id: str) -> list[Gasto]:
    return [
        _gasto_de_fila(fila)
        for fila in conn.execute(
            f"""SELECT {_COLUMNAS_GASTO} FROM finance_gasto_compartido
                WHERE grupo_id=? AND deleted_at IS NULL
                ORDER BY fecha, id""",
            (grupo_id,),
        ).fetchall()
    ]


@dataclass(frozen=True)
class PagadoMiembro:
    """Lo que puso una persona en el grupo, y cuánto es del total.

    `porcentaje` es sobre lo que puso el grupo entero y `ancho` sobre quien más
    puso, que es el que llena la barra.
    """

    miembro_id: str
    nombre: str
    total: int
    porcentaje: str
    ancho: str


def pagado_por_miembro(conn, grupo_id: str) -> list[PagadoMiembro]:
    """Cuánto puso cada persona del grupo, en los gastos cerrados.

    Sólo cerrados: un borrador todavía no es un gasto y no suma en el total del
    grupo, así que tampoco puede sumar acá — el gráfico y la cabecera tienen que
    decir lo mismo. Entra todo el mundo, aunque haya puesto cero: «no puso nada»
    es un dato del grupo, no una ausencia, y esconderlo dejaría el reparto sin
    una de sus partes.

    El orden es de mayor a menor, con el nombre para desempatar, así que la
    pantalla es la misma en cada visita.
    """
    _exigir_grupo(conn, grupo_id)
    pagado = {
        fila["pagador_id"]: fila["total"]
        for fila in conn.execute(
            """SELECT pagador_id, SUM(importe) AS total
               FROM finance_gasto_compartido
               WHERE grupo_id=? AND estado='cerrado' AND deleted_at IS NULL
               GROUP BY pagador_id""",
            (grupo_id,),
        ).fetchall()
    }
    total = sum(pagado.values())
    mayor = max(pagado.values(), default=0)

    filas = [
        PagadoMiembro(
            miembro_id=miembro.id,
            nombre=miembro.nombre,
            total=pagado.get(miembro.id, 0),
            porcentaje=_porcentaje(_decimas(pagado.get(miembro.id, 0), total)),
            ancho=_ancho(_decimas(pagado.get(miembro.id, 0), mayor)),
        )
        for miembro in miembros(conn, grupo_id)
    ]
    return sorted(filas, key=lambda fila: (-fila.total, fila.nombre))


@dataclass(frozen=True)
class Parte:
    """Lo que le toca a una persona en un gasto concreto."""

    miembro_id: str
    nombre: str
    importe: int


def partes(conn, gasto_id: str) -> list[Parte]:
    """Las partes de un gasto, ordenadas por nombre.

    Los importes son exactos y suman el importe del gasto (S2). El orden es por
    nombre porque es el que se lee en la pantalla y así no depende del orden en
    que se cargaron los repartos.
    """
    if not conn.execute(
        "SELECT 1 FROM finance_gasto_compartido WHERE id=?", (gasto_id,)
    ).fetchone():
        raise ErrorFinanzas(f"el gasto compartido no existe: {gasto_id}")
    return [
        Parte(
            miembro_id=fila["miembro_id"],
            nombre=fila["nombre"],
            importe=fila["importe"],
        )
        for fila in conn.execute(
            """SELECT r.miembro_id, m.nombre, r.importe
               FROM finance_reparto r
               JOIN finance_miembro m ON m.id = r.miembro_id
               WHERE r.gasto_id=?
               ORDER BY m.nombre""",
            (gasto_id,),
        ).fetchall()
    ]


def reparto_desigual(conn, gasto_id: str) -> bool:
    """Dice si las partes no son todas iguales.

    Cuando lo son, la pantalla puede decir «cada uno paga X» sin mentir. Cuando
    no, esa frase es una aproximación y hay que marcarla: el céntimo se redondea
    en pantalla, nunca en el dato.
    """
    return len({parte.importe for parte in partes(conn, gasto_id)}) > 1


# --- Liquidaciones -----------------------------------------------------------

@dataclass(frozen=True)
class Liquidacion:
    id: str
    de_id: str
    a_id: str
    fecha: str
    importe: int
    nota: str = ""


def liquidar(
    conn, grupo_id: str, de_id: str, a_id: str, fecha: str, importe: object, nota: str = ""
) -> str:
    """Registra un pago de un miembro a otro. No genera gasto (S4).

    Una liquidación sólo mueve el pendiente: el dinero ya se gastó cuando se
    registró el gasto compartido, y contarlo otra vez sería contarlo dos veces.
    """
    _exigir_grupo(conn, grupo_id)
    _exigir_miembro(conn, grupo_id, de_id)
    _exigir_miembro(conn, grupo_id, a_id)
    if de_id == a_id:
        raise ErrorFinanzas(f"la liquidación es de {de_id} a sí mismo: no tiene sentido")
    fecha = _fecha(fecha)
    centimos = _importe(importe)

    ident = ids.uuid7()
    conn.execute(
        """INSERT INTO finance_liquidacion
           (id, grupo_id, de_id, a_id, fecha, importe, moneda, nota)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (ident, grupo_id, de_id, a_id, fecha, centimos, _moneda_de_grupo(conn, grupo_id), nota),
    )
    conn.commit()
    return ident


def liquidaciones(conn, grupo_id: str) -> list[Liquidacion]:
    return [
        Liquidacion(
            id=fila["id"],
            de_id=fila["de_id"],
            a_id=fila["a_id"],
            fecha=fila["fecha"],
            importe=fila["importe"],
            nota=fila["nota"],
        )
        for fila in conn.execute(
            """SELECT id, de_id, a_id, fecha, importe, nota FROM finance_liquidacion
               WHERE grupo_id=? AND deleted_at IS NULL
               ORDER BY fecha, id""",
            (grupo_id,),
        ).fetchall()
    ]


# --- Saldos derivados --------------------------------------------------------

@dataclass(frozen=True)
class Saldo:
    miembro_id: str
    pagado: int
    parte: int
    pendiente: int


def saldos(conn, grupo_id: str) -> dict[str, Saldo]:
    """Lo que cada miembro adelantó, lo que le toca y lo que le queda pendiente.

    Los tres números son derivados y no se guardan en ninguna columna (S3): si se
    guardaran, corregir un gasto obligaría a recalcularlos a mano y tarde o
    temprano discreparían.

    Sólo cuentan los gastos en `cerrado`: un borrador todavía no es un gasto.

    `pendiente > 0` es dinero que el grupo le debe al miembro; `pendiente < 0` es
    dinero que el miembro debe al grupo. Las liquidaciones no crean gasto (S4),
    sólo mueven el pendiente: se resta lo que sale de cada miembro y se suma lo
    que le llega.
    """
    _exigir_grupo(conn, grupo_id)

    pagado = {
        fila["pagador_id"]: fila["total"]
        for fila in conn.execute(
            """SELECT pagador_id, SUM(importe) AS total
               FROM finance_gasto_compartido
               WHERE grupo_id=? AND estado='cerrado' AND deleted_at IS NULL
               GROUP BY pagador_id""",
            (grupo_id,),
        ).fetchall()
    }
    parte = {
        fila["miembro_id"]: fila["total"]
        for fila in conn.execute(
            """SELECT r.miembro_id, SUM(r.importe) AS total
               FROM finance_reparto r
               JOIN finance_gasto_compartido g ON g.id = r.gasto_id
               WHERE g.grupo_id=? AND g.estado='cerrado' AND g.deleted_at IS NULL
               GROUP BY r.miembro_id""",
            (grupo_id,),
        ).fetchall()
    }

    ajuste: dict[str, int] = {}
    for fila in conn.execute(
        """SELECT de_id, a_id, importe FROM finance_liquidacion
           WHERE grupo_id=? AND deleted_at IS NULL""",
        (grupo_id,),
    ).fetchall():
        # Quien paga una liquidación salda deuda, así que su pendiente SUBE
        # hacia cero; quien la cobra deja de tener algo a favor, así que BAJA.
        # Invertirlo duplicaría la deuda en vez de cancelarla.
        ajuste[fila["de_id"]] = ajuste.get(fila["de_id"], 0) + fila["importe"]
        ajuste[fila["a_id"]] = ajuste.get(fila["a_id"], 0) - fila["importe"]

    resultado: dict[str, Saldo] = {}
    for miembro in miembros(conn, grupo_id):
        adelantado = pagado.get(miembro.id, 0)
        le_toca = parte.get(miembro.id, 0)
        resultado[miembro.id] = Saldo(
            miembro_id=miembro.id,
            pagado=adelantado,
            parte=le_toca,
            pendiente=adelantado - le_toca + ajuste.get(miembro.id, 0),
        )
    return resultado


@dataclass(frozen=True)
class Transferencia:
    """Un pago concreto de una persona a otra que deja las cuentas en cero.

    `de_id` es quien paga (el que debe) y `a_id` quien cobra (el que adelantó).
    El importe va en unidades menores y es exacto: una transferencia redondeada
    no cuadraría con lo que se debe.
    """

    de_id: str
    de_nombre: str
    a_id: str
    a_nombre: str
    importe: int


def liquidacion_minima(conn, grupo_id: str) -> list[Transferencia]:
    """Los pagos que dejan a todo el grupo en cero, con el menor número (S7).

    Sale de los `pendiente` de `saldos` (S3: derivados, nunca columnas). Un
    `pendiente` negativo es dinero que esa persona debe; uno positivo es dinero
    que le deben. Cada paso empareja al que más debe con el que más tiene a
    favor y mueve el menor de los dos importes, así que uno de los dos queda en
    cero: como mucho n-1 transferencias para n personas.

    Sólo cuenta lo que ya cuenta en `saldos`: gastos en `cerrado` y las
    liquidaciones hechas. Un borrador no es un gasto y no aparece aquí. Quien
    está en cero no aparece, así que un grupo sin deudas devuelve la lista
    vacía.

    Los empates se rompen por nombre para que la lista sea reproducible: la
    misma deuda no puede dar dos listas distintas en dos visitas.
    """
    saldos_grupo = saldos(conn, grupo_id)
    nombres = {mi.id: mi.nombre for mi in miembros(conn, grupo_id)}

    # [id, importe] y no una tupla: el importe se va gastando en cada paso.
    deudores = [
        [saldo.miembro_id, -saldo.pendiente]
        for saldo in saldos_grupo.values()
        if saldo.pendiente < 0
    ]
    acreedores = [
        [saldo.miembro_id, saldo.pendiente]
        for saldo in saldos_grupo.values()
        if saldo.pendiente > 0
    ]

    transferencias: list[Transferencia] = []
    while deudores and acreedores:
        deudores.sort(key=lambda deudor: (-deudor[1], nombres[deudor[0]]))
        acreedores.sort(key=lambda acreedor: (-acreedor[1], nombres[acreedor[0]]))
        deudor, acreedor = deudores[0], acreedores[0]
        importe = min(deudor[1], acreedor[1])
        transferencias.append(
            Transferencia(
                de_id=deudor[0],
                de_nombre=nombres[deudor[0]],
                a_id=acreedor[0],
                a_nombre=nombres[acreedor[0]],
                importe=importe,
            )
        )
        deudor[1] -= importe
        acreedor[1] -= importe
        if deudor[1] == 0:
            deudores.pop(0)
        if acreedor[1] == 0:
            acreedores.pop(0)
    return transferencias



# --- Deudas personales -------------------------------------------------------
#
# S12: «Una deuda personal es un préstamo, no un gasto compartido». Yo pagué por
# otra persona y ella me debe el importe entero: no hay grupo, no hay reparto y
# yo no tengo parte. Por eso no se crea `shared_expense`, ni `split`, ni
# liquidación, y los saldos de los grupos no se mueven (S14).
#
# S13: quitar y saldar son acciones distintas y ninguna borra la fila. «Quitar»
# marca `deleted_at` (la deuda se cargó mal); «saldar» marca `saldada_at` (la
# deuda existió y se cobró). Una deuda saldada no cuenta en lo que le deben a
# uno, pero sigue visible en su sección.

@dataclass(frozen=True)
class Deuda:
    id: str
    persona: str
    concepto: str
    importe: int
    moneda: str
    fecha: str
    saldada_at: str | None = None


_COLUMNAS_DEUDA = "id, persona, concepto, importe, moneda, fecha, saldada_at"


@dataclass(frozen=True)
class Deudor:
    """Lo que una persona debe, agregado.

    Lleva la moneda porque las monedas no se suman: quien deba en euros y en
    dólares aparece una vez por divisa. La alternativa —una sola cifra— sería un
    número que no es dinero de ninguna de las dos.
    """

    persona: str
    moneda: str
    total: int
    cuantas: int


def _deuda_de_fila(fila) -> Deuda:
    return Deuda(
        id=fila["id"],
        persona=fila["persona"],
        concepto=fila["concepto"],
        importe=fila["importe"],
        moneda=fila["moneda"],
        fecha=fila["fecha"],
        saldada_at=fila["saldada_at"],
    )


def crear_deuda(
    conn,
    persona: str,
    concepto: str,
    importe: object,
    fecha: str | None = None,
    moneda: str = "EUR",
    clave: str | None = None,
) -> str | None:
    """Apunta que `persona` te debe `importe`. Devuelve None si la clave ya estaba.

    La persona es texto libre, no un miembro de ningún grupo: la deuda no cruza
    con el reparto (S14). El concepto puede estar vacío; la persona y el importe,
    no.

    La idempotencia va por `clave`, igual que en `registrar`: el mismo mensaje de
    Telegram entregado dos veces apunta una sola deuda. Sin clave, dos deudas
    iguales son dos deudas, porque dos cafés de 1,50 son dos cafés.
    """
    persona = _texto(persona, "la persona")
    if concepto is None:
        concepto = ""
    elif not isinstance(concepto, str):
        raise ErrorFinanzas(f"el concepto tiene que ser texto, no {concepto!r}")
    concepto = concepto.strip()
    centimos = _importe(importe)
    fecha = _fecha(fecha) if fecha is not None else date.today().isoformat()
    moneda = _moneda(moneda)

    ident = ids.uuid7()
    cursor = conn.execute(
        """INSERT INTO finance_deuda (id, persona, concepto, importe, moneda, fecha, clave)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(clave) DO NOTHING""",
        (ident, persona, concepto, centimos, moneda, fecha, clave),
    )
    conn.commit()
    return ident if cursor.rowcount > 0 else None


def deudas(conn, incluir_saldadas: bool = False) -> list[Deuda]:
    """Las deudas pendientes, por persona y fecha.

    Con `incluir_saldadas` vuelven también las cobradas: una deuda saldada no se
    borra, sigue en su sección (S13). Las quitadas no vuelven nunca: se cargaron
    mal y no existieron.
    """
    sql = f"SELECT {_COLUMNAS_DEUDA} FROM finance_deuda WHERE deleted_at IS NULL"
    if not incluir_saldadas:
        sql += " AND saldada_at IS NULL"
    sql += " ORDER BY persona, fecha, id"
    return [_deuda_de_fila(fila) for fila in conn.execute(sql).fetchall()]


def deudas_de(conn, persona: str) -> list[Deuda]:
    """Las deudas pendientes de una persona."""
    persona = _texto(persona, "la persona")
    return [
        _deuda_de_fila(fila)
        for fila in conn.execute(
            f"""SELECT {_COLUMNAS_DEUDA} FROM finance_deuda
                WHERE persona=? AND saldada_at IS NULL AND deleted_at IS NULL
                ORDER BY fecha, id""",
            (persona,),
        ).fetchall()
    ]


def deudores(conn) -> list[Deudor]:
    """Quién te debe y cuánto, de mayor a menor, una entrada por persona y moneda.

    Sólo cuentan las pendientes: una deuda saldada ya se cobró y una quitada no
    existió. Las monedas no se suman entre sí (misma regla que `total_mes`): un
    deudor con deudas en dos divisas aparece en dos líneas.
    """
    return [
        Deudor(
            persona=fila["persona"],
            moneda=fila["moneda"],
            total=fila["total"],
            cuantas=fila["cuantas"],
        )
        for fila in conn.execute(
            """SELECT persona, moneda, SUM(importe) AS total, COUNT(*) AS cuantas
               FROM finance_deuda
               WHERE saldada_at IS NULL AND deleted_at IS NULL
               GROUP BY persona, moneda
               ORDER BY total DESC, persona, moneda"""
        ).fetchall()
    ]


def total_por_cobrar(conn) -> dict[str, int]:
    """Lo que te deben, una entrada por moneda.

    Las monedas **no se suman**, por la misma razón que en `total_mes`: este
    módulo no convierte, las tasas viven en Markets y ADR 003 prohíbe los
    imports cruzados. Sumar 7,50 EUR con 10 USD daría un número que no es dinero
    de ninguna de las dos. Sin deudas pendientes devuelve un diccionario vacío:
    no hay ninguna moneda de la que decir nada.
    """
    return {
        fila["moneda"]: fila["total"]
        for fila in conn.execute(
            """SELECT moneda, SUM(importe) AS total FROM finance_deuda
               WHERE saldada_at IS NULL AND deleted_at IS NULL
               GROUP BY moneda
               ORDER BY moneda"""
        ).fetchall()
    }


def saldar_deuda(conn, deuda_id: str) -> bool:
    """Marca la deuda como cobrada. Devuelve False si ya estaba saldada o quitada.

    Saldar no borra: la deuda existió y se cobró, así que deja de contar en lo
    que te deben pero sigue visible (S13).
    """
    cursor = conn.execute(
        """UPDATE finance_deuda SET saldada_at=?, rev=rev+1
           WHERE id=? AND saldada_at IS NULL AND deleted_at IS NULL""",
        (_ahora(), deuda_id),
    )
    conn.commit()
    return cursor.rowcount > 0


def borrar_deuda(conn, deuda_id: str) -> bool:
    """Quita la deuda porque se cargó mal. Devuelve False si ya estaba quitada.

    Es un borrado suave: la fila queda con `deleted_at` y `rev` subido, pero sale
    de las listas y de los totales. Quitar no es saldar (S13).
    """
    cursor = conn.execute(
        """UPDATE finance_deuda SET deleted_at=?, rev=rev+1
           WHERE id=? AND deleted_at IS NULL""",
        (_ahora(), deuda_id),
    )
    conn.commit()
    return cursor.rowcount > 0


# --- Presupuesto por categoría -----------------------------------------------
#
# Un presupuesto es cuánto te permites gastar en una categoría durante un mes.
# Es de **una** moneda, así que sólo mide el gasto de esa categoría en esa misma
# divisa: comparar un límite en euros contra gasto en euros y dólares juntos
# sería comparar contra un número que no es dinero. El gasto sale de
# `gasto_por_categoria`, que ya viene separado por moneda.
#
# El porcentaje es un entero (`gastado * 100 // limite`). El dinero de este
# módulo no lleva floats y un porcentaje con decimales no vale la excepción.

@dataclass(frozen=True)
class Presupuesto:
    id: str
    categoria_id: str
    periodo: str
    importe: int
    moneda: str


@dataclass(frozen=True)
class EstadoPresupuesto:
    """Un presupuesto contra lo gastado. Todo derivado, nada guardado.

    `id` es el del presupuesto: la página lo necesita para poder quitarlo.
    `restante` es negativo cuando te pasaste, y `porcentaje` puede pasar de 100.
    """

    id: str
    categoria_id: str
    categoria: str
    moneda: str
    limite: int
    gastado: int
    restante: int
    porcentaje: int


def crear_presupuesto(
    conn, categoria_id: str, periodo: str, importe: object, moneda: str = "EUR"
) -> str:
    """Fija cuánto te permites gastar en una categoría durante un mes.

    Sólo vale una categoría de tipo `gasto`: un presupuesto de ingresos no mide
    nada, porque el gasto de esa categoría no existe. El periodo es `AAAA-MM` y
    el importe, positivo.

    Un presupuesto quitado sigue ocupando la `UNIQUE (categoria_id, periodo)`,
    así que volver a fijarlo lo revive en vez de chocar contra la base: quitarlo
    por error no puede dejar esa categoría sin presupuesto para siempre. Un
    segundo presupuesto **vivo** para la misma categoría y mes sí es un error.
    """
    categoria_id = _texto(categoria_id, "la categoría")
    periodo = _periodo(periodo)
    centimos = _importe(importe)
    moneda = _moneda(moneda)

    fila = conn.execute(
        "SELECT nombre, tipo FROM finance_categoria WHERE id=? AND deleted_at IS NULL",
        (categoria_id,),
    ).fetchone()
    if not fila:
        raise ErrorFinanzas(f"la categoría no existe: {categoria_id}")
    if fila["tipo"] != "gasto":
        raise ErrorFinanzas(
            f"«{fila['nombre']}» es una categoría de ingreso: "
            "un presupuesto sólo mide gasto"
        )

    borrado = conn.execute(
        """SELECT id FROM finance_presupuesto
           WHERE categoria_id=? AND periodo=? AND deleted_at IS NOT NULL""",
        (categoria_id, periodo),
    ).fetchone()
    if borrado:
        conn.execute(
            """UPDATE finance_presupuesto
               SET importe=?, moneda=?, deleted_at=NULL, rev=rev+1
               WHERE id=?""",
            (centimos, moneda, borrado["id"]),
        )
        conn.commit()
        return borrado["id"]

    ident = ids.uuid7()
    _insertar(
        conn,
        """INSERT INTO finance_presupuesto (id, categoria_id, periodo, importe, moneda)
           VALUES (?, ?, ?, ?, ?)""",
        (ident, categoria_id, periodo, centimos, moneda),
        duplicado=(
            f"ya hay un presupuesto para «{fila['nombre']}» en {periodo}: "
            "quitalo antes de fijar otro"
        ),
    )
    return ident


def presupuestos(conn, periodo: str) -> list[Presupuesto]:
    """Los presupuestos vivos de un mes, del más alto al más bajo."""
    periodo = _periodo(periodo)
    return [
        Presupuesto(
            id=fila["id"],
            categoria_id=fila["categoria_id"],
            periodo=fila["periodo"],
            importe=fila["importe"],
            moneda=fila["moneda"],
        )
        for fila in conn.execute(
            """SELECT id, categoria_id, periodo, importe, moneda
               FROM finance_presupuesto
               WHERE periodo=? AND deleted_at IS NULL
               ORDER BY importe DESC, id""",
            (periodo,),
        ).fetchall()
    ]


def borrar_presupuesto(conn, presupuesto_id: str) -> bool:
    """Quita el presupuesto. Devuelve False si ya estaba quitado.

    Borrado suave, como todo lo editable (S7): la fila queda con `deleted_at` y
    `rev` subido, pero sale de la lista y deja de medir gasto.
    """
    cursor = conn.execute(
        """UPDATE finance_presupuesto SET deleted_at=?, rev=rev+1
           WHERE id=? AND deleted_at IS NULL""",
        (_ahora(), presupuesto_id),
    )
    conn.commit()
    return cursor.rowcount > 0


def estado_presupuestos(conn, periodo: str) -> list[EstadoPresupuesto]:
    """Cada presupuesto del mes contra lo gastado en su categoría y su moneda.

    El gasto se toma de `gasto_por_categoria`, así que un presupuesto en euros no
    se consume con gasto en dólares. Sin gasto, `gastado` es 0 y `porcentaje` 0.

    `restante = limite - gastado` y es negativo cuando te pasaste: recortarlo a
    cero escondería justo lo que hay que ver. `porcentaje` es entero y trunca.

    El orden es por porcentaje descendente: lo que está a punto de reventar va
    arriba. Los empates se rompen por nombre para que la lista sea estable.
    """
    periodo = _periodo(periodo)
    lista_presupuestos = presupuestos(conn, periodo)
    if not lista_presupuestos:
        return []
    gastado = {
        (gasto.moneda, gasto.categoria_id): gasto.total
        for gasto in gasto_por_categoria(conn, periodo)
    }
    nombres = {
        fila["id"]: fila["nombre"]
        for fila in conn.execute("SELECT id, nombre FROM finance_categoria").fetchall()
    }

    estados = []
    for presupuesto in lista_presupuestos:
        gasto = gastado.get((presupuesto.moneda, presupuesto.categoria_id), 0)
        estados.append(
            EstadoPresupuesto(
                id=presupuesto.id,
                categoria_id=presupuesto.categoria_id,
                categoria=nombres.get(presupuesto.categoria_id, "categoría borrada"),
                moneda=presupuesto.moneda,
                limite=presupuesto.importe,
                gastado=gasto,
                restante=presupuesto.importe - gasto,
                porcentaje=gasto * 100 // presupuesto.importe,
            )
        )
    return sorted(estados, key=lambda estado: (-estado.porcentaje, estado.categoria))


def _normalizar_fecha_csv(valor: str) -> str:
    limpio = str(valor or "").strip().split(" ")[0].strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", limpio):
        return limpio
    m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", limpio)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return f"{y:04d}-{mo:02d}-{d:02d}"
    return limpio


def _parsear_importe_csv(crudo: object) -> tuple[str, str]:
    """Devuelve `(tipo, valor_absoluto_texto)` desde un importe con signo o vacío."""
    s = str(crudo or "").strip()
    if not s:
        return "", ""
    s = re.sub(r"(?i)\s*(?:eur|usd|€|\$)\s*", "", s).replace(" ", "")
    negativo = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.lstrip("+-").strip("()")
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    if not s:
        return "", ""
    return ("gasto" if negativo else "ingreso"), s


def importar_csv(
    conn,
    cuenta_id: str,
    texto_csv: str,
    *,
    auto_categorizar: bool = True,
) -> dict[str, int]:
    """Importa un extracto bancario CSV a una cuenta de forma idempotente."""
    _exigir_cuenta(conn, cuenta_id)
    crudo = str(texto_csv or "").lstrip("\ufeff").strip()
    if not crudo:
        raise ErrorFinanzas("el extracto CSV está vacío")

    primera = crudo.splitlines()[0]
    delim = ";" if primera.count(";") >= primera.count(",") and ";" in primera else (
        "\t" if "\t" in primera else ","
    )
    lector = csv.DictReader(io.StringIO(crudo), delimiter=delim)
    if not lector.fieldnames:
        raise ErrorFinanzas("el CSV no tiene cabecera")

    cols = {_norm_cat(h): h for h in lector.fieldnames if h}

    def _col(*candidatas: str) -> str | None:
        for cand in candidatas:
            if cand in cols:
                return cols[cand]
        for norm_h, orig_h in cols.items():
            if any(cand in norm_h for cand in candidatas):
                return orig_h
        return None

    c_fecha = _col("fecha operacion", "fecha valor", "fecha", "date")
    c_nota = _col("concepto", "descripcion", "detalle", "movimiento", "nota", "description")
    c_imp = _col("importe", "cantidad", "monto", "amount", "valor")
    c_cargo = _col("cargo", "debito", "gasto", "debit")
    c_abono = _col("abono", "credito", "ingreso", "credit")

    if not c_fecha or (not c_imp and not c_cargo and not c_abono):
        raise ErrorFinanzas(
            "el CSV necesita columnas de fecha e importe (o cargo/abono)"
        )

    creadas = 0
    repetidas = 0
    omitidas = 0
    for fila in lector:
        fecha_raw = fila.get(c_fecha, "")
        nota = str(fila.get(c_nota, "") or "").strip() if c_nota else ""
        if c_imp and str(fila.get(c_imp, "") or "").strip():
            tipo, importe_txt = _parsear_importe_csv(fila.get(c_imp))
        else:
            _, cargo_txt = _parsear_importe_csv(fila.get(c_cargo, "") if c_cargo else "")
            _, abono_txt = _parsear_importe_csv(fila.get(c_abono, "") if c_abono else "")
            if cargo_txt:
                tipo, importe_txt = "gasto", cargo_txt
            elif abono_txt:
                tipo, importe_txt = "ingreso", abono_txt
            else:
                tipo, importe_txt = "", ""

        if not fecha_raw or not importe_txt:
            omitidas += 1
            continue
        try:
            fecha_iso = _fecha(_normalizar_fecha_csv(fecha_raw))
            centimos = _importe(importe_txt)
        except (ErrorFinanzas, ErrorDinero):
            omitidas += 1
            continue

        huella = f"{fecha_iso}|{tipo}|{centimos}|{nota.lower()}"
        clave = f"csv:{cuenta_id}:{hashlib.sha256(huella.encode('utf-8')).hexdigest()[:24]}"
        insertada = registrar(
            conn,
            cuenta_id,
            fecha_iso,
            tipo,
            importe_txt,
            nota=nota,
            clave=clave,
            auto_categorizar=auto_categorizar,
        )
        if insertada:
            creadas += 1
        else:
            repetidas += 1

    return {"creadas": creadas, "repetidas": repetidas, "omitidas": omitidas}


def detectar_recurrentes(
    conn: sqlite3.Connection,
    meses: int = 6,
    hoy: date | None = None,
) -> list[dict]:
    """Detecta gastos recurrentes/suscripciones en >= 2 meses con importe estable (±20%)."""
    from decimal import Decimal, ROUND_HALF_UP

    hoy = hoy or date.today()
    n_meses = max(2, int(meses))
    indice_inicio = (hoy.year * 12 + (hoy.month - 1)) - (n_meses - 1)
    anio_ini, mes_ini = divmod(indice_inicio, 12)
    desde = f"{anio_ini:04d}-{mes_ini + 1:02d}-01"

    filas = conn.execute(
        "SELECT moneda, nota, importe, fecha "
        "FROM finance_transaccion "
        "WHERE tipo = 'gasto' AND deleted_at IS NULL "
        "AND TRIM(nota) <> '' AND substr(fecha, 1, 10) >= ? "
        "ORDER BY fecha ASC, id ASC",
        (desde,),
    ).fetchall()

    grupos: dict[tuple[str, str], dict] = {}
    for f in filas:
        nota_raw = str(f["nota"] or "").strip()
        clave_nota = _norm_cat(nota_raw)
        if not clave_nota:
            continue
        moneda = str(f["moneda"] or "EUR")
        imp = int(f["importe"] or 0)
        if imp <= 0:
            continue
        fecha_s = str(f["fecha"] or "")[:10]
        mes_s = fecha_s[:7]
        g = grupos.setdefault(
            (moneda, clave_nota),
            {
                "nota": nota_raw,
                "moneda": moneda,
                "meses": set(),
                "importes": [],
                "ultimo_importe": imp,
                "ultima_fecha": fecha_s,
            },
        )
        g["meses"].add(mes_s)
        g["importes"].append(imp)
        if fecha_s >= g["ultima_fecha"]:
            g["ultima_fecha"] = fecha_s
            g["ultimo_importe"] = imp
            g["nota"] = nota_raw

    salida: list[dict] = []
    for g in grupos.values():
        if len(g["meses"]) < 2:
            continue
        min_imp = min(g["importes"])
        max_imp = max(g["importes"])
        if min_imp <= 0 or max_imp * 100 > min_imp * 120:
            continue
        medio = int(
            (Decimal(sum(g["importes"])) / Decimal(len(g["importes"]))).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        salida.append({
            "nota": g["nota"],
            "moneda": g["moneda"],
            "meses_detectados": len(g["meses"]),
            "importe_medio": medio,
            "ultimo_importe": g["ultimo_importe"],
            "ultima_fecha": g["ultima_fecha"],
        })

    salida.sort(key=lambda item: (-item["importe_medio"], item["nota"].lower()))
    return salida


def prevision_mes(
    conn: sqlite3.Connection,
    periodo: str,
    hoy: date | None = None,
) -> dict[str, dict]:
    """Proyecta el gasto y neto al cierre del mes según el ritmo diario actual."""
    import calendar
    from decimal import Decimal, ROUND_HALF_UP

    periodo = _periodo(periodo)
    hoy = hoy or date.today()
    anio, mes_num = int(periodo[:4]), int(periodo[5:7])
    dias_mes = calendar.monthrange(anio, mes_num)[1]
    if periodo == hoy.strftime("%Y-%m"):
        dias_transcurridos = max(1, min(hoy.day, dias_mes))
    else:
        dias_transcurridos = dias_mes

    totales = total_mes(conn, periodo)
    salida: dict[str, dict] = {}
    for moneda, t in totales.items():
        gastos = int(t["gastos"])
        ingresos = int(t["ingresos"])
        neto = int(t["neto"])
        ritmo_diario = int(
            (Decimal(gastos) / Decimal(dias_transcurridos)).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        proyeccion_gasto = int(
            (Decimal(gastos) * Decimal(dias_mes) / Decimal(dias_transcurridos)).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        proyeccion_neto = ingresos - proyeccion_gasto
        salida[moneda] = {
            "gastos": gastos,
            "ingresos": ingresos,
            "neto": neto,
            "ritmo_diario": ritmo_diario,
            "proyeccion_gasto": proyeccion_gasto,
            "proyeccion_neto": proyeccion_neto,
            "dias_transcurridos": dias_transcurridos,
            "dias_mes": dias_mes,
        }
    return salida
