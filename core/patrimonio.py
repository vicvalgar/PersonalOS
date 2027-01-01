"""Patrimonio neto unificado: combina liquidez (AvaricIA), inversiones (Cartera) y compartidos."""

from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from core import db

_CENTESIMA = Decimal("0.01")
_DECIMA = Decimal("0.1")


def _r2(val: Decimal) -> Decimal:
    return val.quantize(_CENTESIMA, rounding=ROUND_HALF_UP)


def resumen_patrimonio(
    conn: sqlite3.Connection,
    *,
    mes: str | None = None,
) -> dict[str, Any]:
    """Calcula el patrimonio neto total, cashflow mensual y proyección lineal en EUR."""
    mes_ref = (mes or "").strip() or date.today().strftime("%Y-%m")
    tablas = db.tablas_existentes(conn)

    liquidez = Decimal("0.00")
    cuentas_count = 0
    tipos_fx: dict[str, Decimal] = {"EUR": Decimal("1")}

    if "markets_tipo_cambio" in tablas:
        from modules.markets import service as mkt_svc

        tipos_cargados, _ = mkt_svc.leer_tipos(conn)
        tipos_fx.update(tipos_cargados)

    if "finance_cuenta" in tablas and "finance_transaccion" in tablas:
        filas_saldos = conn.execute(
            """
            SELECT c.id, c.moneda,
                   COALESCE(SUM(
                       CASE WHEN t.tipo = 'ingreso' THEN t.importe
                            WHEN t.tipo IS NOT NULL THEN -t.importe
                            ELSE 0 END
                   ), 0) AS saldo
            FROM finance_cuenta c
            LEFT JOIN finance_transaccion t
                ON t.cuenta_id = c.id AND t.deleted_at IS NULL
            WHERE c.deleted_at IS NULL
            GROUP BY c.id, c.moneda
            """
        ).fetchall()
        cuentas_count = len(filas_saldos)
        for fila in filas_saldos:
            saldo_eur = Decimal(int(fila["saldo"] or 0)) / Decimal("100")
            moneda = fila["moneda"]
            if moneda == "EUR":
                liquidez += saldo_eur
            elif moneda in tipos_fx and tipos_fx[moneda] > 0:
                from modules.markets import service as mkt_svc

                conv = mkt_svc.a_eur(saldo_eur, moneda, tipos_fx)
                if conv is not None:
                    liquidez += conv

    inversiones = Decimal("0.00")
    inversiones_coste = Decimal("0.00")
    posiciones_count = 0
    posiciones_valoradas = 0

    if "markets_operacion" in tablas:
        from modules.markets import service as mkt_svc

        cart = mkt_svc.cartera(conn)
        posiciones_count = len(cart.posiciones)
        precios = mkt_svc.precios(conn) if "markets_precio" in tablas else {}
        mapa = mkt_svc.mapeos(conn) if "markets_instrumento" in tablas else {}
        cart_m = mkt_svc.aplicar_monedas(cart, mapa)
        for pos in cart_m.posiciones:
            precio = precios.get(pos.instrumento)
            if precio is None:
                continue
            v_orig = pos.valor(precio)
            if v_orig is None:
                continue
            v_eur = mkt_svc.a_eur(v_orig, pos.moneda, tipos_fx)
            if v_eur is None:
                continue
            inversiones += v_eur
            posiciones_valoradas += 1
            c_eur = mkt_svc.a_eur(pos.coste, pos.moneda, tipos_fx)
            if c_eur is not None:
                inversiones_coste += c_eur

    inversiones_pnl = inversiones - inversiones_coste

    te_deben = Decimal("0.00")
    debes = Decimal("0.00")
    deudas_abiertas_count = 0
    if "finance_deuda" in tablas:
        row_d = conn.execute(
            "SELECT COALESCE(SUM(importe), 0) AS total, COUNT(*) AS n "
            "FROM finance_deuda "
            "WHERE saldada_at IS NULL AND deleted_at IS NULL AND moneda = 'EUR'"
        ).fetchone()
        if row_d:
            te_deben = Decimal(int(row_d["total"] or 0)) / Decimal("100")
            deudas_abiertas_count = int(row_d["n"] or 0)

    neto_compartido = te_deben - debes
    patrimonio_neto = liquidez + inversiones + neto_compartido

    ingresos_mes = Decimal("0.00")
    gastos_mes = Decimal("0.00")
    if "finance_transaccion" in tablas and "finance_cuenta" in tablas:
        filas_m = conn.execute(
            """
            SELECT t.tipo, COALESCE(SUM(t.importe), 0) AS total
            FROM finance_transaccion t
            JOIN finance_cuenta c ON c.id = t.cuenta_id
            WHERE t.deleted_at IS NULL AND c.deleted_at IS NULL
              AND c.moneda = 'EUR' AND substr(t.fecha, 1, 7) = ?
            GROUP BY t.tipo
            """,
            (mes_ref,),
        ).fetchall()
        for f in filas_m:
            imp = Decimal(int(f["total"] or 0)) / Decimal("100")
            if f["tipo"] == "ingreso":
                ingresos_mes = imp
            elif f["tipo"] == "gasto":
                gastos_mes = imp

    ahorro_mes = ingresos_mes - gastos_mes
    tasa_ahorro_pct: float | None = None
    if ingresos_mes > 0:
        tasa_ahorro_pct = float(
            ((ahorro_mes / ingresos_mes) * Decimal("100")).quantize(_DECIMA, rounding=ROUND_HALF_UP)
        )

    proyeccion_6m = patrimonio_neto + ahorro_mes * Decimal("6")
    proyeccion_12m = patrimonio_neto + ahorro_mes * Decimal("12")

    return {
        "mes": mes_ref,
        "moneda": "EUR",
        "patrimonio_neto_eur": float(_r2(patrimonio_neto)),
        "liquidez_eur": float(_r2(liquidez)),
        "inversiones_eur": float(_r2(inversiones)),
        "inversiones_coste_eur": float(_r2(inversiones_coste)),
        "inversiones_pnl_eur": float(_r2(inversiones_pnl)),
        "te_deben_eur": float(_r2(te_deben)),
        "debes_eur": float(_r2(debes)),
        "neto_compartido_eur": float(_r2(neto_compartido)),
        "ingresos_mes_eur": float(_r2(ingresos_mes)),
        "gastos_mes_eur": float(_r2(gastos_mes)),
        "ahorro_mes_eur": float(_r2(ahorro_mes)),
        "tasa_ahorro_pct": tasa_ahorro_pct,
        "proyeccion_6m_eur": float(_r2(proyeccion_6m)),
        "proyeccion_12m_eur": float(_r2(proyeccion_12m)),
        "cuentas_count": cuentas_count,
        "posiciones_count": posiciones_count,
        "posiciones_valoradas": posiciones_valoradas,
        "deudas_abiertas_count": deudas_abiertas_count,
    }
