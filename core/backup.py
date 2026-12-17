"""Copias de seguridad y simulacro de restauración (regla dura 9).

Qué se respalda y por qué:

  - **La base operativa** (`data/victoria.db`). Es el único dato original que no
    vive en ningún otro sitio. El vault son archivos, y ya lo cubren Syncthing y
    Git; los índices son derivados y se reconstruyen (ADR 001).
  - **NO se respalda `.env`.** Contiene claves en texto plano y las claves se
    regeneran desde el proveedor. Una copia de secretos es más riesgo que
    comodidad.

Regla que este módulo hace cumplir: **una copia no cuenta hasta que se restauró.**
`verificar()` abre la copia, comprueba la integridad y compara las tablas con el
original. Si eso falla, la copia no sirve.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

EXT = ".db"


@dataclass
class Resultado:
    ok: bool
    ruta: Path | None = None
    detalle: list[str] = field(default_factory=list)
    tablas: dict[str, int] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return self.ok


def _sello() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def crear(ruta_db: Path, destino: Path, etiqueta: str = "") -> Resultado:
    """Copia en caliente con la API de backup de SQLite.

    `Connection.backup()` es seguro con WAL activo y con el servidor corriendo:
    no hay que parar nada ni copiar archivos a mano.
    """
    detalle: list[str] = []
    if not ruta_db.is_file():
        return Resultado(ok=False, detalle=[f"no existe la base: {ruta_db}"])

    destino.mkdir(parents=True, exist_ok=True)
    sufijo = f"-{etiqueta}" if etiqueta else ""
    salida = destino / f"victoria-{_sello()}{sufijo}{EXT}"

    origen = sqlite3.connect(ruta_db)
    try:
        copia = sqlite3.connect(salida)
        try:
            origen.backup(copia)
        finally:
            copia.close()
    finally:
        origen.close()

    detalle.append(f"copiada a {salida.name} ({salida.stat().st_size:,} bytes)")
    return Resultado(ok=True, ruta=salida, detalle=detalle)


def _tablas_y_filas(conn: sqlite3.Connection) -> dict[str, int]:
    nombres = [
        f["name"]
        for f in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    conteo: dict[str, int] = {}
    for nombre in nombres:
        conteo[nombre] = conn.execute(f'SELECT COUNT(*) AS n FROM "{nombre}"').fetchone()["n"]
    return conteo


def verificar(
    ruta_backup: Path, ruta_db: Path | None = None, *, comparar_filas: bool = True
) -> Resultado:
    """Simulacro de restauración.

    1. Abre la copia y corre `PRAGMA integrity_check`.
    2. Cuenta las filas de cada tabla.
    3. Si se da la base original, compara tabla por tabla.

    `comparar_filas=False` sirve para el caso de restauración: si la base viva
    perdió datos, la copia **tiene que** tener más filas. Que falten tablas sigue
    siendo un fallo en los dos casos.
    """
    detalle: list[str] = []
    if not ruta_backup.is_file():
        return Resultado(ok=False, detalle=[f"no existe la copia: {ruta_backup}"])

    try:
        copia = sqlite3.connect(ruta_backup)
        copia.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        return Resultado(ok=False, detalle=[f"no se pudo abrir: {exc}"])

    try:
        try:
            integridad = copia.execute("PRAGMA integrity_check").fetchone()[0]
        except sqlite3.DatabaseError as exc:
            # Un archivo que no es SQLite falla aquí, no al abrirlo.
            return Resultado(ok=False, detalle=[f"no es una base de datos válida: {exc}"])
        if integridad != "ok":
            return Resultado(ok=False, detalle=[f"integridad: {integridad}"])

        tablas_copia = _tablas_y_filas(copia)
        detalle.append(f"integridad ok · {len(tablas_copia)} tablas")

        if ruta_db is None or not ruta_db.is_file():
            detalle.append("sin original para comparar: sólo se comprobó la integridad")
            return Resultado(ok=True, ruta=ruta_backup, detalle=detalle, tablas=tablas_copia)

        original = sqlite3.connect(ruta_db)
        original.row_factory = sqlite3.Row
        try:
            tablas_original = _tablas_y_filas(original)
        finally:
            original.close()

        faltan = set(tablas_original) - set(tablas_copia)
        sobran = set(tablas_copia) - set(tablas_original)
        if faltan:
            detalle.append(f"FALTAN tablas en la copia: {sorted(faltan)}")
        if sobran:
            detalle.append(f"sobran tablas en la copia: {sorted(sobran)}")

        # La copia puede tener menos filas que el original si hubo escrituras
        # después; lo que no puede es tener MÁS en una tabla del original, salvo
        # que estemos restaurando, donde tener más es justamente el objetivo.
        desajustes: list[str] = []
        if comparar_filas:
            desajustes = [
                f"{t}: original {tablas_original[t]} vs copia {tablas_copia[t]}"
                for t in sorted(set(tablas_original) & set(tablas_copia))
                if tablas_copia[t] > tablas_original[t]
            ]
            if desajustes:
                detalle.append(
                    "la copia tiene más filas que el original: " + "; ".join(desajustes)
                )

        ok = not faltan and not desajustes
        if ok:
            detalle.append("tablas y conteos coherentes con el original")
        return Resultado(ok=ok, ruta=ruta_backup, detalle=detalle, tablas=tablas_copia)
    finally:
        copia.close()


def listar(destino: Path) -> list[dict]:
    if not destino.is_dir():
        return []
    salida = []
    for f in sorted(destino.glob(f"*{EXT}"), reverse=True):
        st = f.stat()
        salida.append(
            {
                "nombre": f.name,
                "bytes": st.st_size,
                "modificado": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            }
        )
    return salida


def rotar(destino: Path, mantener: int = 7) -> list[Path]:
    """Conserva las N más recientes. Devuelve las borradas."""
    copias = sorted(destino.glob(f"*{EXT}"), reverse=True)
    borradas: list[Path] = []
    for vieja in copias[mantener:]:
        vieja.unlink()
        borradas.append(vieja)
    return borradas


def restaurar(ruta_backup: Path, ruta_db: Path, *, forzar: bool = False) -> Resultado:
    """Restaura una copia sobre la base viva.

    Nunca pisa una base existente sin `forzar`. El archivo actual se conserva
    como `.antes-de-restaurar` para no destruir nada en caso de error.

    Tres cuidado que este camino exige (auditoría 14-11, P0-3):

      - **La copia se verifica sola**, no contra la base viva. Si la base viva
        está corrupta (justo el caso en que se restaura) o es una versión más
        nueva de código, comparar contra ella revienta sin capturar o rechaza
        una copia buena. La copia que pasa `integrity_check` es el destino de
        verdad; al arrancar, `CREATE TABLE IF NOT EXISTS` repone las tablas
        nuevas que una copia vieja no traiga.
      - **No se copia el archivo a mano.** Con WAL activo, copiar `victoria.db`
        solo lava el contenido viejo del `-wal` sobre la copia restaurada.
        Se abre la copia con SQLite y se escribe a un temporal con la API de
        backup (la misma de `crear`), que ya conoce la agenda.
      - **Se reemplaza con `os.replace`,** atómico en el mismo sistema de
        ficheros, y se borran los `-wal`/`-shm` del destino: unos acompañan a
        la base vieja y reaplicarían transacciones ya levantadas.

    El servidor debe estar parado mientras se restaura: mientras corre, una
    escritura entre el checkpoint y el replace volvería a bifurcar la base.
    """
    if not ruta_backup.is_file():
        return Resultado(ok=False, detalle=[f"no existe la copia: {ruta_backup}"])

    # La copia se verifica sola: su integridad es lo que importa (P0-3). La
    # comparación contra la base viva pasa a ser informativa, y aguantada con
    # try: si la viva está corrupta — justo el caso en que se restaura — o es
    # más nueva que la copia, no debe decidir nada. Al arrancar,
    # `CREATE TABLE IF NOT EXISTS` repone las tablas que una copia vieja no traiga.
    comprobacion = verificar(ruta_backup)
    if not comprobacion.ok:
        return Resultado(
            ok=False, detalle=["la copia no pasa la verificación"] + comprobacion.detalle
        )

    if ruta_db.exists() and not forzar:
        return Resultado(
            ok=False,
            detalle=[f"{ruta_db} ya existe. Usá --forzar para reemplazarla."],
        )

    detalle: list[str] = []

    # Informativa: qué cuenta la copia contra la base viva, si se puede abrir.
    # Nunca decide el fallo; sólo avisa en el detalle.
    if ruta_db.is_file():
        try:
            comparada = verificar(ruta_backup, ruta_db, comparar_filas=False)
            for linea in comparada.detalle:
                if "tablas" in linea:
                    detalle.append("aviso · " + linea)
        except sqlite3.Error:
            detalle.append("aviso · la base viva no se pudo leer para comparar (¿corrupta?)")

    ruta_db.parent.mkdir(parents=True, exist_ok=True)

    # Lo mejor posible antes de tocar nada: vaciar el WAL a la base viva para
    # que el respaldo previo no pierda transacciones. Si la base no abre o no
    # responde, la restauración sigue: restore sobre corrupta es el caso real.
    if ruta_db.is_file():
        try:
            viva = sqlite3.connect(ruta_db)
            try:
                viva.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                viva.close()
        except sqlite3.Error:
            detalle.append("la base viva no aceptó el checkpoint (¿corrupta?): se sigue igual")

    respaldo_previo = None
    if ruta_db.exists():
        respaldo_previo = ruta_db.with_suffix(ruta_db.suffix + ".antes-de-restaurar")
        shutil.copy2(ruta_db, respaldo_previo)

    # La copia se escribe a un temporal con la API de backup y entra con
    # `os.replace`: o está la base entera vieja o la entera nueva, nunca un
    # archivo a medias por un corte a mitad.
    temporal = ruta_db.with_suffix(ruta_db.suffix + ".restaurando")
    temporal.unlink(missing_ok=True)
    origen = sqlite3.connect(ruta_backup)
    try:
        salida = sqlite3.connect(temporal)
        try:
            origen.backup(salida)
        finally:
            salida.close()
    finally:
        origen.close()

    os.replace(temporal, ruta_db)
    # Los acompañantes de la base vieja ya no corresponden: reaplicarían
    # transacciones que el checkpoint vació.
    ruta_db.with_name(ruta_db.name + "-wal").unlink(missing_ok=True)
    ruta_db.with_name(ruta_db.name + "-shm").unlink(missing_ok=True)

    detalle.append(f"restaurada {ruta_backup.name} sobre {ruta_db.name}")
    if respaldo_previo:
        detalle.append(f"la base anterior se conservó como {respaldo_previo.name}")
    return Resultado(ok=True, ruta=ruta_db, detalle=detalle)


def simulacro_restauracion(
    ruta_db: Path,
    *,
    directorio_trabajo: Path | None = None,
) -> Resultado:
    """Ejecuta un simulacro completo crear → verificar → restaurar → verificar sin tocar `ruta_db`."""
    detalle: list[str] = []

    def _correr(workdir: Path) -> Resultado:
        workdir.mkdir(parents=True, exist_ok=True)
        res_crear = crear(ruta_db, workdir, etiqueta="simulacro")
        detalle.extend(res_crear.detalle)
        if not res_crear.ok or res_crear.ruta is None:
            return Resultado(ok=False, ruta=None, detalle=detalle)

        res_verif_copia = verificar(res_crear.ruta, ruta_db, comparar_filas=True)
        detalle.extend(res_verif_copia.detalle)
        if not res_verif_copia.ok:
            return Resultado(
                ok=False, ruta=None, detalle=detalle, tablas=res_verif_copia.tablas
            )

        destino_rest = workdir / "restaurada.db"
        res_rest = restaurar(res_crear.ruta, destino_rest, forzar=True)
        detalle.extend(res_rest.detalle)
        if not res_rest.ok:
            return Resultado(
                ok=False, ruta=None, detalle=detalle, tablas=res_verif_copia.tablas
            )

        res_verif_rest = verificar(destino_rest, ruta_db, comparar_filas=True)
        detalle.extend(res_verif_rest.detalle)
        return Resultado(
            ok=res_verif_rest.ok,
            ruta=None,
            detalle=detalle,
            tablas=res_verif_rest.tablas,
        )

    if directorio_trabajo is not None:
        return _correr(Path(directorio_trabajo))

    with tempfile.TemporaryDirectory(prefix="victoria-simulacro-") as tmp:
        return _correr(Path(tmp))
