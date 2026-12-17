# Router de IA

Implementa el [ADR 002](adr/002-router-de-ia-fallo-cerrado.md), el
[ADR 006 §1 y §3](adr/006-contexto-por-tarea-y-escalado.md) y el
[ADR 007](adr/007-inferencia-remota-lan.md). Código: `core/router.py`.
Suite de fuga: `tests/test_router.py`.

Este módulo decide si un dato puede salir del PC. No es una preferencia de
configuración: es el guard. Por eso **falla cerrado** en todos los caminos y
convierte cada duda en un rechazo explícito, nunca en un envío.

La configuración vive en `providers.yaml` y sólo ahí. El router no la duplica ni
la completa con valores propios: la lee con `cargar_configuracion()`.

---

## 1 · Clasificación

Tres niveles, en orden de restricción: `private` → `internal` → `public`.

**La clasificación se declara, no se infiere.** El router nunca adivina el nivel
de un texto: recibe `Peticion.clasificacion` desde el punto de origen. Si falta,
es `private` (`normalizar_clasificacion`).

| Nivel | Destino permitido |
| --- | --- |
| `private` | Sólo `procesador: local_pc` o `local_laptop` (ADR 007 §2) |
| `internal` | Sólo `region_procesador: ue` — en la práctica `mistral` con `endpoint: eu` |
| `public` | Cualquier proveedor que lo declare en `admite` |

Un proveedor que declare `admite: [private]` con un procesador no local **no**
recibe datos privados: el eje es quién procesa, no lo que el archivo promete.

## 2 · Fallo cerrado

En este orden, y cada paso corta el envío:

1. Clasificación ausente o desconocida → `private`.
2. `private` a un procesador no local → rechazo. Nunca se degrada a `public`.
3. `internal` a un procesador fuera de la UE → rechazo.
4. Nivel no admitido por el proveedor → rechazo, sin bajar el nivel.
5. Proveedor no configurado, modelo no configurado o clave ausente → rechazo.
   **No se usa otro proveedor por detrás.**
6. Payload mixto → se bloquea el envío completo.

El punto 6 es el que atrapa el error propio: un pedido `public` que arrastra una
nota `private` como contexto. Se pasa `campos_clasificados` y el router compara
cada campo con el nivel del pedido:

```python
Peticion(
    pregunta="resume esto",
    clasificacion="public",
    campos_clasificados={"titulo": "public", "nota": "private"},
)
# -> RECHAZADO: payload mixto: los campos 'nota' (private) son más restrictivos
#    que el pedido 'public'. Se bloquea el envío completo.
```

Un campo no declarado cuenta como `private`.

## 3 · Selección de proveedor

`preferencia_local` manda el orden. Un local declarado ahí se prueba primero; un
local que exista en el archivo pero no figure en la lista se prueba al final
(perderlo sería una degradación silenciosa de capacidad).

- **`private`**: cadena local, con chequeo de salud (`GET /health`) y timeout de
  `timeout_salud_ms` (500 ms por defecto). Si ninguno responde, el rechazo
  **nombra a todos los probados**. Nunca se cae a un externo.
- **`internal`**: sólo procesadores `ue`, en el orden del archivo.
- **`public`**: todos los que admiten `public`, en el orden del archivo. Los
  locales se sondean igual, así que un PC sano gana por coste cero.

Los proveedores externos **no se sondean**: sondear una API externa en cada
pedido sería una llamada de red por consulta. Su disponibilidad se descubre al
enviar, y un fallo de transporte devuelve un `Resultado` con `ok=False`.

`Peticion.proveedor` fuerza uno concreto. Se valida igual que cualquier otro: si
no admite el nivel, se rechaza; no se ignora la elección.

## 4 · Escalado explícito

Un pedido `private` puede salir a un proveedor externo **una vez**, con
`Escalado`. No hay estado: la anulación vive en la llamada y desaparece con ella.

| Modo | Qué viaja |
| --- | --- |
| `solo_pregunta` | Sólo la pregunta. Default |
| `fragmentos_marcados` | La pregunta y los `fragmentos` elegidos. Exige al menos uno |
| `payload_completo` | La pregunta y el `contexto` armado. Exige `confirmar=True` |

```python
vista = router.previsualizar(peticion, router.Escalado(modo="solo_pregunta"))
# vista.texto es exactamente lo que saldría. Mostrarlo antes es el punto.
resultado = router.enviar(peticion, escalado=router.Escalado(modo="solo_pregunta"))
assert vista.texto == resultado.texto_enviado
```

`previsualizar()` y `enviar()` arman el texto con la misma función, así que la
vista previa y lo que viaja no pueden divergir. El escalado va siempre a un
proveedor externo: si el local está sano, escalar sigue significando salir.

Guardarraíles que el router hace cumplir:

- `escalado.habilitado: false` en `providers.yaml` → rechazo.
- Modo desconocido → rechazo.
- `payload_completo` sin `confirmar=True` → rechazo.
- El escalado **no** salta la comprobación de payload mixto.

La etiqueta `[FUENTE: ...]` de cada fragmento (ADR 006 §3) es responsabilidad del
armado de contexto, no del router: aquí llegan ya etiquetados.

## 5 · Normalización de respuestas

Los tres proveedores devuelven el razonamiento en sitios distintos (M1c §4.2).
`normalizar_respuesta()` los reduce a `Respuesta(respuesta, razonamiento, uso)`:

| Forma | Dónde viene el razonamiento |
| --- | --- |
| Local (llama-server) | Campo `reasoning_content`, aparte de `content` |
| GLM vía Mistral | Dentro de `content`, como bloque `{"type": "thinking"}` |
| Gateway | `content` es el `str()` de un dict `{'type': 'thinking', ...}` |

Sin esto, un módulo que lea `content` recibe razonamiento en vez de respuesta.
Un módulo **nunca** debería leer el JSON crudo: lee `Resultado.respuesta`.

## 6 · Presupuesto de salida

`max_tokens` por defecto: **2500**. Con 1500 el modelo local devolvió `content`
vacío y ningún error (M1c §4.1). Por eso, si el proveedor elegido es local y
`max_tokens < 2500`, el router **lanza** `PresupuestoSalidaInsuficiente` en vez
de devolver una respuesta vacía. Un externo no tiene ese mínimo.

## 7 · Registro

Tabla `router_tool_call_log`. El nombre lógico en los ADR es `tool_call_log`; aquí
lleva prefijo `router_` porque la convención de módulos (ADR 003, regla 3) prohíbe
escribir en tablas sin prefijo propio. Es la misma tabla, con nombre de dueño.

| Columna | Contenido |
| --- | --- |
| `proveedor`, `modelo` | Destino real |
| `clasificacion` | Nivel declarado en el origen |
| `clasificacion_anulada` | Nivel efectivo si hubo escalado (`public`), si no `NULL` |
| `modo_escalado` | `solo_pregunta` / `fragmentos_marcados` / `payload_completo` |
| `hash_payload` | SHA-256 del texto enviado. **Nunca el texto** |
| `prompt_tokens`, `completion_tokens` | Uso normalizado |
| `coste` | `coste` del proveedor en `providers.yaml` |
| `resultado` | `ok`, `error: <tipo>` o `rechazado: <motivo>` |
| `creado_en` | ISO-8601 UTC |

Se registran también los rechazos, con `hash_payload` vacío: si nada salió, no
hay payload que hashear, y el contador de intentos sigue siendo visible. El
payload completo no se guarda en ningún caso.

`TABLAS` es la lista de DDL que hay que pasar a `db.inicializar()`. Todavía no
está en `modules/registry.py` porque el router no es un módulo del shell:

```python
from core import db, router
db.inicializar(conn, router.TABLAS)
```

Un fallo del registro no se silencia: si la auditoría no funciona, el llamador
tiene que enterarse.

## 8 · API pública

```python
CLASIFICACIONES: tuple[str, ...]            # reexportado de core.module
ORDEN: dict[str, int]                       # private=0, internal=1, public=2
MAX_TOKENS_POR_DEFECTO = 2500
MIN_TOKENS_LOCAL = 2500
TIMEOUT_SALUD_POR_DEFECTO = 500             # ms
MODOS_ESCALADO: tuple[str, ...]
TABLAS: list[str]                           # DDL de router_tool_call_log

normalizar_clasificacion(valor: object) -> str
hash_payload(texto: str) -> str
normalizar_respuesta(crudo: Mapping | None) -> Respuesta
cargar_configuracion(crudo: Mapping | None) -> ConfiguracionRouter
url_raiz(proveedor: Proveedor) -> str       # origen local, para /health
url_api(proveedor: Proveedor) -> str        # base compatible con OpenAI

class PresupuestoSalidaInsuficiente(ValueError)

@dataclass(frozen=True) Peticion
    pregunta: str
    clasificacion: str | None = None
    contexto: str = ""
    fragmentos: tuple[str, ...] = ()
    campos_clasificados: Mapping[str, str] = {}
    modelo: str = "grande"                  # clave lógica: grande | chico
    max_tokens: int = 2500
    timeout: float = 120.0
    proveedor: str | None = None

@dataclass(frozen=True) Escalado(modo: str = "solo_pregunta", confirmar: bool = False)
@dataclass(frozen=True) Uso(prompt_tokens: int = 0, completion_tokens: int = 0)
@dataclass(frozen=True) Respuesta(respuesta: str = "", razonamiento: str = "", uso: Uso)
@dataclass(frozen=True) Intento(proveedor: str, motivo: str)
@dataclass(frozen=True) VistaPrevia(texto, modo, clasificacion, clasificacion_anulada,
                                    proveedor, modelo, error)
@dataclass(frozen=True) Resultado(ok, respuesta, razonamiento, uso, proveedor, modelo,
                                  clasificacion, clasificacion_anulada, modo_escalado,
                                  texto_enviado, hash_payload, intentos, error)

class Router:
    def __init__(configuracion, *, conn=None, transporte=None, entorno=None)
    @classmethod desde_config(config: Config, **kwargs) -> Router
    def enviar(peticion: Peticion, *, escalado: Escalado | None = None) -> Resultado
    def previsualizar(peticion: Peticion, escalado: Escalado) -> VistaPrevia

class Transporte(Protocol)                  # salud() + completar(); inyectable
class TransporteHTTP                       # implementación real con urllib
```

`Resultado` es `falsy` cuando `ok=False`, así que `if resultado:` es seguro.
Un rechazo **no** lanza: es un resultado con `error` explícito, para que el
módulo pueda ofrecer su ruta sin LLM (regla dura 7).

## 9 · Uso desde un módulo

```python
from core import config as cfg, db, router

conf = cfg.cargar()
r = router.Router.desde_config(conf, conn=db.conectar(conf.datos / "victoria.db"))

res = r.enviar(router.Peticion(
    pregunta="Explícame el ciclo de vida del ML",
    clasificacion="private",      # el vault del máster es private (Q3)
    contexto=contexto_armado,     # cada fragmento ya con [FUENTE: ...]
))
if not res:
    return ruta_sin_llm(res.error)
return res.respuesta
```

## 10 · Ambigüedades resueltas al implementar

Los ADR no fijan estos puntos. Se eligió la opción más restrictiva y se anota
aquí para que se pueda revisar sin leer el código.

1. **`public` prefiere lo local.** Ningún ADR ordena los proveedores para
   `public`. Se usa el orden de `providers.yaml`, que pone los locales primero.
   Un PC sano gana por coste cero y por no salir del domicilio.
2. **La clasificación anulada de un escalado es `public`.** El escalado permite
   que un dato `private` llegue a cualquier externo, y `public` es el único nivel
   que todos admiten. Se registra el original en `clasificacion` y el efectivo en
   `clasificacion_anulada`.
3. **El escalado no salta la comprobación de payload mixto.** El ADR 002 dice
   «se bloquea el envío completo» sin excepciones. Un payload mixto se corrige en
   el origen, no se escala.
4. **Un modelo con `<pendiente...>` no está configurado.** Los huecos de
   `providers.yaml` (`<pendiente-M1b>`, `<pendiente-L1>`) no son rutas: pedir
   `modelo="chico"` se rechaza en vez de enviar un nombre inventado.
5. **Se registran los rechazos, sin hash.** El ADR 002 sólo exige registrar las
   llamadas externas. Registrar también los rechazos da el contador de intentos
   que el dashboard necesita, y el hash vacío evita guardar una huella de un
   payload privado que nunca salió.
6. **Un externo no se sondea antes de enviar.** El chequeo de salud del ADR 007
   es para la LAN: aplicarlo a una API externa sería una llamada de red por
   pedido.
7. **`endpoint: local` es `http://127.0.0.1:8080`.** `providers.yaml` usa `local`
   como marcador para el portátil. Se resuelve al puerto por defecto de
   `llama-server`; si cambia, se declara la URL completa en el archivo.
8. **Un proveedor elegido sin clave no cae a otro.** Es la lectura literal de la
   regla 5 del ADR 002. El único fallback automático es el de salud dentro de la
   cadena local, que no cambia de nivel.

## 11 · Qué prueba la suite

`tests/test_router.py` es la suite de fuga del ADR 002. Ningún test toca la red
ni lee `.env`: el transporte se inyecta y las claves son un diccionario literal.

| Grupo | Qué demuestra |
| --- | --- |
| `private` | Se rechaza con externos configurados y no se emite ninguna petición |
| Clasificación | Ausente, desconocida o vacía se trata como `private` |
| Niveles | `internal` sólo a la UE; un nivel no admitido se rechaza, no se degrada |
| Payload mixto | Un campo `private` bloquea el envío entero |
| Router vacío | Rechaza sin romper, y funciona sin conexión de registro |
| Claves | Una clave ausente rechaza y no usa otro proveedor |
| Escalado | Los tres modos, la confirmación extra, y que no persiste |
| Vista previa | El texto previsualizado es el texto enviado |
| Normalización | Las tres formas de respuesta dan el mismo `Respuesta` |
| Presupuesto | Un local con `max_tokens` corto lanza en vez de devolver vacío |
| Cadena local | Prueba `local-pc` y luego `local-laptop`, e informa de los dos |
| Registro | Ambas clasificaciones, el hash, y que el payload no aparece |
| Configuración real | `providers.yaml` del repositorio rutea `private` al PC |
