#!/usr/bin/env python3
"""T1 · Bot mínimo de Telegram: sonda larga, lista blanca e idempotencia.

Criterio del experimento (auditoría §15): apagar el bot, enviar 5 mensajes,
arrancarlo. Los mensajes llegan en orden y sin duplicados.

Uso:
    # el token va en .env, que ya está en .gitignore
    python scripts/t1_telegram.py --whitelist <tu_user_id> --poll
    # enviar 5 mensajes, Ctrl-C, volver a arrancar, enviar 5 más
    python scripts/t1_telegram.py --report

Sólo librería estándar. La base es SQLite y se crea sola.

Dos destinos para los mensajes de texto:

  - `/gasto <importe> [categoría] [nota]` y `/debe <persona> <importe>
    [concepto]` los registra Finance y contestan una línea (S8). Nada de saldos,
    historiales, totales ni listas de cuentas por el bot.
  - Todo lo demás sigue el camino de captura, sin cambios.

Este script es punto de composición, no módulo: importa los módulos y les da su
conexión. ADR 003 prohíbe que un módulo importe a otro, no que el arranque los
junte.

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
from pathlib import Path

# Ejecutado como script, sys.path[0] es `scripts/`, no la raíz del proyecto.
# Sin esto, `from core import ...` falla y la captura no funciona nunca.
RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
if str(RAIZ_PROYECTO) not in sys.path:
    sys.path.insert(0, str(RAIZ_PROYECTO))

API = "https://api.telegram.org/bot{token}/{method}"


def load_dotenv(start: str) -> str | None:
    """Carga el .env del proyecto sin pisar lo que ya esté en el entorno.

    Devuelve la ruta leída, o None. Nunca imprime valores: un token en un log
    es un token filtrado.
    """
    here = os.path.abspath(start)
    for _ in range(4):
        candidate = os.path.join(here, ".env")
        if os.path.isfile(candidate):
            with open(candidate, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    # El entorno real gana: permite sobreescribir sin editar el fichero.
                    if key and key not in os.environ:
                        os.environ[key] = value
            return candidate
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return None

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


def _descargar(token: str, file_id: str, timeout: float = 120.0) -> bytes:
    """Baja un archivo del bot. El enlace caduca en 1 h: se baja al momento."""
    info = call(token, "getFile", file_id=file_id)
    ruta = info.get("file_path")
    if not ruta:
        raise RuntimeError("getFile no devolvió file_path")
    url = f"https://api.telegram.org/file/bot{token}/{ruta}"
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


def _capturar_adjunto(token: str, fila: dict) -> str:
    """Guarda un documento en el vault. No lo procesa: cuarentena."""
    from core import config as cfg
    from modules.capture import service as cap

    tam = fila.get("file_size") or 0
    limite = cap.LIMITE_TELEGRAM_MB * 1024 * 1024
    if tam > limite:
        return (
            f"no se puede bajar: {tam / 1048576:.1f} MB y el límite del bot es "
            f"{cap.LIMITE_TELEGRAM_MB} MB"
        )

    try:
        contenido = _descargar(token, fila["file_id"])
    except Exception as exc:  # noqa: BLE001 - un adjunto no debe tumbar el bot
        return f"descarga falló: {type(exc).__name__}: {exc}"

    vault = next((v for v in cfg.cargar().vaults if v.nombre == "general"), None)
    if vault is None or not vault.presente:
        return "el vault general no está en este equipo"

    # Nombre y MIME vienen del mensaje: getFile no los conserva.
    r = cap.guardar_adjunto(
        vault.ruta,
        fila.get("file_name") or "documento",
        contenido,
        mime=fila.get("mime_type") or "",
    )
    if not r.ok:
        return f"no se guardó: {r.error}"
    return f"guardado: {r.nombre} ({r.bytes_ / 1024:,.0f} KB) -> Bandeja/adjuntos/"


def _comando_finance(texto: str) -> str | None:
    """Qué comando de Finance atiende el mensaje: `gasto`, `debe` o None.

    Puro a propósito: decidir el destino no necesita red ni base, así que se
    prueba con un string. `/debe` se mira antes de caer a captura, igual que
    `/gasto`.
    """
    from modules.finance import telegram as fin_tg

    if fin_tg.es_gasto(texto):
        return "gasto"
    if fin_tg.es_debe(texto):
        return "debe"
    return None


def _destino_de(texto: str) -> str:
    """A quién va un mensaje de texto: `finance` o `captura`.

    `/gasto` y `/debe` van a Finance (S8, S12) y todo lo demás sigue el camino de
    captura, sin cambios.
    """
    return "finance" if _comando_finance(texto) is not None else "captura"


def _finanzas():
    """Abre Finance sobre la base del producto. Devuelve (módulo, conexión).

    Este script es punto de composición, no módulo: importa Finance y le da su
    conexión, igual que hace con la captura. Las tablas se crean aquí porque el
    bot puede arrancar antes de que la web se haya abierto nunca.
    """
    from core import config as cfg
    from core import db
    from modules.finance.module import Finance

    conn = db.conectar(cfg.cargar().datos / "victoria.db")
    modulo = Finance(lambda: conn)
    db.inicializar(conn, modulo.tablas)
    return modulo, conn


def _registrar_finanzas(modulo, texto: str, update_id: int) -> str:
    """Registra el gasto o la deuda por el contrato del módulo.

    El comando lo decide `_comando_finance`, así que `/gasto` y `/debe` entran por
    la misma puerta y ninguno de los dos cae a captura.

    Un registro de dinero no debe tumbar el bot: cualquier fallo se cuenta en el
    log y el bucle sigue. La respuesta es siempre una línea, nunca un traceback.
    """
    if modulo is None:
        return "Finance no está disponible: no se registró nada"
    comando = _comando_finance(texto)
    if comando is None:
        return ""
    try:
        registrar = modulo.commands()[comando]
        return registrar(texto, update_id=update_id) or ""
    except Exception as exc:  # noqa: BLE001 - un registro no debe tumbar el bot
        return f"{comando} error: {type(exc).__name__}: {exc}"


def _capturar(texto: str) -> str:
    """Pasa un mensaje al módulo de captura. Devuelve la respuesta para el log.

    Sin LLM: reconocer `/libro` y escribir una línea no necesita modelo.
    """
    try:
        from core import config as cfg
        from modules.capture.module import Captura

        modulo = Captura(cfg.cargar().vaults)
        if not modulo.queries()["es_comando"](texto):
            return ""
        r = modulo.capturar(texto)
        if not r.ok:
            return f"captura falló: {r.error}"
        if r.duplicado:
            return f"ya estaba: {r.entrada.titulo}"
        return f"capturado: {r.entrada.titulo} -> {r.ruta.name}"
    except Exception as exc:  # noqa: BLE001 - una captura no debe tumbar el bot
        return f"captura error: {type(exc).__name__}: {exc}"


def poll(
    token: str,
    conn: sqlite3.Connection,
    whitelist: set[int],
    dbpath: str,
    finanzas=None,
) -> None:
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
            body = e.read().decode()[:200]
            if e.code in (401, 404):
                # Token inválido o revocado. Reintentar no lo arregla.
                print(f"HTTP {e.code}: {body}", file=sys.stderr)
                print("el token no es válido. revisá TELEGRAM_BOT_TOKEN en el .env.",
                      file=sys.stderr)
                raise SystemExit(2) from e
            print(f"HTTP {e.code}: {body}", file=sys.stderr)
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

            # `/gasto` y `/debe` los registra Finance; lo demás va a captura.
            if is_new and row_d["kind"] == "text" and row_d["text"]:
                if _destino_de(row_d["text"]) == "finance":
                    aviso = _registrar_finanzas(finanzas, row_d["text"], uid)
                else:
                    aviso = _capturar(row_d["text"])
                if aviso:
                    print(f"         {aviso}")

            # Un documento se baja y se guarda. No se procesa todavía.
            if is_new and row_d["kind"] == "document" and row_d["file_id"]:
                aviso = _capturar_adjunto(token, row_d)
                print(f"         {aviso}")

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
                    help="nombre de la variable con el token (nunca el token en la línea de comandos)")
    ap.add_argument("--env-file", default=None,
                    help="ruta al .env; por defecto se busca hacia arriba desde el script")
    ap.add_argument("--db", default="data/t1_telegram.db")
    ap.add_argument("--whitelist", default=None,
                    help="user_id permitidos, separados por coma; pisa a ALLOWED_USER_ID")
    ap.add_argument("--poll", action="store_true", help="escuchar mensajes")
    ap.add_argument("--report", action="store_true", help="informe de orden y duplicados")
    args = ap.parse_args()

    os.makedirs(os.path.dirname(args.db) or ".", exist_ok=True)

    # El .env del proyecto es la fuente normal; el entorno real puede pisarlo.
    env_path = args.env_file or load_dotenv(os.path.dirname(os.path.abspath(__file__)))

    if args.report:
        return report(args.db)

    if not args.poll:
        ap.print_help()
        return 2

    token = os.environ.get(args.token_env, "").strip()
    if not token:
        print(f"falta {args.token_env}.", file=sys.stderr)
        if env_path:
            print(f"leí {env_path} y no está ahí.", file=sys.stderr)
        else:
            print("no encontré ningún .env hacia arriba desde el script.", file=sys.stderr)
        print("creá un bot con @BotFather y agregá la línea al .env:", file=sys.stderr)
        print(f"  {args.token_env}=<token>", file=sys.stderr)
        return 2
    print(f"token cargado ({len(token)} caracteres)" + (f" desde {env_path}" if env_path else ""))

    # La lista blanca vive en el .env. El flag de línea de comandos la pisa.
    raw = args.whitelist
    if raw is None:
        raw = (os.environ.get("ALLOWED_USER_ID")
               or os.environ.get("TELEGRAM_WHITELIST")
               or "")
    whitelist: set[int] = set()
    for chunk in raw.replace(";", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            whitelist.add(int(chunk))
        except ValueError:
            print(f"aviso: '{chunk}' en ALLOWED_USER_ID no es un número; lo ignoro.",
                  file=sys.stderr)

    if whitelist:
        print(f"lista blanca: {sorted(whitelist)}")
    else:
        print("aviso: sin lista blanca, cualquier usuario que encuentre el bot "
              "puede escribirle. Poné ALLOWED_USER_ID en el .env.", file=sys.stderr)

    # Finance es opcional: sin él, el bot sigue capturando y `/gasto` avisa.
    try:
        finanzas, conn_fin = _finanzas()
    except Exception as exc:  # noqa: BLE001 - el bot no debe morir por Finance
        print(f"aviso: Finance no está disponible ({type(exc).__name__}: {exc}); "
              "/gasto y /debe no van a funcionar.", file=sys.stderr)
        finanzas, conn_fin = None, None

    conn = db(args.db)
    try:
        poll(token, conn, whitelist, args.db, finanzas)
    except KeyboardInterrupt:
        print("\ndetenido.")
    finally:
        if conn_fin is not None:
            conn_fin.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
