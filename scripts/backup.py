#!/usr/bin/env python3
"""Copias de seguridad de VictorIA.

    python scripts/backup.py --crear          # copia y verifica
    python scripts/backup.py --verificar      # simulacro sobre la última copia
    python scripts/backup.py --listar
    python scripts/backup.py --restaurar <archivo> [--forzar]

`--crear` verifica siempre lo que acaba de crear. Una copia sin verificar no
cuenta como copia (regla dura 9).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from core import backup  # noqa: E402
from core import config as cfg  # noqa: E402


def main() -> int:
    config = cfg.cargar(RAIZ)
    ruta_db = config.datos / "victoria.db"
    destino = config.datos / "backups"

    ap = argparse.ArgumentParser(description="Copias de seguridad de VictorIA")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--crear", action="store_true", help="crear y verificar una copia")
    g.add_argument("--verificar", action="store_true", help="simulacro sobre la última copia")
    g.add_argument("--listar", action="store_true", help="listar copias")
    g.add_argument("--restaurar", metavar="ARCHIVO", help="restaurar una copia")
    ap.add_argument("--etiqueta", default="", help="sufijo para la copia, ej. pre-migracion")
    ap.add_argument("--mantener", type=int, default=7, help="cuántas copias conservar")
    ap.add_argument("--forzar", action="store_true", help="permite pisar la base viva")
    args = ap.parse_args()

    if args.listar:
        copias = backup.listar(destino)
        if not copias:
            print(f"sin copias en {destino}")
            return 1
        print(f"{len(copias)} copias en {destino}\n")
        for c in copias:
            print(f"  {c['nombre']}  {c['bytes']:>12,} bytes  {c['modificado']}")
        return 0

    if args.verificar:
        copias = backup.listar(destino)
        if not copias:
            print(f"sin copias en {destino}", file=sys.stderr)
            return 1
        ultima = destino / copias[0]["nombre"]
        print(f"simulacro de restauración sobre {ultima.name}\n")
        r = backup.verificar(ultima, ruta_db)
        for linea in r.detalle:
            print(f"  {linea}")
        print(f"\n{'VERIFICADA' if r.ok else 'NO SIRVE'}")
        return 0 if r.ok else 1

    if args.restaurar:
        origen = Path(args.restaurar)
        if not origen.is_absolute():
            origen = destino / origen
        r = backup.restaurar(origen, ruta_db, forzar=args.forzar)
        for linea in r.detalle:
            print(f"  {linea}")
        return 0 if r.ok else 1

    # --crear
    print(f"origen:  {ruta_db}")
    print(f"destino: {destino}\n")

    r = backup.crear(ruta_db, destino, etiqueta=args.etiqueta)
    for linea in r.detalle:
        print(f"  {linea}")
    if not r.ok:
        return 1

    print("\nverificando lo que se acaba de crear:")
    v = backup.verificar(r.ruta, ruta_db)
    for linea in v.detalle:
        print(f"  {linea}")
    if not v.ok:
        print("\nLA COPIA NO SIRVE", file=sys.stderr)
        return 1

    borradas = backup.rotar(destino, mantener=args.mantener)
    if borradas:
        print(f"\nrotación: {len(borradas)} copia(s) antigua(s) eliminada(s)")

    print("\nCOPIA VERIFICADA")
    return 0


if __name__ == "__main__":
    sys.exit(main())
