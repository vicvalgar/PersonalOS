"""Configuración del proyecto.

Un solo lugar para cada cosa (00_INSTRUCCIONES_AGENTE.md §5):
  - claves y rutas de esta máquina  -> .env
  - proveedores de IA               -> providers.yaml
  - vaults                          -> vaults.yaml
  - buzón de la nube                -> buzon.yaml

Este módulo no imprime valores de secretos: sólo su presencia.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent


def _valor_env(valor: str) -> str:
    """El valor de una línea del `.env`, sin comillas ni comentario al final.

    El comentario se corta sólo si empieza con espacio: `abc#def` es un valor
    legítimo (un token, una contraseña) y `123  # mi id` es un valor con nota.
    Un valor entrecomillado se toma tal cual, para que una almohadilla dentro de
    las comillas no se pierda.
    """
    valor = valor.strip()
    # Entrecomillado entero: la almohadilla de dentro es parte del valor.
    if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
        return valor[1:-1]
    # Comilla de apertura con su cierre y algo después: `"x" # nota`.
    entrecomillado = re.match(r"^([\"'])(.*?)\1\s*(?:#.*)?$", valor)
    if entrecomillado:
        return entrecomillado.group(2)
    corte = re.search(r"\s#", valor)
    if corte:
        valor = valor[: corte.start()]
    return valor.strip()


def _sin_dotenv() -> bool:
    """¿La carga del `.env` está apagada por decisión de quien arranca?

    Existe porque este módulo escribe el `.env` en `os.environ`, que en la app es
    lo correcto y en la suite es una fuga: un test que llegue a la red del bot
    saldría con el token real de la máquina. La suite enciende esta bandera en
    `tests/conftest.py`.

    Es un interruptor explícito y no una detección de pytest: el mismo módulo
    corre en la app, en los scripts y en la suite, y lo que las distingue es
    cómo se arrancan, no un detalle del importador.
    """
    return os.environ.get("VICTORIA_SIN_DOTENV", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def cargar_env(ruta: Path | None = None) -> Path | None:
    """Carga el .env sin pisar lo que ya esté en el entorno real.

    Devuelve la ruta leída o None. Nunca imprime valores. Con
    `VICTORIA_SIN_DOTENV` encendida no lee nada y no toca el entorno.
    """
    if _sin_dotenv():
        return None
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
            if clave.startswith("export "):
                clave = clave[len("export ") :].strip()
            valor = _valor_env(valor)
            if clave and clave not in os.environ:
                os.environ[clave] = valor
    return ruta


def _expandir(valor: str) -> str:
    """Expande ${VAR} y ~ en rutas. Nunca rutas absolutas literales (ADR 005)."""
    def reemplazo(m: re.Match[str]) -> str:
        return os.environ.get(m.group(1), "")

    return os.path.expanduser(re.sub(r"\$\{(\w+)\}", reemplazo, valor))


def _es_directorio(ruta: Path) -> bool:
    """Comprueba si `ruta` es un directorio sin fallar por permisos (p. ej. `/root` en Linux)."""
    try:
        return ruta.is_dir()
    except OSError:
        return False


def _resolver_ruta_vault(nombre: str, cruda: str) -> Path:
    """Resuelve la ruta de un vault, permitiendo `VICTORIA_VAULT_ROOT` o ruta móvil para `general`."""
    ruta = Path(_expandir(cruda))
    if nombre == "general":
        env_root = (os.environ.get("VICTORIA_VAULT_ROOT") or "").strip()
        if env_root:
            return Path(_expandir(env_root))
        if not _es_directorio(ruta):
            movil_default = Path("/root/vaults/OBSIDIAN_CEREBRO")
            if _es_directorio(movil_default):
                return movil_default
    return ruta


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
        return _es_directorio(self.ruta)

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
class Buzon:
    """El buzón de la nube tal como lo declara `buzon.yaml` (S4 de buzon-nube.md).

    `ruta` en `None` es el estado «sin configurar», y es el estado por defecto:
    el fichero es opcional y un buzón mal puesto no puede impedir abrir la app.
    La pantalla lo dice en vez de fingir que hay una carpeta.

    `traer` es el comando con el que el usuario baja lo nuevo del repo —el
    `git pull` de su config—, y **nunca** un dato de una petición: es texto del
    fichero que el dueño de la máquina escribe. Si algún día alguien acepta una
    ruta por query string y la mete acá, el botón de la bandeja se convierte en
    ejecución remota de comandos.
    """

    ruta: Path | None = None
    traer: str = ""

    @property
    def configurado(self) -> bool:
        """¿Hay una carpeta declarada a la que beber? Sin ella, no hay buzón."""
        return self.ruta is not None

    @property
    def comando_traer(self) -> str:
        """Cómo se baja lo nuevo: el comando del usuario, o el `pull` de siempre.

        El buzón es un repo git por contrato —el Worker commitea ahí—, así que sin
        comando configurado se usa `git pull --ff-only` sobre su carpeta. Sin este
        valor por defecto, la pasada lee la carpeta y **nunca lo nuevo**: el bot
        parece mudo y no hay forma de adivinar que el problema era un `traer`
        vacío. Pasó de verdad.

        `--ff-only` a propósito: si el clon local divergió, prefiero que falle y
        se vea a que un `merge` invente un commit en la cola.
        """
        if self.traer:
            return self.traer
        if self.ruta is None:
            return ""
        return f'git -C "{self.ruta}" pull --ff-only'


@dataclass(frozen=True)
class Config:
    raiz: Path
    datos: Path
    modelos: Path
    vaults: tuple[Vault, ...]
    proveedores: dict
    env_leido: Path | None
    # Con valor por defecto y al final: se puede construir un `Config` sin
    # saber que existe un buzón (los dobles de los tests, por ejemplo).
    buzon: Buzon = field(default_factory=Buzon)

    def secreto(self, nombre: str) -> str | None:
        valor = os.environ.get(nombre, "").strip()
        return valor or None


def cargar(raiz: Path | None = None) -> Config:
    raiz = raiz or RAIZ
    env_leido = cargar_env(raiz / ".env")
    # Lo que la nube configura sola —la URL del latido y su secreto— vive en
    # `data/`, que no va al repositorio: así el dueño no tiene que copiar un
    # secreto a mano en el `.env`. El `.env` manda si define lo mismo, porque
    # `cargar_env` no pisa lo que ya está en el entorno.
    cargar_env(raiz / "data" / "nube.env")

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
                    ruta=_resolver_ruta_vault(v["nombre"], v["ruta"]),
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
        buzon=_cargar_buzon(raiz),
    )


def _cargar_buzon(raiz: Path) -> Buzon:
    """El buzón de `buzon.yaml`, o uno sin configurar si no hay nada usable.

    Todo lo que puede salir mal acá —el fichero no está, no se puede leer, no es
    un mapa, no trae `ruta` o la trae vacía— vale por «sin configurar». La app
    arranca igual y el botón de la bandeja lo dice; una excepción acá sería un
    dashboard que no abre por un fichero opcional.

    `ruta` se expande como las de los vaults (`${VAR}` y `~`) y, si es relativa,
    cuelga de la raíz del proyecto: `data/buzon` es la carpeta del repo bajada
    dentro del proyecto, no la carpeta desde donde se lanzó el servidor.
    """
    ruta_yaml = raiz / "buzon.yaml"
    if not ruta_yaml.is_file():
        return Buzon()
    try:
        crudo = yaml.safe_load(ruta_yaml.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return Buzon()
    if not isinstance(crudo, dict):
        return Buzon()

    declarada = crudo.get("ruta")
    if not isinstance(declarada, str) or not declarada.strip():
        return Buzon()
    carpeta = Path(_expandir(declarada.strip()))
    if not carpeta.is_absolute():
        carpeta = raiz / carpeta

    comando = crudo.get("traer")
    return Buzon(
        ruta=carpeta,
        traer=comando.strip() if isinstance(comando, str) else "",
    )
