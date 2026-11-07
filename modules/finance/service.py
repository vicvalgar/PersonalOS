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

__all__ = ["TABLAS", "ESTADOS", "TIPOS_TRANSACCION"]

ESTADOS = ("borrador", "cerrado")
TIPOS_TRANSACCION = ("gasto", "ingreso")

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
