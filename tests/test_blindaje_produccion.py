"""Pruebas de blindaje: simulacro backup/restore, deploy móvil atómico e invariantes de seguridad."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

import yaml

from core import backup, db, router as rt
from modules import registry
from modules.finance import service as fin
from modules.markets import service as mkt
from modules.trading import respaldo, service as trading

RAIZ = Path(__file__).resolve().parents[1]


def test_simulacro_restauracion_completo_sin_tocar_original(tmp_path):
    ruta_db = tmp_path / "victoria.db"
    conn = db.conectar(ruta_db)
    modulos = registry.construir(lambda: None)
    db.inicializar(conn, registry.tablas_de(modulos) + rt.TABLAS, version=1)
    try:
        cta = fin.crear_cuenta(conn, "Principal", "corriente", "EUR")
        fin.registrar(conn, cta, "2026-12-10", "ingreso", "1000,00", nota="Nómina")
        mkt.registrar(conn, mkt.Operacion(
            fecha="2026-12-01", instrumento="AAPL", clase="accion",
            tipo="compra", cantidad=Decimal("2"), precio=Decimal("100"),
        ))
        trading.guardar_tesis(conn, "AAPL", "Ecosistema sólido", precio_objetivo="250")
    finally:
        conn.close()

    sha_antes = hashlib.sha256(ruta_db.read_bytes()).hexdigest()
    res = backup.simulacro_restauracion(ruta_db)
    sha_despues = hashlib.sha256(ruta_db.read_bytes()).hexdigest()

    assert res.ok is True, res.detalle
    assert sha_antes == sha_despues
    assert res.tablas["finance_transaccion"] == 1
    assert res.tablas["markets_operacion"] == 1
    assert res.tablas["trading_tesis"] == 1


def test_deploy_mobile_ps1_sintaxis_y_contratos_atomicos():
    script = RAIZ / "scripts" / "deploy-mobile.ps1"
    texto = script.read_text(encoding="utf-8")
    assert "victoria-prev.tar.gz" in texto
    assert "/api/proactivo/alertas" in texto
    assert "Rollback completed" in texto

    if sys.platform == "win32" and shutil.which("powershell"):
        cmd = (
            "$errs = $null; $toks = $null; "
            f"[void][System.Management.Automation.Language.Parser]::ParseFile('{script}', [ref]$toks, [ref]$errs); "
            "if ($errs.Count -gt 0) { $errs | ForEach-Object { Write-Error $_.Message }; exit 1 }"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert proc.returncode == 0, proc.stderr


def test_invariantes_seguridad_y_exclusion_gemini_asesor():
    prov_txt = (RAIZ / "providers.yaml").read_text(encoding="utf-8")
    for prefijo in ("AIza", "gsk_", "sk-or-"):
        assert prefijo not in prov_txt

    assert "gemini" in respaldo.EXCLUIDOS_ASESOR
    assert "gemini-paid" in respaldo.EXCLUIDOS_ASESOR
    assert "gemini-free" in respaldo.EXCLUIDOS_ASESOR
    assert "gemini-free-2" in respaldo.EXCLUIDOS_ASESOR

    conf = rt.cargar_configuracion(yaml.safe_load(prov_txt))
    entorno_falso = {
        p.clave_env: "clave-prueba"
        for p in conf.proveedores
        if getattr(p, "clave_env", "")
    }
    router_falso = rt.Router(conf, entorno=entorno_falso)
    for nombre, _modelo in respaldo.proveedores_rotacion(router_falso):
        assert "gemini" not in nombre.lower()
