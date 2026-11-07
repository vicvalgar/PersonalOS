"""Configuración del proyecto.

Un solo lugar para cada cosa (00_INSTRUCCIONES_AGENTE.md §5):
  - claves y rutas de esta máquina  -> .env
  - proveedores de IA               -> providers.yaml
  - vaults                          -> vaults.yaml

Este módulo no imprime valores de secretos: sólo su presencia.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent


def cargar_env(ruta: Path | None = None) -> Path | None:
    """Carga el .env sin pisar lo que ya esté en el entorno real.

    Devuelve la ruta leída o None. Nunca imprime valores.
    """
    ruta = ruta or RAIZ / ".env"
    if not ruta.is_file():
        return None
    with ruta.open(encoding="utf-8", errors="replace") as fh:
        for linea in fh:
            linea = linea.strip()
            if not linea or linea.startswith("#") or "=" not in linea:
                continue
            clave, _, valor = linea.partition("=")
            clave = clave.strip()
            valor = valor.strip().strip('"').strip("'")
            if clave and clave not in os.environ:
                os.environ[clave] = valor
    return ruta


def _expandir(valor: str) -> str:
    """Expande ${VAR} y ~ en rutas. Nunca rutas absolutas literales (ADR 005)."""
    def reemplazo(m: re.Match[str]) -> str:
        return os.environ.get(m.group(1), "")

    return os.path.expanduser(re.sub(r"\$\{(\w+)\}", reemplazo, valor))


@dataclass(frozen=True)
class Vault:
    nombre: str
    ruta: Path
    clasificacion: str
    perfil: str
    bandeja: str
    incluir: tuple[str, ...]
    excluir: tuple[str, ...]
    clasificacion_por_carpeta: dict[str, str] = field(default_factory=dict)

    @property
    def presente(self) -> bool:
        """Un vault ausente no es un error: se saltea con aviso (ADR 005)."""
        return self.ruta.is_dir()

    def clasificacion_de(self, carpeta: str) -> str | None:
        """La carpeta sólo puede bajar el techo del vault, nunca subirlo.

        Devuelve la **más restrictiva** de las dos. Si la carpeta declara algo más
        abierto que el techo, gana el techo.
        """
        propia = self.clasificacion_por_carpeta.get(carpeta)
        if propia is None:
            return None  # carpeta no declarada: no se indexa
        orden = {"private": 0, "internal": 1, "public": 2}
        return propia if orden[propia] <= orden[self.clasificacion] else self.clasificacion


@dataclass(frozen=True)
class Config:
    raiz: Path
    datos: Path
    modelos: Path
    vaults: tuple[Vault, ...]
    proveedores: dict
    env_leido: Path | None

    def secreto(self, nombre: str) -> str | None:
        valor = os.environ.get(nombre, "").strip()
        return valor or None


def cargar(raiz: Path | None = None) -> Config:
    raiz = raiz or RAIZ
    env_leido = cargar_env(raiz / ".env")

    # Ojo: una variable definida pero vacía en el .env devuelve "", no el default.
    # `Path("")` es `.`, así que sin este `or` la base acababa en la raíz del repo.
    crudo_datos = _expandir(os.environ.get("VICTORIA_DATA_DIR", "")).strip() or "./data"
    datos = Path(crudo_datos)
    if not datos.is_absolute():
        datos = raiz / datos

    crudo_modelos = _expandir(os.environ.get("VICTORIA_MODELS_DIR", "")).strip() or "./models"
    modelos = Path(crudo_modelos)
    if not modelos.is_absolute():
        modelos = raiz / modelos

    vaults: list[Vault] = []
    ruta_vaults = raiz / "vaults.yaml"
    if ruta_vaults.is_file():
        crudo = yaml.safe_load(ruta_vaults.read_text(encoding="utf-8")) or {}
        for v in crudo.get("vaults", []):
            vaults.append(
                Vault(
                    nombre=v["nombre"],
                    ruta=Path(_expandir(v["ruta"])),
                    clasificacion=v.get("clasificacion", "private"),
                    perfil=v.get("perfil", "full"),
                    bandeja=v.get("bandeja", "") or "",
                    incluir=tuple(v.get("incluir") or ()),
                    excluir=tuple(v.get("excluir") or ()),
                    clasificacion_por_carpeta=dict(v.get("clasificacion_por_carpeta") or {}),
                )
            )

    proveedores: dict = {}
    ruta_prov = raiz / "providers.yaml"
    if ruta_prov.is_file():
        proveedores = yaml.safe_load(ruta_prov.read_text(encoding="utf-8")) or {}

    return Config(
        raiz=raiz,
        datos=datos,
        modelos=modelos,
        vaults=tuple(vaults),
        proveedores=proveedores,
        env_leido=env_leido,
    )
