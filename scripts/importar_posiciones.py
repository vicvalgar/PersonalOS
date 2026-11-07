#!/usr/bin/env python3
"""Importa un inventario de posiciones declaradas a la cartera.

    python scripts/importar_posiciones.py --dry-run
    python scripts/importar_posiciones.py

Lee `data/posiciones.json`, que **no se versiona**: son datos financieros.

Tres tratamientos distintos, porque son tres cosas distintas:

- **Acciones**: se conoce valor y precio, así que la cantidad se **deriva**
  (valor / precio). Es más robusto que interpretar el pegado original, donde
  `217.391.304` era en realidad `2,17391304`.
- **Fondos y ETF por ISIN**: sólo se conoce el valor. Se registran con cantidad
  `1` y precio igual al valor, que es un marcador: el valor es el dato real. Se
  corrige cuando haya participaciones y valor liquidativo.
- **Materias primas**: se conoce la cantidad y no el precio. Se registra con
  precio `0` y la clase `materia`; el precio lo trae la actualización de precios.

Todo entra como una compra en la fecha del inventario. Es una foto, no el
historial real de compras: el coste que muestra la cartera es el valor de esa
fecha, no lo que pagaste.
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, localcontext
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from core import config as cfg  # noqa: E402
from core import db  # noqa: E402
from modules.markets import service as s  # noqa: E402

UNIDADES = "0.00000001"


def cantidad_derivada(valor: Decimal, precio: Decimal) -> Decimal:
    """valor / precio, redondeado a 8 decimales. Sin float en ningún paso."""
    if precio == 0:
        return Decimal("0")
    with localcontext() as ctx:
        ctx.prec = 28
        return s.redondear(valor / precio, UNIDADES)


def main() -> int:
    ap = argparse.ArgumentParser(description="Importar posiciones declaradas")
    ap.add_argument("--dry-run", action="store_true", help="mostrar sin escribir")
    ap.add_argument("--fichero", default="data/posiciones.json")
    args = ap.parse_args()

    ruta = RAIZ / args.fichero
    if not ruta.is_file():
        print(f"no existe {ruta}", file=sys.stderr)
        return 2

    datos = json.loads(ruta.read_text(encoding="utf-8"))
    config = cfg.cargar(RAIZ)
    conn = db.conectar(config.datos / "victoria.db")
    db.inicializar(conn, s.TABLAS)

    fecha = datos.get("fecha", "")
    fecha_etf = datos.get("etf_fecha", fecha)
    nuevas, repetidas, mapeos = 0, 0, 0

    print(f"Inventario del {fecha}\n")

    # --- Acciones: cantidad derivada de valor / precio ----------------------
    print("Acciones")
    for a in datos.get("acciones", []):
        valor = s.a_decimal(a["valor"])
        precio = s.a_decimal(a["precio"])
        cantidad = cantidad_derivada(valor, precio)
        op = s.Operacion(
            fecha=fecha,
            instrumento=a["instrumento"],
            clase="accion",
            tipo="compra",
            cantidad=cantidad,
            precio=precio,
            moneda=a.get("moneda", "EUR"),
        )
        comprobado = s.a_centimos(cantidad * precio)
        marca = "" if comprobado == s.a_centimos(valor) else f"  AVISO: {comprobado} != {valor}"
        print(f"  {a['instrumento']:8} {cantidad:>14} × {precio:>9} = {comprobado:>9} {a.get('moneda','EUR')}{marca}")
        if not args.dry_run:
            if s.registrar(conn, op):
                nuevas += 1
            else:
                repetidas += 1
            s.mapear(conn, a["instrumento"], a["ticker"], "accion", a.get("moneda", "EUR"))
            mapeos += 1

    # --- Fondos y ETF: participaciones y coste medio reales ----------------
    # El valor actual NO se escribe aquí: lo trae el NAV del día. Aquí sólo se
    # fija el coste (participaciones x coste medio) y las participaciones.
    print("\nFondos (participaciones y coste medio reales)")
    for f in datos.get("fondos", []):
        partes = s.a_decimal(f["participaciones"])
        coste_medio = s.a_decimal(f["coste_medio"])
        op = s.Operacion(
            fecha=fecha, instrumento=f["isin"], clase="fondo", tipo="compra",
            cantidad=partes, precio=coste_medio, moneda="EUR",
        )
        print(f"  {f['isin']:14} {partes:>14} x {coste_medio:>9} = "
              f"{s.a_centimos(partes * coste_medio):>9} EUR")
        if not args.dry_run:
            if s.registrar(conn, op):
                nuevas += 1
            else:
                repetidas += 1
            s.guardar_participaciones(conn, f["isin"], partes)

    print("\nETF (mismo tratamiento que los fondos)")
    for f in datos.get("etf", []):
        partes = s.a_decimal(f["participaciones"])
        coste_medio = s.a_decimal(f["coste_medio"])
        op = s.Operacion(
            fecha=fecha_etf, instrumento=f["isin"], clase="fondo", tipo="compra",
            cantidad=partes, precio=coste_medio, moneda="EUR",
        )
        print(f"  {f['isin']:14} {partes:>14} x {coste_medio:>9} = "
              f"{s.a_centimos(partes * coste_medio):>9} EUR")
        if not args.dry_run:
            if s.registrar(conn, op):
                nuevas += 1
            else:
                repetidas += 1
            s.guardar_participaciones(conn, f["isin"], partes)

    # --- Materias primas: se conoce la cantidad, no el precio --------------
    print("\nMaterias primas (precio 0; lo trae la actualización)")
    for m in datos.get("materias", []):
        cantidad = s.a_decimal(m["cantidad"])
        op = s.Operacion(
            fecha=fecha, instrumento=m["instrumento"], clase="materia", tipo="compra",
            cantidad=cantidad, precio=Decimal("0"), moneda=m.get("moneda", "USD"),
        )
        print(f"  {m['instrumento']:8} {cantidad} -> ticker {m['ticker']}")
        if not args.dry_run:
            if s.registrar(conn, op):
                nuevas += 1
            else:
                repetidas += 1
            s.mapear(conn, m["instrumento"], m["ticker"], "materia", m.get("moneda", "USD"))
            mapeos += 1

    if args.dry_run:
        print("\n(dry-run: no se escribió nada)")
        return 0

    # --- Valores declarados: no cotizan, no se actualizan solos ------------
    print("\nValores declarados (no cotizan)")
    for v in datos.get("declarados", []):
        importe = s.a_decimal(v["valor"])
        op = s.Operacion(
            fecha=fecha, instrumento=v["instrumento"], clase=v["clase"], tipo="compra",
            cantidad=Decimal("1"), precio=importe, moneda=v.get("moneda", "EUR"),
        )
        print(f"  {v['instrumento']:34} {v['clase']:11} {importe:>9} {v.get('moneda','EUR')}")
        if not args.dry_run:
            if s.registrar(conn, op):
                nuevas += 1
            else:
                repetidas += 1
            # El valor declarado es el precio: cantidad 1 x valor = valor.
            s.guardar_precio(conn, v["instrumento"], importe, v.get("moneda", "EUR"))

    cartera = s.cartera(conn)
    print(f"\nRegistradas {nuevas} · ya estaban {repetidas} · tickers asignados {mapeos}")
    print(f"Posiciones activas: {len(cartera.posiciones)}")
    from modules.markets import precios as fuente  # noqa: E402
    tipos = fuente.tipos_ecb()
    coste = cartera.coste_total_eur(tipos)
    print(f"Coste declarado: {coste if coste is not None else 'sin tipos de cambio'} EUR")
    if cartera.avisos:
        print("Avisos:")
        for a in cartera.avisos:
            print(f"  - {a}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
