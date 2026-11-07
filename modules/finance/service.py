"""Esquema de Finance: nueve tablas y la invariante del reparto.

Auditoría §3.6: «**Finance:** `account`, `category`, `transaction`, `budget`,
`group`, `member`, `shared_expense`, `split`, `settlement`.»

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

import re
from dataclasses import dataclass
from datetime import date, datetime

from core import ids
from core.money import ErrorDinero, a_centimos  # noqa: F401  (ErrorDinero se reexporta)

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
    "registrar",
    "transacciones",
    "saldo",
    "total_por_categoria",
    "total_mes",
    "borrar_transaccion",
]

ESTADOS = ("borrador", "cerrado")
TIPOS_TRANSACCION = ("gasto", "ingreso")
TIPOS_CUENTA = ("corriente", "ahorro", "efectivo", "tarjeta")

# Nombres distintos de los fragmentos SQL de abajo a propósito: `_MONEDA` y
# `_FECHA` son trozos de DDL, y reutilizar el nombre deja el servicio llamando
# a `.match()` sobre una cadena.
_MONEDA_RE = re.compile(r"^[A-Z]{3}$")
_FECHA_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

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
    *_TRIGGERS,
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
    conn.execute(
        "INSERT INTO finance_categoria (id, nombre, tipo, padre_id) VALUES (?, ?, ?, ?)",
        (ident, nombre, tipo, padre_id),
    )
    conn.commit()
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


def total_por_categoria(conn, periodo: str) -> dict[str, int]:
    """Gasto del mes por categoría. La clave vacía es «sin categoría»."""
    filas = conn.execute(
        """SELECT COALESCE(categoria_id, '') AS categoria, SUM(importe) AS total
           FROM finance_transaccion
           WHERE tipo='gasto' AND deleted_at IS NULL AND substr(fecha, 1, 7) = ?
           GROUP BY categoria""",
        (periodo,),
    ).fetchall()
    return {fila["categoria"]: fila["total"] for fila in filas}


def total_mes(conn, periodo: str) -> dict[str, int]:
    fila = conn.execute(
        """SELECT COALESCE(SUM(CASE tipo WHEN 'ingreso' THEN importe ELSE 0 END), 0) AS ingresos,
                  COALESCE(SUM(CASE tipo WHEN 'gasto'   THEN importe ELSE 0 END), 0) AS gastos
           FROM finance_transaccion
           WHERE deleted_at IS NULL AND substr(fecha, 1, 7) = ?""",
        (periodo,),
    ).fetchone()
    ingresos, gastos = fila["ingresos"], fila["gastos"]
    return {"ingresos": ingresos, "gastos": gastos, "neto": ingresos - gastos}


def borrar_transaccion(conn, transaccion_id: str) -> bool:
    """Borrado suave: sale de los totales, pero no se pierde la historia."""
    cursor = conn.execute(
        """UPDATE finance_transaccion SET deleted_at=?, rev=rev+1
           WHERE id=? AND deleted_at IS NULL""",
        (_ahora(), transaccion_id),
    )
    conn.commit()
    return cursor.rowcount > 0
