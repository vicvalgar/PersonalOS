"""Pruebas del motor de Segundo Cerebro (`core/cerebro.py`) y sus rutas `/api/cerebro/*`."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import cerebro, db


def _crear_vault_ejemplo(raiz: Path) -> Path:
    (raiz / ".obsidian").mkdir(parents=True)
    (raiz / ".obsidian" / "workspace.md").write_text("ignorar", encoding="utf-8")
    (raiz / "_server-backups").mkdir()
    (raiz / "_server-backups" / "backup.md").write_text("ignorar", encoding="utf-8")
    (raiz / ".victoria").mkdir()
    (raiz / ".victoria" / "oculto.md").write_text("ignorar", encoding="utf-8")

    conceptos = raiz / "Conceptos"
    conceptos.mkdir()
    (conceptos / "Diferenciación automática.md").write_text(
        "---\n"
        'title: "Diferenciación automática"\n'
        "tags: [ml, matematicas]\n"
        "---\n\n"
        "# Diferenciación automática\n\n"
        "![[automatic-diff.svg]]\n\n"
        "## Regla de la cadena\n\n"
        "La diferenciación automática aplica la [[Regla de la cadena]] paso a paso.\n"
        "También se relaciona con [[Descenso por el gradiente]] y [[Nota Inexistente]].\n",
        encoding="utf-8",
    )
    (conceptos / "Regla de la cadena.md").write_text(
        "---\n"
        'title: "Regla de la cadena"\n'
        "tags: [matematicas]\n"
        "---\n\n"
        "Derivada compuesta fundamental para redes neuronales.\n",
        encoding="utf-8",
    )
    (conceptos / "Descenso por el gradiente.md").write_text(
        "---\n"
        'title: "Descenso por el gradiente"\n'
        "tags: [ml]\n"
        "---\n\n"
        "Optimización iterativa de funciones de pérdida.\n",
        encoding="utf-8",
    )
    (conceptos / "Nota Huérfana.md").write_text(
        "Nota sin frontmatter ni enlaces entrantes o salientes.\n",
        encoding="utf-8",
    )

    bandeja = raiz / "Bandeja"
    bandeja.mkdir()
    (bandeja / "regalos-3d-mama.md").write_text(
        "---\ntitle: \"Regalos 3D mamá\"\n---\nFigura impresa en 3D.\n",
        encoding="utf-8",
    )
    (bandeja / "regalos-3d-mama-alba.md").write_text(
        "---\ntitle: \"Regalos 3D mamá Alba\"\n---\nFigura impresa en 3D.\n",
        encoding="utf-8",
    )

    # Subcarpeta relativa estilo ChatGPT Inbox -> Destilados
    piloto = raiz / "ChatGPT Inbox" / "Piloto"
    dest = piloto / "Destilados"
    dest.mkdir(parents=True)
    (dest / "2026-10-10 Nota destilada.md").write_text(
        "---\ntitle: \"Nota destilada\"\n---\nContenido.\n",
        encoding="utf-8",
    )
    (piloto / "Indice.md").write_text(
        "---\ntitle: \"Índice\"\n---\nVer [[Destilados/2026-10-10 Nota destilada]].\n",
        encoding="utf-8",
    )
    return raiz


@pytest.fixture()
def conn(tmp_path):
    conexion = db.conectar(tmp_path / "cerebro.db")
    db.inicializar(conexion, [], version=1)
    yield conexion
    conexion.close()


# --- 1. Indexación incremental, exclusiones y borrado -----------------------

def test_indexacion_incremental_excluye_carpetas_y_elimina_borradas(conn, tmp_path):
    vault = _crear_vault_ejemplo(tmp_path / "OBSIDIAN_CEREBRO")

    r1 = cerebro.indexar_directorio(conn, "general", vault)
    assert r1["ok"] is True
    assert r1["total"] == 8
    assert r1["indexadas"] == 8
    assert r1["eliminadas"] == 0

    # Segunda pasada sin cambios: 0 actualizadas
    r2 = cerebro.indexar_directorio(conn, "general", vault)
    assert r2["indexadas"] == 0
    assert r2["actualizadas"] == 0
    assert r2["sin_cambios"] == 8

    # Modificar una nota y borrar otra
    (vault / "Conceptos" / "Regla de la cadena.md").write_text(
        "---\ntitle: \"Regla de la cadena\"\ntags: [matematicas]\n---\n\nActualizada.\n",
        encoding="utf-8",
    )
    (vault / "Conceptos" / "Nota Huérfana.md").unlink()

    r3 = cerebro.indexar_directorio(conn, "general", vault)
    assert r3["actualizadas"] == 1
    assert r3["eliminadas"] == 1
    assert r3["total"] == 7

    # `![[automatic-diff.svg]]` no entra como enlace ni enlace roto
    rotos = conn.execute(
        "SELECT destino_raw FROM cerebro_enlace WHERE destino_ruta = ''"
    ).fetchall()
    assert [x["destino_raw"] for x in rotos] == ["Nota Inexistente"]


# --- 2. Búsqueda FTS5 sin tildes y cita con encabezado -----------------------

def test_buscar_fts5_sin_tildes_y_cita_con_encabezado(conn, tmp_path):
    vault = _crear_vault_ejemplo(tmp_path / "OBSIDIAN_CEREBRO")
    cerebro.indexar_directorio(conn, "general", vault)

    hits = cerebro.buscar(conn, "diferenciacion cadena")
    assert len(hits) >= 1
    primero = hits[0]
    assert primero["ruta"] == "Conceptos/Diferenciación automática.md"
    assert primero["cita"].startswith("general:Conceptos/Diferenciación automática.md#")
    assert "Regla de la cadena" in primero["cita"]


# --- 3. Grafo y lint_vault ---------------------------------------------------

def test_grafo_y_lint_vault(conn, tmp_path):
    vault = _crear_vault_ejemplo(tmp_path / "OBSIDIAN_CEREBRO")
    cerebro.indexar_directorio(conn, "general", vault)

    grafo = cerebro.grafo_nota(conn, "Regla de la cadena")
    assert grafo["ok"] is True
    assert grafo["nota"]["ruta"] == "Conceptos/Regla de la cadena.md"
    assert [e["origen_ruta"] for e in grafo["entrantes"]] == [
        "Conceptos/Diferenciación automática.md"
    ]
    assert any(r["ruta"] == "Conceptos/Descenso por el gradiente.md" for r in grafo["relacionadas"])

    lint = cerebro.lint_vault(conn)
    assert lint["ok"] is True
    assert lint["totales"]["enlaces_rotos"] == 1
    assert lint["totales"]["huerfanas"] == 1
    assert lint["totales"]["sin_frontmatter"] == 1
    assert lint["totales"]["posibles_duplicados"] >= 1
    assert lint["totales"]["bandeja_pendiente"] == 2


# --- 4. Triage diario con modelo chico y caída segura a cuarentena -----------

def test_clasificar_o_encolar_local_y_cuarentena(conn, tmp_path):
    vault = _crear_vault_ejemplo(tmp_path / "OBSIDIAN_CEREBRO")
    cerebro.indexar_directorio(conn, "general", vault)

    # 4a) Nota corta + modelo chico con buena confianza: filtra enlaces inventados
    def mock_ok(_sys, _usr):
        return {
            "titulo": "Backpropagation en redes",
            "carpeta": "Conceptos",
            "tags": ["#ml", "calculo"],
            "enlaces": ["Regla de la cadena", "Nota Inventada Que No Existe"],
            "resumen": "Usa la regla de la cadena para propagar gradientes.",
            "confianza": 0.88,
            "requiere_modelo_grande": False,
        }

    res_ok = cerebro.clasificar_o_encolar(
        conn,
        "Backpropagation usa la regla de la cadena para actualizar pesos.",
        titulo="Backpropagation",
        llamar_local=mock_ok,
    )
    assert res_ok["modo"] == "local_chico"
    assert res_ok["propuesta"]["carpeta"] == "Conceptos"
    assert res_ok["propuesta"]["enlaces"] == ["Regla de la cadena"]
    assert res_ok["propuesta"]["tags"] == ["ml", "calculo"]

    # 4b) Nota larga (> 450 palabras) -> cuarentena sin llamar al local
    texto_largo = " ".join(["gradiente"] * 460)
    res_largo = cerebro.clasificar_o_encolar(
        conn,
        texto_largo,
        titulo="Apunte largo",
        llamar_local=lambda *_: pytest.fail("no debía llamar al modelo local"),
    )
    assert res_largo["modo"] == "cuarentena"
    assert res_largo["nuevo"] is True

    # 4c) Consulta de síntesis -> cuarentena automática + idempotente si se repite
    res_sint = cerebro.clasificar_o_encolar(
        conn,
        "Quiero comparar todas mis notas de cálculo y generar un mapa de contenido.",
        llamar_local=lambda *_: pytest.fail("no debía llamar al modelo local"),
    )
    assert res_sint["modo"] == "cuarentena"
    res_sint_rep = cerebro.clasificar_o_encolar(
        conn,
        "Quiero comparar todas mis notas de cálculo y generar un mapa de contenido.",
        llamar_local=lambda *_: pytest.fail("no debía llamar al modelo local"),
    )
    assert res_sint_rep["cuarentena_id"] == res_sint["cuarentena_id"]
    assert res_sint_rep["nuevo"] is False

    # 4d) Modelo chico cae o da baja confianza -> cuarentena segura
    res_baja = cerebro.clasificar_o_encolar(
        conn,
        "Idea ambigua sobre arquitecturas híbridas.",
        llamar_local=lambda *_: {"confianza": 0.35, "requiere_modelo_grande": False},
    )
    assert res_baja["modo"] == "cuarentena"

    def mock_caido(*_):
        raise ConnectionRefusedError("puerto cerrado")

    res_err = cerebro.clasificar_o_encolar(
        conn,
        "Otra idea corta cuando el servidor local está apagado.",
        llamar_local=mock_caido,
    )
    assert res_err["modo"] == "cuarentena"


# --- 5. Procesado de cuarentena del fin de semana sin pisar .md --------------

def test_procesar_y_resolver_cuarentena_no_pisa_markdown(conn, tmp_path):
    vault = _crear_vault_ejemplo(tmp_path / "OBSIDIAN_CEREBRO")
    cerebro.indexar_directorio(conn, "general", vault)
    ruta_nota = "Conceptos/Diferenciación automática.md"
    contenido_original = (vault / ruta_nota).read_text(encoding="utf-8")

    qid, _ = cerebro.encolar_cuarentena(
        conn,
        tipo="destilar_nota",
        peticion="Sintetizar diferenciación automática y regla de la cadena.",
        motivo="síntesis semanal",
        vault="general",
        ruta=ruta_nota,
    )

    prompts_vistos = []

    def mock_grande(sys_p, usr_p):
        prompts_vistos.append((sys_p, usr_p))
        return "# Propuesta de síntesis\n\nConectar con [[Regla de la cadena]].", "mistral/mistral-large"

    proc = cerebro.procesar_cuarentena(
        conn, mock_grande, limite=5, vault_dirs={"general": vault}
    )
    assert proc["ok"] is True
    assert len(proc["procesados"]) == 1
    assert proc["pendientes_restantes"] == 0
    assert "Diferenciación automática" in prompts_vistos[0][1]

    # Regla dura 3: el Markdown original no se tocó ni un byte.
    assert (vault / ruta_nota).read_text(encoding="utf-8") == contenido_original

    listas = cerebro.listar_cuarentena(conn, estado="propuesta_lista")
    assert len(listas) == 1
    assert listas[0]["id"] == qid
    assert "Propuesta de síntesis" in listas[0]["propuesta"]

    resuelto = cerebro.resolver_cuarentena(conn, qid, "aprobar")
    assert resuelto == {"ok": True, "id": qid, "estado": "aprobada"}


# --- 6. Endpoints FastAPI /api/cerebro/* -------------------------------------

def test_endpoints_api_cerebro(tmp_path, monkeypatch):
    dir_tmp = Path(tempfile.mkdtemp(prefix="victoria-cerebro-http-"))
    try:
        monkeypatch.setenv("VICTORIA_DATA_DIR", str(dir_tmp))
        vault = _crear_vault_ejemplo(tmp_path / "OBSIDIAN_CEREBRO")
        monkeypatch.setenv("VICTORIA_VAULT_ROOT", str(vault))

        import app as shell

        monkeypatch.setattr(shell, "RUTA_DB", dir_tmp / "victoria.db")
        monkeypatch.setattr(
            shell,
            "_vaults_para_cerebro",
            lambda: [{"nombre": "general", "ruta": vault, "excluir": cerebro.EXCLUIR_DEFECTO, "incluir": ()}],
        )
        with shell.conexion() as c:
            db.inicializar(c, [])

        with TestClient(shell.app) as client:
            r_idx = client.post("/api/cerebro/indexar")
            assert r_idx.status_code == 200
            assert r_idx.json()["total_notas"] >= 6

            r_bus = client.get("/api/cerebro/buscar", params={"q": "diferenciacion"})
            assert r_bus.status_code == 200
            assert r_bus.json()["total"] >= 1

            r_gr = client.get("/api/cerebro/grafo", params={"nota": "Regla de la cadena"})
            assert r_gr.status_code == 200
            assert r_gr.json()["ok"] is True

            r_ln = client.get("/api/cerebro/lint")
            assert r_ln.status_code == 200
            assert r_ln.json()["totales"]["enlaces_rotos"] == 1

            r_enc = client.post(
                "/api/cerebro/encolar",
                json={"peticion": "Comparar apuntes del máster", "motivo": "test"},
            )
            assert r_enc.status_code == 200
            qid = r_enc.json()["id"]

            r_tri = client.post(
                "/api/cerebro/triage",
                json={"texto": "Comparar todas mis notas y crear un MOC"},
            )
            assert r_tri.status_code == 200
            assert r_tri.json()["modo"] == "cuarentena"

            r_cua = client.get("/api/cerebro/cuarentena", params={"estado": "pendiente"})
            assert r_cua.status_code == 200
            assert r_cua.json()["total"] == 2

            r_res = client.post(
                f"/api/cerebro/cuarentena/{qid}/resolver",
                json={"decision": "descartar"},
            )
            assert r_res.status_code == 200
            assert r_res.json()["estado"] == "descartada"
    finally:
        shutil.rmtree(dir_tmp, ignore_errors=True)
