"""Router de proveedores de IA: clasificación declarada y fallo cerrado.

Este módulo decide si un dato puede salir del PC. Eso lo convierte en un
**control de seguridad**, no en una preferencia de configuración (ADR 002).

Reglas que hace cumplir, en este orden:

  1. Una clasificación ausente o desconocida es `private` (ADR 002, regla 1).
  2. `private` sólo va a un procesador local (`local_pc`, `local_laptop`).
     Nunca se degrada: si no hay local disponible, se rechaza (ADR 007 §2).
  3. `internal` sólo va a un procesador con inferencia en la UE
     (`region_procesador: ue`). En la práctica, `mistral` con `endpoint: eu`.
  4. `public` va a cualquier proveedor que lo admita.
  5. Si el proveedor elegido no está configurado, no tiene modelo o le falta la
     clave, se rechaza. No se usa otro proveedor por detrás.
  6. Un payload mixto se bloquea entero, aunque el nivel declarado lo permita.

La clasificación **no se infiere**: se declara en el punto de origen. El router
no adivina, sólo comprueba.

El payload nunca se guarda: `router_tool_call_log` guarda su hash SHA-256 y los
tokens. El nombre lógico de la tabla en los ADR es `tool_call_log`; aquí lleva
el prefijo `router_` porque la convención de módulos (ADR 003, regla 3) exige
que ninguna pieza escriba en tablas sin prefijo propio.

Sin dependencias externas: `urllib` de la biblioteca estándar, igual que el
módulo de clima. El transporte se inyecta, así que los tests nunca tocan la red.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import sqlite3
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Protocol

from core.module import CLASIFICACIONES

if TYPE_CHECKING:  # pragma: no cover
    from core.config import Config

# --- Constantes --------------------------------------------------------------

# El orden importa: menor índice = más restrictivo.
ORDEN: dict[str, int] = {nivel: i for i, nivel in enumerate(CLASIFICACIONES)}
CLASIFICACION_POR_DEFECTO = "private"

# Procesadores que cuentan como «dispositivos del usuario» (ADR 007 §2).
PROCESADORES_LOCALES = ("local_pc", "local_laptop")

# Un modelo de razonamiento con menos presupuesto devuelve `content` vacío sin
# error (M1c §4.1). Es un fallo silencioso, así que se convierte en excepción.
MAX_TOKENS_POR_DEFECTO = 2500
MIN_TOKENS_LOCAL = 2500

TIMEOUT_SALUD_POR_DEFECTO = 500  # ms (ADR 007 §3)

MODOS_ESCALADO = ("solo_pregunta", "fragmentos_marcados", "payload_completo")

# Base de la API compatible con OpenAI, sin `/chat/completions`.
BASES_API: dict[str, str] = {
    "mistral": "https://api.mistral.ai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "sambanova": "https://api.sambanova.ai/v1",
}

# `endpoint: local` en providers.yaml significa «esta máquina».
BASE_LOCAL_POR_DEFECTO = "http://127.0.0.1:8080"

TABLAS = [
    """
    CREATE TABLE IF NOT EXISTS router_tool_call_log (
        id                    INTEGER PRIMARY KEY AUTOINCREMENT,
        proveedor             TEXT NOT NULL,
        modelo                TEXT NOT NULL,
        clasificacion         TEXT NOT NULL,
        clasificacion_anulada TEXT,
        modo_escalado         TEXT,
        hash_payload          TEXT NOT NULL,
        prompt_tokens         INTEGER NOT NULL DEFAULT 0,
        completion_tokens     INTEGER NOT NULL DEFAULT 0,
        coste                 REAL NOT NULL DEFAULT 0,
        resultado             TEXT NOT NULL,
        creado_en             TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS router_log_creado
        ON router_tool_call_log (creado_en);
    CREATE INDEX IF NOT EXISTS router_log_proveedor_creado
        ON router_tool_call_log (proveedor, creado_en);
    """
]


class PresupuestoSalidaInsuficiente(ValueError):
    """Un proveedor local con `max_tokens` corto devolvería `content` vacío.

    No se devuelve una respuesta vacía: se falla fuerte, porque el fallo
    silencioso de M1c §4.1 es indistinguible de un modelo que no supo responder.
    """

    def __init__(self, proveedor: str, max_tokens: int) -> None:
        super().__init__(
            f"'{proveedor}' es local y max_tokens={max_tokens} es menor que "
            f"{MIN_TOKENS_LOCAL}: el modelo de razonamiento devolvería content "
            f"vacío sin ningún error (M1c §4.1)."
        )
        self.proveedor = proveedor
        self.max_tokens = max_tokens


# --- Clasificación y hash ----------------------------------------------------


def normalizar_clasificacion(valor: object) -> str:
    """Devuelve un nivel válido. Lo ausente o desconocido es `private`.

    La clasificación no se infiere nunca: aquí sólo se normaliza lo que el
    punto de origen declaró (ADR 002, regla 1).
    """
    if isinstance(valor, str):
        limpio = valor.strip().lower()
        if limpio in ORDEN:
            return limpio
    return CLASIFICACION_POR_DEFECTO


def hash_payload(texto: str) -> str:
    """SHA-256 del texto exacto que se envía. Es lo único que se registra."""
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


# --- Configuración -----------------------------------------------------------


@dataclass(frozen=True)
class Proveedor:
    nombre: str
    tipo: str
    procesador: str
    region_procesador: str
    endpoint: str
    clave_env: str
    admite: tuple[str, ...]
    modelos: tuple[str, ...] = ()
    modelos_por_clave: Mapping[str, str] = field(default_factory=dict)
    coste: float = 0.0
    timeout_salud_ms: int = TIMEOUT_SALUD_POR_DEFECTO
    redes_de_confianza: tuple[str, ...] = ()
    tier: str = ""

    @property
    def admite_internal(self) -> bool:
        """Acepta `internal` si procesa en la UE o tiene tier de pago autorizado."""
        return "internal" in self.admite and (
            self.region_procesador == "ue" or self.tier == "pago"
        )

    @property
    def local(self) -> bool:
        """Sólo un procesador local puede recibir `private` (ADR 007 §2)."""
        return self.procesador in PROCESADORES_LOCALES

    def resolver_modelo(self, clave: str) -> str | None:
        """`clave` es la clave lógica (`grande` | `chico`), no un nombre de API.

        Los locales declaran un mapa `grande`/`chico` (ADR 006 §5). Los externos
        declaran una lista de modelos; ahí la clave lógica se resuelve al primero.
        """
        if self.modelos_por_clave:
            return self.modelos_por_clave.get(clave) or None
        if not self.modelos:
            return None
        if clave in self.modelos:
            return clave
        return self.modelos[0]


@dataclass(frozen=True)
class ConfiguracionRouter:
    proveedores: tuple[Proveedor, ...] = ()
    preferencia_local: tuple[str, ...] = ()
    escalado_habilitado: bool = False
    escalado_modo_por_defecto: str = "solo_pregunta"

    def por_nombre(self, nombre: str) -> Proveedor | None:
        for proveedor in self.proveedores:
            if proveedor.nombre == nombre:
                return proveedor
        return None

    def cadena_local(self) -> tuple[Proveedor, ...]:
        """Locales en el orden de `preferencia_local`, luego el resto del archivo.

        Un local que no figure en la preferencia no se pierde: se prueba al
        final. Perderlo sería una degradación silenciosa de capacidad.
        """
        orden: list[Proveedor] = []
        vistos: set[str] = set()
        for nombre in self.preferencia_local:
            proveedor = self.por_nombre(nombre)
            if proveedor is not None and proveedor.nombre not in vistos:
                orden.append(proveedor)
                vistos.add(proveedor.nombre)
        for proveedor in self.proveedores:
            if proveedor.local and proveedor.nombre not in vistos:
                orden.append(proveedor)
                vistos.add(proveedor.nombre)
        return tuple(orden)


def _entero(valor: object, defecto: int) -> int:
    try:
        numero = int(valor)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return defecto
    return numero if numero > 0 else defecto


def _numero(valor: object, defecto: float) -> float:
    try:
        return float(valor)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return defecto


def cargar_configuracion(crudo: Mapping[str, Any] | None) -> ConfiguracionRouter:
    """Lee el bloque de `providers.yaml`. Falla cerrado ante basura.

    Un proveedor sin `admite` válido no admite nada. Un `modo_por_defecto`
    desconocido cae en `solo_pregunta`, que es el modo de menor exposición.
    """
    crudo = crudo if isinstance(crudo, Mapping) else {}

    proveedores: list[Proveedor] = []
    for entrada in crudo.get("proveedores") or ():
        if not isinstance(entrada, Mapping):
            continue
        nombre = str(entrada.get("nombre") or "").strip()
        if not nombre:
            continue

        admite = tuple(
            nivel
            for nivel in (entrada.get("admite") or ())
            if isinstance(nivel, str) and nivel in ORDEN
        )

        modelos_crudo = entrada.get("modelos") or {}
        por_clave: dict[str, str] = {}
        lista: list[str] = []
        if isinstance(modelos_crudo, Mapping):
            for clave, valor in modelos_crudo.items():
                if isinstance(valor, str) and valor.strip():
                    por_clave[str(clave)] = valor.strip()
                    lista.append(valor.strip())
        elif isinstance(modelos_crudo, (list, tuple)):
            for valor in modelos_crudo:
                if isinstance(valor, str) and valor.strip():
                    lista.append(valor.strip())

        proveedores.append(
            Proveedor(
                nombre=nombre,
                tipo=str(entrada.get("tipo") or ""),
                procesador=str(entrada.get("procesador") or ""),
                region_procesador=str(entrada.get("region_procesador") or ""),
                endpoint=str(entrada.get("endpoint") or ""),
                clave_env=str(entrada.get("clave_env") or ""),
                admite=admite,
                modelos=tuple(lista),
                modelos_por_clave=dict(por_clave),
                coste=_numero(entrada.get("coste"), 0.0),
                timeout_salud_ms=_entero(
                    entrada.get("timeout_salud_ms"), TIMEOUT_SALUD_POR_DEFECTO
                ),
                redes_de_confianza=tuple(
                    str(red) for red in (entrada.get("redes_de_confianza") or ())
                ),
                tier=str(entrada.get("tier") or "").strip().lower(),
            )
        )

    preferencia = tuple(
        str(nombre).strip()
        for nombre in (crudo.get("preferencia_local") or ())
        if str(nombre).strip()
    )

    escalado = crudo.get("escalado") or {}
    if not isinstance(escalado, Mapping):
        escalado = {}
    modo = str(escalado.get("modo_por_defecto") or "solo_pregunta").strip()
    if modo not in MODOS_ESCALADO:
        modo = "solo_pregunta"

    return ConfiguracionRouter(
        proveedores=tuple(proveedores),
        preferencia_local=preferencia,
        escalado_habilitado=bool(escalado.get("habilitado")),
        escalado_modo_por_defecto=modo,
    )


# --- URLs --------------------------------------------------------------------


def url_raiz(proveedor: Proveedor) -> str:
    """Origen del proveedor local, para el chequeo de salud.

    Los externos devuelven cadena vacía: no se sondean (sería una llamada de red
    por cada pedido) y su disponibilidad se descubre al enviar.
    """
    if not proveedor.local:
        return ""
    endpoint = (proveedor.endpoint or "").strip().rstrip("/")
    if endpoint.startswith(("http://", "https://")):
        return endpoint
    return BASE_LOCAL_POR_DEFECTO


def url_api(proveedor: Proveedor) -> str:
    """Base de la API compatible con OpenAI, sin `/chat/completions`."""
    if proveedor.local:
        raiz = url_raiz(proveedor)
        return f"{raiz}/v1" if raiz else ""
    endpoint = (proveedor.endpoint or "").strip().rstrip("/")
    if endpoint.startswith(("http://", "https://")):
        return endpoint
    return BASES_API.get(proveedor.nombre, "")


# --- Respuestas --------------------------------------------------------------


@dataclass(frozen=True)
class Uso:
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass(frozen=True)
class Respuesta:
    """Resultado normalizado: lo único que un módulo debería leer."""

    respuesta: str = ""
    razonamiento: str = ""
    uso: Uso = field(default_factory=Uso)


def _texto(valor: object) -> str:
    if valor is None:
        return ""
    if isinstance(valor, str):
        return valor
    return str(valor)


def _unir(primero: str, segundo: str) -> str:
    if primero and segundo:
        return f"{primero}\n{segundo}"
    return primero or segundo


def _dict_inicial(texto: str) -> tuple[Mapping[str, Any], str] | None:
    """Separa un dict literal al principio de la cadena y el resto del texto.

    Es la forma del gateway: `content` llega como el `str()` de un dict de
    bloques, a veces con la respuesta pegada detrás.
    """
    if not texto.startswith("{"):
        return None
    profundidad = 0
    for indice, caracter in enumerate(texto):
        if caracter == "{":
            profundidad += 1
        elif caracter == "}":
            profundidad -= 1
            if profundidad == 0:
                try:
                    valor = ast.literal_eval(texto[: indice + 1])
                except (ValueError, SyntaxError):
                    return None
                if isinstance(valor, Mapping):
                    return valor, texto[indice + 1 :]
                return None
    return None


def _partir_contenido(contenido: object) -> tuple[str, str]:
    """Devuelve `(respuesta, razonamiento)` desde cualquier forma de `content`."""
    if contenido is None:
        return "", ""

    if isinstance(contenido, str):
        texto = contenido.strip()
        if not texto:
            return "", ""
        if texto.startswith("{"):
            inicial = _dict_inicial(texto)
            if inicial is not None:
                bloque, resto = inicial
                respuesta_bloque, razonamiento_bloque = _partir_contenido(bloque)
                respuesta_resto, razonamiento_resto = _partir_contenido(resto)
                return (
                    _unir(respuesta_bloque, respuesta_resto).strip(),
                    _unir(razonamiento_bloque, razonamiento_resto).strip(),
                )
        if texto.startswith("["):
            try:
                valor = ast.literal_eval(texto)
            except (ValueError, SyntaxError):
                return contenido, ""
            if isinstance(valor, (list, tuple)):
                return _partir_contenido(valor)
        return contenido, ""

    if isinstance(contenido, Mapping):
        tipo = str(contenido.get("type") or contenido.get("tipo") or "").strip().lower()
        if tipo in ("thinking", "razonamiento", "reasoning"):
            return "", _texto(
                contenido.get("thinking")
                or contenido.get("razonamiento")
                or contenido.get("reasoning")
                or contenido.get("text")
                or contenido.get("content")
            )
        return _texto(
            contenido.get("text")
            or contenido.get("content")
            or contenido.get("respuesta")
        ), ""

    if isinstance(contenido, (list, tuple)):
        respuestas: list[str] = []
        razonamientos: list[str] = []
        for bloque in contenido:
            respuesta, razonamiento = _partir_contenido(bloque)
            if respuesta:
                respuestas.append(respuesta)
            if razonamiento:
                razonamientos.append(razonamiento)
        return "\n".join(respuestas), "\n".join(razonamientos)

    return _texto(contenido), ""


def _primer_mensaje(crudo: Mapping[str, Any]) -> Mapping[str, Any]:
    opciones = crudo.get("choices") or ()
    if isinstance(opciones, (list, tuple)) and opciones:
        primera = opciones[0]
        if isinstance(primera, Mapping):
            mensaje = primera.get("message") or primera.get("delta") or {}
            if isinstance(mensaje, Mapping):
                return mensaje
    return {}


def _uso(crudo: object) -> Uso:
    if not isinstance(crudo, Mapping):
        return Uso()
    return Uso(
        prompt_tokens=_entero(crudo.get("prompt_tokens"), 0),
        completion_tokens=_entero(crudo.get("completion_tokens"), 0),
    )


def normalizar_respuesta(crudo: Mapping[str, Any] | None) -> Respuesta:
    """Normaliza las tres formas de respuesta medidas en M1c §4.2.

    1. Local (llama-server): `reasoning_content` aparte y `content` con la respuesta.
    2. GLM vía Mistral: `content` es una lista de bloques, uno `type: thinking`.
    3. Gateway: `content` es el `str()` de un dict con `{'type': 'thinking', ...}`.

    Sin esta normalización, un módulo que lea `content` recibe razonamiento en
    vez de respuesta.
    """
    crudo = crudo if isinstance(crudo, Mapping) else {}
    mensaje = _primer_mensaje(crudo)

    razonamiento = _texto(
        mensaje.get("reasoning_content") or mensaje.get("reasoning") or ""
    )
    respuesta, razonamiento_contenido = _partir_contenido(mensaje.get("content"))
    if not razonamiento:
        razonamiento = razonamiento_contenido

    return Respuesta(
        respuesta=respuesta.strip(),
        razonamiento=razonamiento.strip(),
        uso=_uso(crudo.get("usage")),
    )


# --- Transporte --------------------------------------------------------------


@dataclass(frozen=True)
class Solicitud:
    """Lo que viaja por el cable. No contiene clasificación: ya se decidió."""

    url: str
    modelo: str
    mensajes: tuple[Mapping[str, str], ...]
    max_tokens: int
    timeout: float
    clave: str | None
    proveedor: str


class Transporte(Protocol):
    """Contrato mínimo para poder inyectar un doble en los tests."""

    def salud(self, url: str, timeout: float, clave: str | None) -> bool:
        ...

    def completar(self, solicitud: Solicitud) -> Mapping[str, Any]:
        ...


class TransporteHTTP:
    """Implementación real con `urllib`. Ningún test la usa."""

    def salud(self, url: str, timeout: float, clave: str | None) -> bool:
        peticion = urllib.request.Request(url, headers=self._cabeceras(clave))
        try:
            with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
                return 200 <= int(respuesta.status) < 300
        except Exception:
            # Un chequeo de salud que falla es información, no un error.
            return False

    def completar(self, solicitud: Solicitud) -> Mapping[str, Any]:
        cuerpo = json.dumps(
            {
                "model": solicitud.modelo,
                "messages": list(solicitud.mensajes),
                "max_tokens": solicitud.max_tokens,
                "temperature": 0.2,
            }
        ).encode("utf-8")
        peticion = urllib.request.Request(
            solicitud.url,
            data=cuerpo,
            headers={**self._cabeceras(solicitud.clave), "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(peticion, timeout=solicitud.timeout) as respuesta:
            return json.loads(respuesta.read().decode("utf-8"))

    @staticmethod
    def _cabeceras(clave: str | None) -> dict[str, str]:
        cabeceras = {"User-Agent": "VictorIA/0.1"}
        if clave:
            cabeceras["Authorization"] = f"Bearer {clave}"
        return cabeceras


# --- Petición y resultado ----------------------------------------------------


@dataclass(frozen=True)
class Peticion:
    """Un pedido con su clasificación declarada en el punto de origen.

    `clasificacion` es obligatoria en la práctica: si falta, se trata como
    `private` (ADR 002, regla 1).
    """

    pregunta: str
    clasificacion: str | None = None
    contexto: str = ""
    fragmentos: tuple[str, ...] = ()
    campos_clasificados: Mapping[str, str] = field(default_factory=dict)
    modelo: str = "grande"
    max_tokens: int = MAX_TOKENS_POR_DEFECTO
    timeout: float = 120.0
    proveedor: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.max_tokens, int) or self.max_tokens <= 0:
            object.__setattr__(self, "max_tokens", MAX_TOKENS_POR_DEFECTO)
        if not isinstance(self.timeout, (int, float)) or self.timeout <= 0:
            object.__setattr__(self, "timeout", 120.0)


@dataclass(frozen=True)
class Escalado:
    """Anulación de clasificación para **un solo pedido** (ADR 006 §1).

    No es persistente por diseño: no existe ningún estado que la recuerde.
    """

    modo: str = "solo_pregunta"
    confirmar: bool = False


@dataclass(frozen=True)
class Intento:
    """Qué se probó y por qué no sirvió. Hace visible la cadena de fallback."""

    proveedor: str
    motivo: str


@dataclass(frozen=True)
class VistaPrevia:
    """El texto exacto que saldría, antes de que salga (ADR 002, regla 4)."""

    texto: str = ""
    modo: str = ""
    clasificacion: str = ""
    clasificacion_anulada: str | None = None
    proveedor: str = ""
    modelo: str = ""
    error: str = ""


@dataclass(frozen=True)
class Resultado:
    ok: bool = False
    respuesta: str = ""
    razonamiento: str = ""
    uso: Uso = field(default_factory=Uso)
    proveedor: str = ""
    modelo: str = ""
    clasificacion: str = ""
    clasificacion_anulada: str | None = None
    modo_escalado: str | None = None
    texto_enviado: str = ""
    hash_payload: str = ""
    intentos: tuple[Intento, ...] = ()
    error: str = ""

    def __bool__(self) -> bool:
        return self.ok


@dataclass(frozen=True)
class Disponibilidad:
    """Si un pedido podría enviarse ahora mismo, sin enviarlo.

    Es la respuesta que una pantalla necesita para decir «el modelo no está
    levantado» antes de que el usuario pida nada (S6 de `tutor-lector.md`), y
    lleva el motivo del router tal cual: quien la pinta no lo reinterpreta.
    """

    ok: bool = False
    proveedor: str = ""
    modelo: str = ""
    url: str = ""
    clasificacion: str = ""
    motivo: str = ""
    intentos: tuple[Intento, ...] = ()


@dataclass(frozen=True)
class _Eleccion:
    proveedor: Proveedor | None = None
    modelo: str = ""
    intentos: tuple[Intento, ...] = ()
    error: str = ""


# --- Router ------------------------------------------------------------------


class Router:
    """Decide si un pedido puede salir y, si puede, lo envía.

    Se construye con la configuración ya cargada, una conexión opcional para el
    registro y un transporte inyectable. Sin `conn`, no se registra nada: útil
    para un chequeo de salud o para un módulo que funciona sin LLM.
    """

    def __init__(
        self,
        configuracion: ConfiguracionRouter,
        *,
        conn: sqlite3.Connection | None = None,
        transporte: Transporte | None = None,
        entorno: Mapping[str, str] | None = None,
    ) -> None:
        self._conf = configuracion
        self._conn = conn
        self._transporte = transporte or TransporteHTTP()
        # Nunca se lee `.env` aquí: `core.config` ya lo cargó, o el test inyecta
        # un mapping vacío para que ningún secreto real participe.
        self._entorno: Mapping[str, str] = entorno if entorno is not None else os.environ

    @classmethod
    def desde_config(cls, config: "Config", **kwargs: Any) -> "Router":
        """Atajo desde `core.config.Config`, que ya trae `providers.yaml`."""
        return cls(cargar_configuracion(getattr(config, "proveedores", None)), **kwargs)

    # --- API pública ---------------------------------------------------------

    def enviar(self, peticion: Peticion, *, escalado: Escalado | None = None) -> Resultado:
        """Envía el pedido o lo rechaza con un motivo explícito.

        Nunca lanza por un rechazo: un rechazo es un `Resultado` con `ok=False`.
        Sí lanza `PresupuestoSalidaInsuficiente` cuando un proveedor local tiene
        `max_tokens` por debajo del mínimo medido.
        """
        clasificacion = normalizar_clasificacion(peticion.clasificacion)

        # 1. Payload mixto: se bloquea entero, antes de cualquier otra cosa.
        motivo_mixto = self._revisar_campos(peticion, clasificacion)
        if motivo_mixto:
            return self._rechazar(clasificacion=clasificacion, motivo=motivo_mixto)

        # 2. Escalado explícito: una ruta distinta, con su propio registro.
        if escalado is not None:
            return self._enviar_escalado(peticion, escalado, clasificacion)

        # 3. Selección de proveedor, sin degradar nunca el nivel.
        eleccion = self._elegir(clasificacion, peticion.modelo, peticion.proveedor)
        if eleccion.proveedor is None:
            return self._rechazar(
                clasificacion=clasificacion,
                motivo=eleccion.error,
                intentos=eleccion.intentos,
            )

        return self._enviar(
            peticion,
            eleccion=eleccion,
            clasificacion=clasificacion,
            anulada=None,
            modo=None,
            texto=_texto_pedido(peticion),
        )

    def previsualizar(self, peticion: Peticion, escalado: Escalado) -> VistaPrevia:
        """Devuelve el texto exacto que se enviaría con este escalado.

        Es la misma función que arma el envío real, así que la vista previa y lo
        que viaja no pueden divergir. No envía nada ni hace chequeos de salud.
        """
        clasificacion = normalizar_clasificacion(peticion.clasificacion)
        motivo_mixto = self._revisar_campos(peticion, clasificacion)
        if motivo_mixto:
            return VistaPrevia(clasificacion=clasificacion, error=motivo_mixto)

        modo, texto, anulada, error = self._preparar_escalado(peticion, escalado, clasificacion)
        if error:
            return VistaPrevia(
                modo=modo,
                clasificacion=clasificacion,
                clasificacion_anulada=anulada,
                error=error,
            )

        eleccion = self._elegir("public", peticion.modelo, peticion.proveedor, solo_externos=True)
        return VistaPrevia(
            texto=texto,
            modo=modo,
            clasificacion=clasificacion,
            clasificacion_anulada=anulada,
            proveedor=eleccion.proveedor.nombre if eleccion.proveedor else "",
            modelo=eleccion.modelo,
            error=eleccion.error,
        )

    def disponible(self, peticion: Peticion) -> Disponibilidad:
        """Responde si `peticion` podría enviarse ahora, **sin enviarla**.

        Hace la misma selección que `enviar` —payload mixto, proveedor explícito
        o cadena de preferencia, y el chequeo de salud de los locales (ADR 007
        §3)— y no escribe nada en el registro: no hay llamada que auditar. Un
        chequeo de salud que falla o un transporte que revienta son «no está
        disponible», no una excepción, igual que en `_elegir`.

        No considera el escalado: el escalado es una decisión por pedido y con
        aprobación explícita (ADR 006 §1), no un estado del que informar.
        """
        clasificacion = normalizar_clasificacion(peticion.clasificacion)

        motivo_mixto = self._revisar_campos(peticion, clasificacion)
        if motivo_mixto:
            return Disponibilidad(clasificacion=clasificacion, motivo=motivo_mixto)

        eleccion = self._elegir(clasificacion, peticion.modelo, peticion.proveedor)
        if eleccion.proveedor is None:
            return Disponibilidad(
                clasificacion=clasificacion,
                motivo=eleccion.error,
                intentos=eleccion.intentos,
            )

        return Disponibilidad(
            ok=True,
            proveedor=eleccion.proveedor.nombre,
            modelo=eleccion.modelo,
            url=self._url_api(eleccion.proveedor),
            clasificacion=clasificacion,
            intentos=eleccion.intentos,
        )

    # --- Reglas de clasificación --------------------------------------------

    @staticmethod
    def _revisar_campos(peticion: Peticion, clasificacion: str) -> str:
        """Un campo más restrictivo que el pedido bloquea el envío completo.

        El caso que esto atrapa es el error propio: un prompt `public` que
        arrastra una nota `private` como contexto (ADR 002, regla 2).
        """
        culpables: list[tuple[str, str]] = []
        for campo, valor in (peticion.campos_clasificados or {}).items():
            nivel = normalizar_clasificacion(valor)
            if ORDEN[nivel] < ORDEN[clasificacion]:
                culpables.append((str(campo), nivel))
        if not culpables:
            return ""
        detalle = ", ".join(f"'{campo}' ({nivel})" for campo, nivel in sorted(culpables))
        return (
            f"payload mixto: los campos {detalle} son más restrictivos que el "
            f"pedido '{clasificacion}'. Se bloquea el envío completo."
        )

    def _candidatos(self, clasificacion: str, intentos: list[Intento]) -> tuple[Proveedor, ...]:
        """Proveedores que la clasificación permite, en orden de preferencia."""
        conf = self._conf

        if clasificacion == "private":
            for nombre in conf.preferencia_local:
                if conf.por_nombre(nombre) is None:
                    intentos.append(
                        Intento(nombre, "declarado en preferencia_local pero no configurado")
                    )
            for proveedor in conf.proveedores:
                if not proveedor.local:
                    intentos.append(
                        Intento(
                            proveedor.nombre,
                            f"externo (procesador '{proveedor.procesador}'): "
                            f"no puede recibir 'private'",
                        )
                    )
            return tuple(p for p in conf.cadena_local() if "private" in p.admite)

        if clasificacion == "internal":
            for proveedor in conf.proveedores:
                if proveedor.region_procesador != "ue" and proveedor.tier != "pago":
                    intentos.append(
                        Intento(
                            proveedor.nombre,
                            f"procesador fuera de la UE (region "
                            f"'{proveedor.region_procesador or 'sin declarar'}')",
                        )
                    )
                elif "internal" not in proveedor.admite:
                    intentos.append(Intento(proveedor.nombre, "no admite 'internal'"))
            return tuple(p for p in conf.proveedores if p.admite_internal)

        for proveedor in conf.proveedores:
            if "public" not in proveedor.admite:
                intentos.append(
                    Intento(
                        proveedor.nombre,
                        f"no admite 'public' (admite: {', '.join(proveedor.admite) or 'nada'})",
                    )
                )
        return tuple(p for p in conf.proveedores if "public" in p.admite)

    def _elegir(
        self,
        clasificacion: str,
        modelo_clave: str,
        proveedor_explicito: str | None = None,
        *,
        solo_externos: bool = False,
    ) -> _Eleccion:
        """Elige un proveedor. Falla cerrado: nunca cambia de nivel por su cuenta."""
        conf = self._conf
        if not conf.proveedores:
            return _Eleccion(error="no hay proveedores configurados en providers.yaml.")

        if proveedor_explicito:
            proveedor = conf.por_nombre(proveedor_explicito)
            if proveedor is None:
                return _Eleccion(
                    error=(
                        f"el proveedor '{proveedor_explicito}' no está configurado. "
                        f"No se usa otro proveedor."
                    )
                )
            if solo_externos and proveedor.local:
                return _Eleccion(
                    error=(
                        f"'{proveedor.nombre}' es local: no sirve para escalar a un "
                        f"proveedor externo."
                    )
                )
            modelo, motivo = self._validar(proveedor, clasificacion, modelo_clave)
            if motivo:
                return _Eleccion(
                    error=(
                        f"el proveedor '{proveedor.nombre}' no puede recibir "
                        f"'{clasificacion}': {motivo}. No se degrada el nivel."
                    ),
                    intentos=(Intento(proveedor.nombre, motivo),),
                )
            if proveedor.local and not self._saludable(proveedor):
                motivo_salud = (
                    f"sin respuesta al chequeo de salud "
                    f"({proveedor.timeout_salud_ms} ms)"
                )
                return _Eleccion(
                    error=(
                        f"el proveedor '{proveedor.nombre}' no respondió al chequeo "
                        f"de salud ({proveedor.timeout_salud_ms} ms)."
                    ),
                    intentos=(Intento(proveedor.nombre, motivo_salud),),
                )
            return _Eleccion(proveedor=proveedor, modelo=modelo)

        intentos: list[Intento] = []
        candidatos = self._candidatos(clasificacion, intentos)

        if solo_externos:
            # Escalar significa salir del PC: un local sano no es un destino.
            for proveedor in candidatos:
                if proveedor.local:
                    intentos.append(
                        Intento(proveedor.nombre, "local: no sirve para escalar")
                    )
            candidatos = tuple(p for p in candidatos if not p.local)

        for proveedor in candidatos:
            if proveedor.local and not self._saludable(proveedor):
                intentos.append(
                    Intento(
                        proveedor.nombre,
                        f"sin respuesta al chequeo de salud "
                        f"({proveedor.timeout_salud_ms} ms)",
                    )
                )
                continue
            modelo, motivo = self._validar(proveedor, clasificacion, modelo_clave)
            if motivo:
                # Ya está elegido: se rechaza en vez de usar otro por detrás
                # (ADR 002, regla 5).
                intentos.append(Intento(proveedor.nombre, motivo))
                return _Eleccion(
                    error=(
                        f"el proveedor elegido '{proveedor.nombre}' no está "
                        f"utilizable: {motivo}. No se usa otro proveedor."
                    ),
                    intentos=tuple(intentos),
                )
            return _Eleccion(proveedor=proveedor, modelo=modelo, intentos=tuple(intentos))

        return _Eleccion(
            error=self._motivo_agotado(clasificacion, intentos),
            intentos=tuple(intentos),
        )

    @staticmethod
    def _motivo_agotado(clasificacion: str, intentos: list[Intento]) -> str:
        probados = "; ".join(f"{i.proveedor}: {i.motivo}" for i in intentos)
        probados = probados or "ninguno"
        if clasificacion == "private":
            return (
                f"no hay ningún proveedor local disponible para 'private'. "
                f"Probados: {probados}. No se degrada a un proveedor externo."
            )
        if clasificacion == "internal":
            return (
                f"ningún proveedor con procesador en la UE admite 'internal'. "
                f"Probados: {probados}. No se degrada el nivel."
            )
        return f"ningún proveedor admite 'public'. Probados: {probados}."

    def _validar(
        self, proveedor: Proveedor, clasificacion: str, modelo_clave: str
    ) -> tuple[str, str]:
        """Devuelve `(modelo, motivo_de_rechazo)`. El motivo vacío es «sirve»."""
        if clasificacion == "private" and not proveedor.local:
            return "", f"procesador '{proveedor.procesador}' no es local"
        if (
            clasificacion == "internal"
            and proveedor.region_procesador != "ue"
            and proveedor.tier != "pago"
        ):
            return (
                "",
                f"procesador fuera de la UE "
                f"('{proveedor.region_procesador or 'sin declarar'}')",
            )
        if clasificacion not in proveedor.admite:
            return (
                "",
                f"no admite '{clasificacion}' "
                f"(admite: {', '.join(proveedor.admite) or 'nada'})",
            )
        modelo = self._modelo(proveedor, modelo_clave)
        if modelo is None:
            return "", f"modelo '{modelo_clave}' no configurado"
        if not self._url_api(proveedor):
            return "", "sin URL de API conocida para este proveedor"
        if proveedor.clave_env and self._clave(proveedor) is None:
            return "", f"falta la clave '{proveedor.clave_env}'"
        return modelo, ""

    def _url_api(self, proveedor: Proveedor) -> str:
        """Resuelve la URL base del proveedor expandiendo `${VAR}` si hace falta."""
        cruda = url_api(proveedor)
        if not cruda or "${" not in cruda:
            return cruda
        return self._expandir_modelo(cruda) or ""

    def _modelo(self, proveedor: Proveedor, clave: str) -> str | None:
        valor = proveedor.resolver_modelo(clave)
        if not valor:
            return None
        return self._expandir_modelo(valor)

    def _expandir_modelo(self, valor: str) -> str | None:
        """Expande `${VAR}` y descarta marcadores pendientes (`<pendiente-L1>`).

        Un modelo sin ruta resoluble no está configurado. Tratarlo como
        configurado mandaría la petición con un nombre inventado.
        """
        faltan = False

        def reemplazo(coincidencia: re.Match[str]) -> str:
            nonlocal faltan
            encontrado = str(self._entorno.get(coincidencia.group(1), "") or "").strip()
            if not encontrado:
                faltan = True
            return encontrado

        expandido = re.sub(r"\$\{(\w+)\}", reemplazo, valor).strip()
        if faltan or not expandido or "<" in expandido:
            return None
        return expandido

    def _clave(self, proveedor: Proveedor) -> str | None:
        if not proveedor.clave_env:
            return None
        valor = str(self._entorno.get(proveedor.clave_env, "") or "").strip()
        return valor or None

    def _saludable(self, proveedor: Proveedor) -> bool:
        raiz = url_raiz(proveedor)
        if not raiz:
            return False
        try:
            return bool(
                self._transporte.salud(
                    f"{raiz}/health",
                    proveedor.timeout_salud_ms / 1000.0,
                    self._clave(proveedor),
                )
            )
        except Exception:
            # Un transporte que revienta es un proveedor no disponible.
            return False

    # --- Escalado ------------------------------------------------------------

    def _preparar_escalado(
        self, peticion: Peticion, escalado: Escalado, clasificacion: str
    ) -> tuple[str, str, str | None, str]:
        """Devuelve `(modo, texto, clasificacion_anulada, error)`."""
        conf = self._conf
        if not conf.escalado_habilitado:
            return "", "", None, "el escalado está deshabilitado en providers.yaml."

        modo = (escalado.modo or conf.escalado_modo_por_defecto or "").strip()
        if modo not in MODOS_ESCALADO:
            return "", "", None, f"modo de escalado desconocido: '{modo}'."

        anulada = "public" if ORDEN[clasificacion] < ORDEN["public"] else None

        if modo == "payload_completo" and not escalado.confirmar:
            return (
                modo,
                "",
                anulada,
                "'payload_completo' exige una segunda confirmación explícita "
                "(Escalado(confirmar=True)).",
            )
        if modo == "fragmentos_marcados" and not peticion.fragmentos:
            return (
                modo,
                "",
                anulada,
                "'fragmentos_marcados' exige al menos un fragmento marcado.",
            )

        texto = _texto_escalado(peticion, modo)
        if not texto.strip():
            return modo, "", anulada, "el payload del escalado está vacío."
        return modo, texto, anulada, ""

    def _enviar_escalado(
        self, peticion: Peticion, escalado: Escalado, clasificacion: str
    ) -> Resultado:
        modo, texto, anulada, error = self._preparar_escalado(
            peticion, escalado, clasificacion
        )
        if error:
            return self._rechazar(
                clasificacion=clasificacion,
                motivo=error,
                anulada=anulada,
                modo=modo or None,
            )

        eleccion = self._elegir(
            "public", peticion.modelo, peticion.proveedor, solo_externos=True
        )
        if eleccion.proveedor is None:
            return self._rechazar(
                clasificacion=clasificacion,
                motivo=f"escalado imposible: {eleccion.error}",
                intentos=eleccion.intentos,
                anulada=anulada,
                modo=modo,
            )

        return self._enviar(
            peticion,
            eleccion=eleccion,
            clasificacion=clasificacion,
            anulada=anulada,
            modo=modo,
            texto=texto,
        )

    # --- Envío y registro ----------------------------------------------------

    def _enviar(
        self,
        peticion: Peticion,
        *,
        eleccion: _Eleccion,
        clasificacion: str,
        anulada: str | None,
        modo: str | None,
        texto: str,
    ) -> Resultado:
        proveedor = eleccion.proveedor
        if proveedor is None:  # defensa: el llamador ya comprobó que existe
            return self._rechazar(
                clasificacion=clasificacion,
                motivo=eleccion.error or "no hay proveedor elegido.",
                intentos=eleccion.intentos,
                anulada=anulada,
                modo=modo,
            )

        if proveedor.local and peticion.max_tokens < MIN_TOKENS_LOCAL:
            raise PresupuestoSalidaInsuficiente(proveedor.nombre, peticion.max_tokens)

        solicitud = Solicitud(
            url=f"{self._url_api(proveedor)}/chat/completions",
            modelo=eleccion.modelo,
            mensajes=({"role": "user", "content": texto},),
            max_tokens=peticion.max_tokens,
            timeout=peticion.timeout,
            clave=self._clave(proveedor),
            proveedor=proveedor.nombre,
        )

        try:
            crudo = self._transporte.completar(solicitud)
        except Exception as exc:  # fail closed: un fallo de red no es una respuesta
            self._registrar(
                proveedor=proveedor.nombre,
                modelo=eleccion.modelo,
                clasificacion=clasificacion,
                anulada=anulada,
                modo=modo,
                hash_payload=hash_payload(texto),
                uso=Uso(),
                coste=proveedor.coste,
                resultado=f"error: {type(exc).__name__}",
            )
            return Resultado(
                ok=False,
                proveedor=proveedor.nombre,
                modelo=eleccion.modelo,
                clasificacion=clasificacion,
                clasificacion_anulada=anulada,
                modo_escalado=modo,
                texto_enviado=texto,
                hash_payload=hash_payload(texto),
                intentos=eleccion.intentos,
                error=(
                    f"el proveedor '{proveedor.nombre}' falló: "
                    f"{type(exc).__name__}: {exc}"
                ),
            )

        normalizada = normalizar_respuesta(crudo)
        self._registrar(
            proveedor=proveedor.nombre,
            modelo=eleccion.modelo,
            clasificacion=clasificacion,
            anulada=anulada,
            modo=modo,
            hash_payload=hash_payload(texto),
            uso=normalizada.uso,
            coste=proveedor.coste,
            resultado="ok",
        )
        return Resultado(
            ok=True,
            respuesta=normalizada.respuesta,
            razonamiento=normalizada.razonamiento,
            uso=normalizada.uso,
            proveedor=proveedor.nombre,
            modelo=eleccion.modelo,
            clasificacion=clasificacion,
            clasificacion_anulada=anulada,
            modo_escalado=modo,
            texto_enviado=texto,
            hash_payload=hash_payload(texto),
            intentos=eleccion.intentos,
        )

    def _rechazar(
        self,
        *,
        clasificacion: str,
        motivo: str,
        intentos: tuple[Intento, ...] = (),
        anulada: str | None = None,
        modo: str | None = None,
    ) -> Resultado:
        """Un rechazo es un resultado, no una excepción: el módulo sigue vivo.

        Se registra con hash vacío: si nada salió, no hay payload que hashear.
        """
        self._registrar(
            proveedor="",
            modelo="",
            clasificacion=clasificacion,
            anulada=anulada,
            modo=modo,
            hash_payload="",
            uso=Uso(),
            coste=0.0,
            resultado=f"rechazado: {motivo}",
        )
        return Resultado(
            ok=False,
            clasificacion=clasificacion,
            clasificacion_anulada=anulada,
            modo_escalado=modo,
            intentos=intentos,
            error=f"RECHAZADO: {motivo}",
        )

    def _registrar(
        self,
        *,
        proveedor: str,
        modelo: str,
        clasificacion: str,
        anulada: str | None,
        modo: str | None,
        hash_payload: str,
        uso: Uso,
        coste: float,
        resultado: str,
    ) -> None:
        """Escribe en `router_tool_call_log`. Nunca guarda el payload.

        Un fallo del registro no se silencia: si la auditoría no funciona, el
        llamador tiene que enterarse.
        """
        if self._conn is None:
            return
        self._conn.execute(
            """
            INSERT INTO router_tool_call_log (
                proveedor, modelo, clasificacion, clasificacion_anulada,
                modo_escalado, hash_payload, prompt_tokens, completion_tokens,
                coste, resultado, creado_en
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                proveedor,
                modelo,
                clasificacion,
                anulada,
                modo,
                hash_payload,
                uso.prompt_tokens,
                uso.completion_tokens,
                coste,
                resultado,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ),
        )


def _texto_pedido(peticion: Peticion) -> str:
    """El payload de un pedido normal: la pregunta y el contexto ya armado."""
    if not peticion.contexto:
        return peticion.pregunta
    return f"{peticion.pregunta}\n\n{peticion.contexto}"


def _texto_escalado(peticion: Peticion, modo: str) -> str:
    """El payload exacto de cada modo, de menor a mayor exposición (ADR 006 §1).

    `solo_pregunta` no arrastra el contexto: es el modo por defecto porque la
    mayoría de las veces alcanza y no filtra nada.
    """
    if modo == "solo_pregunta":
        return peticion.pregunta
    if modo == "fragmentos_marcados":
        return "\n\n".join((peticion.pregunta, *peticion.fragmentos))
    partes = [peticion.pregunta]
    if peticion.contexto:
        partes.append(peticion.contexto)
    return "\n\n".join(partes)
