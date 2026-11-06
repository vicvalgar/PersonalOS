#!/usr/bin/env python3
"""T1 · Bot mínimo de Telegram: sonda larga, lista blanca e idempotencia.

Criterio del experimento (auditoría §15): apagar el bot, enviar 5 mensajes,
arrancarlo. Los mensajes llegan en orden y sin duplicados.

Uso:
    export TELEGRAM_BOT_TOKEN=...
    python scripts/t1_telegram.py --whitelist <tu_user_id> --poll
    # enviar 5 mensajes, Ctrl-C, volver a arrancar, enviar 5 más
    python scripts/t1_telegram.py --report

Sólo librería estándar. La base es SQLite y se crea sola.

Regla de idempotencia, y es la única que importa:
    Telegram entrega *al menos una vez*. El `offset` no es un acuse de recibo
    duradero: si el proceso muere después de procesar y antes de confirmar,
    el mensaje vuelve. Por eso se **guarda primero y se confirma después**.
    `update_id` es UNIQUE, así que un reintento no duplica: choca y se ignora.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.telegram.org/bot{token}/{method}"

SCHEMA = """
CREATE TABLE IF NOT EXISTS inbox_update (
    update_id   INTEGER PRIMARY KEY,      -- clave de idempotencia
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    message_id  INTEGER,
    kind        TEXT NOT NULL,            -- text | document | photo | other
    file_name   TEXT,                     -- del mensaje, no de getFile
    mime_type   TEXT,                     -- idem
    file_size   INTEGER,
    file_id     TEXT,
    text        TEXT,
    received_at TEXT NOT NULL,
    raw         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inbox_user ON inbox_update(user_id);
"""


def db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    return conn


def call(token: str, method: str, **params):
    url = API.format(token=token, method=method)
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=70) as r:
        payload = json.loads(r.read().decode())
    if not payload.get("ok"):
        raise RuntimeError(f"{method}: {payload}")
    return payload["result"]


def describe(update: dict) -> dict:
    """Extrae lo que el adaptador necesita, sin descargar nada todavía."""
    msg = update.get("message") or update.get("edited_message") or {}
    chat = msg.get("chat") or {}
    frm = msg.get("from") or {}
    row = {
        "update_id": update["update_id"],
        "chat_id": chat.get("id"),
        "user_id": frm.get("id"),
        "message_id": msg.get("message_id"),
        "kind": "other",
        "file_name": None,
        "mime_type": None,
        "file_size": None,
        "file_id": None,
        "text": msg.get("text"),
    }
    if "document" in msg:
        d = msg["document"]
        row.update(
            kind="document",
            # El nombre y el MIME se toman del MENSAJE: getFile no los conserva.
            file_name=d.get("file_name"),
            mime_type=d.get("mime_type"),
            file_size=d.get("file_size"),
            file_id=d.get("file_id"),
        )
    elif "photo" in msg:
        p = msg["photo"][-1]
        row.update(kind="photo", file_size=p.get("file_size"), file_id=p.get("file_id"))
    elif msg.get("text"):
        row["kind"] = "text"
    return row


def store(conn: sqlite3.Connection, row: dict, raw: dict) -> bool:
    """Inserta. Devuelve True si era nuevo, False si era un duplicado."""
    try:
        conn.execute(
            """INSERT INTO inbox_update
               (update_id, chat_id, user_id, message_id, kind, file_name, mime_type,
                file_size, file_id, text, received_at, raw)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                row["update_id"], row["chat_id"], row["user_id"], row["message_id"],
                row["kind"], row["file_name"], row["mime_type"], row["file_size"],
                row["file_id"], row["text"],
                time.strftime("%Y-%m-%dT%H:%M:%S"), json.dumps(raw, ensure_ascii=False),
            ),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def poll(token: str, conn: sqlite3.Connection, whitelist: set[int], dbpath: str) -> None:
    offset = None
    # Reanudar desde el último update_id guardado: así el reinicio no reprocesa.
    row = conn.execute("SELECT MAX(update_id) FROM inbox_update").fetchone()
    if row and row[0]:
        offset = row[0] + 1
        print(f"reanudando desde offset={offset} (último update_id={row[0]})")

    print("escuchando. Ctrl-C para parar.")
    while True:
        try:
            updates = call(token, "getUpdates", offset=offset or 0, timeout=50,
                           allowed_updates=json.dumps(["message"]))
        except urllib.error.HTTPError as e:
            print(f"HTTP {e.code}: {e.read().decode()[:200]}", file=sys.stderr)
            time.sleep(5)
            continue
        except Exception as e:  # noqa: BLE001 - el bucle no debe morir por red
            print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
            time.sleep(5)
            continue

        for update in updates:
            uid = update["update_id"]
            row_d = describe(update)
            sender = row_d["user_id"]

            if whitelist and sender not in whitelist:
                print(f"  [{uid}] RECHAZADO user_id={sender} (no está en la lista blanca)")
                offset = uid + 1
                continue

            is_new = store(conn, row_d, update)
            tag = "nuevo" if is_new else "DUPLICADO (ignorado)"
            print(f"  [{uid}] {tag} {row_d['kind']} de user={sender} "
                  f"file={row_d['file_name']} size={row_d['file_size']}")

            # Guardar ocurrió antes. Sólo ahora se confirma.
            offset = uid + 1


def report(dbpath: str) -> int:
    conn = db(dbpath)
    rows = conn.execute(
        "SELECT update_id, kind, file_name, file_size, received_at "
        "FROM inbox_update ORDER BY update_id"
    ).fetchall()

    if not rows:
        print("sin mensajes registrados.")
        return 1

    print(f"{len(rows)} mensajes en inbox_update\n")
    print(f"{'update_id':>10}  {'tipo':<9} {'tamaño':>9}  archivo")
    for uid, kind, name, size, _ in rows:
        print(f"{uid:>10}  {kind:<9} {str(size or '-'):>9}  {name or ''}")

    ids = [r[0] for r in rows]
    dups = len(ids) - len(set(ids))
    gaps = [b - a for a, b in zip(ids, ids[1:]) if b - a != 1]

    print()
    print(f"duplicados:      {dups}")
    print(f"huecos en la secuencia: {len(gaps)}"
          + (f" (saltos: {gaps})" if gaps else ""))
    print(f"en orden:        {'sí' if ids == sorted(ids) else 'NO'}")

    ok = dups == 0 and ids == sorted(ids)
    print(f"\nCRITERIO T1: {'CUMPLE' if ok else 'NO CUMPLE'}"
          " (en orden, sin duplicados)")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="T1 · bot mínimo de Telegram")
    ap.add_argument("--token-env", default="TELEGRAM_BOT_TOKEN",
                    help="variable de entorno con el token (nunca en la línea de comandos)")
    ap.add_argument("--db", default="data/t1_telegram.db")
    ap.add_argument("--whitelist", default="",
                    help="user_id permitidos, separados por coma")
    ap.add_argument("--poll", action="store_true", help="escuchar mensajes")
    ap.add_argument("--report", action="store_true", help="informe de orden y duplicados")
    args = ap.parse_args()

    os.makedirs(os.path.dirname(args.db) or ".", exist_ok=True)

    if args.report:
        return report(args.db)

    if not args.poll:
        ap.print_help()
        return 2

    token = os.environ.get(args.token_env, "").strip()
    if not token:
        print(f"falta la variable de entorno {args.token_env}.", file=sys.stderr)
        print("creá un bot con @BotFather y exportá el token.", file=sys.stderr)
        return 2

    whitelist = {int(x) for x in args.whitelist.split(",") if x.strip()}
    if not whitelist:
        print("aviso: sin --whitelist cualquier usuario que encuentre el bot "
              "puede escribirle.", file=sys.stderr)

    conn = db(args.db)
    try:
        poll(token, conn, whitelist, args.db)
    except KeyboardInterrupt:
        print("\ndetenido.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
