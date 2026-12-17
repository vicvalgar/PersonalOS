# Auditoría: el agente local de VictorIA

> **Procedencia**: código del commit `945fb1c` (23-11-2026). Si el repo avanzó, pedí que se
> regenere: auditar código que ya no existe es peor que no auditar.

**Aviso importante para el auditor: el agente no existe.** No hay bucle de decisión, no hay
llamadas a un modelo para clasificar, no hay memoria del asistente. Lo que existe es todo lo
demás: el canal, la bandeja, la captura al vault sin modelo, el router de privacidad y los
recordatorios. Por eso este documento no audita implementación: **audita un diseño y las
decisiones que lo sostienen, y te pregunta si el agente debería existir**.

## 1. Qué es VictorIA

Asistente personal modular, privado y principalmente local, para un único usuario, en su PC
de escritorio. 173 ficheros Python, 73.264 líneas, 1.775 tests verdes. La regla que ordena
todo: **la IA es una capa opcional** sobre módulos que funcionan sin ella.

## 2. El sistema hoy (lo que ya funciona)

| Pieza | Qué hace | ¿Usa modelo? |
| --- | --- | --- |
| Canal | Bot de Telegram por polling. Guarda el mensaje **antes** de despachar. | No |
| Bandeja | Tabla `telegram_update` en SQLite, con clasificación, adjuntos y `message_id`. Pantalla propia con miniaturas. | No |
| Captura | `modules/capture/service.py`: convierte un mensaje en una entrada del vault. Cuatro tipos, dos ejes (`tipo` = dónde cae, `clase` = qué es), deduplicación, `origen`. | **No, y es deliberado** |
| Clasificación | `telegram.clasificar()`: vocabulario cerrado. Lo que no se sabe queda `sin_clasificar`. | No |
| Privacidad | `core/router.py`: `private` por defecto para lo ausente o desconocido; `private` **sólo** va a procesadores locales. | No |
| Recordatorios | Dos fechas, hora de Madrid, agenda diaria en PNG. | No |
| Pantallas | FastAPI + Jinja con CSS propio. | No |

Dicho de otro modo: **el 90% del sistema funciona sin modelo y está probado**. Lo único que
falta es decidir qué hacer con lo que las reglas no alcanzan.

## 3. Qué se le pide al agente (en palabras del usuario)

- Que sea el «cerebro» que filtra y captura para la bandeja, y que proponga dónde va cada
  cosa en el vault («Por leer» con tipos dentro, «Explorar», «Recordatorios»).
- Que entienda lenguaje natural: «ponme un recordatorio para el trabajo de Historia el 12»,
  «¿qué entrego esta semana?».
- Que avise, y que se le pueda responder **reaccionando**, sin teclear.
- Que escriba en el vault sólo después de que el usuario apruebe.
- Que sea local: lo privado no sale a APIs gratuitas.
- Que si duda, lo diga (`sin_clasificar`) en vez de inventar.

## 4. La arquitectura propuesta (lo que hay que auditar)

```
mensaje entra
  → se guarda (nunca se pierde, antes de decidir nada)
  → reglas deterministas: ¿es un comando? ¿es una URL? ¿es texto suelto?
      → si la regla decide: se captura y se acabó, sin modelo
  → si la regla no alcanza: una llamada al modelo local
      · con opciones CERRADAS (elegir entre destinos que existen)
      · una sola decisión por llamada
      · salida validada contra el vocabulario
      · si la salida no valida → `sin_clasificar`, visible
  → propuesta al usuario, con un botón o una reacción
  → el usuario aprueba → se escribe en `Bandeja/` (sólo archivos que el bot posee)
```

Los límites duros que sostienen ese dibujo:

1. **Un solo dueño del canal**: un proceso hace `getUpdates` y un solo escritor de la
   bandeja. Si otro agente lee, lee **lo guardado**; nunca compite por el `offset`.
2. **El vault es fuente de verdad y el agente propone**. El bot nunca edita notas del
   usuario; sólo escribe en archivos que él mismo crea bajo `Bandeja/`.
3. **Un modelo local pequeño no es una frontera de confianza**: pocas herramientas,
   literales; una decisión por llamada; salida validada; caer a `sin_clasificar` es
   preferible a acertar por casualidad.
4. **Privacidad por dato, no por módulo**: lo ausente es `private` y `private` sólo corre
   en local.
5. **Antes de adoptar nada**: un banco de 20-30 mensajes etiquetados a mano para medir.

## 5. Las tensiones que te pido juzgar

1. **¿Hace falta el agente?** El pipeline determinista ya cubre comandos, URLs y texto
   suelto sin modelo, con tests. El agente sólo aportaría el resto. ¿Vale el riesgo de un
   modelo decidiendo dónde va la información del usuario?
2. **Fatiga de confirmación.** Si cada mensaje pide un botón, el usuario acepta sin leer a
   la tercera vez. Y entonces la «aprobación» es teatro, y el agente escribe sin supervisión
   real.
3. **Una decisión por llamada** con un modelo de 3-8B, 30 mensajes al día: ¿es viable en
   latencia y precisión, o el diseño está optimizado para un modelo que el PC no puede
   correr?
4. **El agente que acierta el 85%** llena el vault de un 15% de basura que después hay que
   limpiar a mano. ¿Es mejor que `sin_clasificar` al 100%?
5. **Memoria**: un asistente que «gestiona todo» necesita recordar. ¿Dónde vive esa memoria
   y cómo se evita que se convierta en un segundo vault sin estructura?
6. **El nombre de las cosas**: hoy convive «clasificación» con dos significados —qué es el
   mensaje (bandeja) y qué tan privado es (router)—. ¿Es una bomba de relojería conceptual?

## 6. Qué quiero de vuelta

1. **Veredicto sobre si el agente debe existir**: sí, no, o sólo para una función concreta.
   Con la razón, no con un matiz.
2. Los hallazgos de diseño, por severidad: **bloqueante** (si esto se construye así, rompe
   datos o confianza), **importante**, **menor**.
3. Tu opinión sobre las seis tensiones: cuál es la que hunde el diseño.
4. **La lista de lo que el agente NO debe hacer**, aunque sea técnicamente posible.
5. Si tuvieras que construir esto en una semana, ¿qué dejarías fuera y por qué?
6. ¿Qué evidencia pedirías antes de escribir una línea? (banco de mensajes, métricas,
   umbrales)

## 7. El código que sostiene el diseño

### `modules/capture/service.py` — el pipeline determinista

Su docstring completo, porque las reglas están ahí:

```python
Captura al vault: convertir un mensaje en algo que vive en el Second Brain.

Cuatro tipos, con destinos distintos porque son cosas distintas:

| Tipo | Comando | Destino | Por qué |
| --- | --- | --- | --- |
| Libro pendiente | `/libro` | `Bandeja/libros.md` (lista) | Es una entrada de una lista |
| Enlace para leer | `/enlace` o **una URL pelada** | `Bandeja/para-leer.md` (lista) | También es una lista |
| Algo para ver después | `/ver` | `Bandeja/para-leer.md` (lista, con `· para ver`) | Es lo mismo, pendiente de consumir |
| Nota | `/nota`, **texto suelto** o la pantalla | `Bandeja/notas/<slug>.md` (un archivo) | Una nota crece y se enlaza; una lista no |

Un tercer eje: **`en_vault`**. Una nota puede quedarse sólo en VictorIA
(`Bandeja/.victoria/notas/`, oculta para Obsidian) cuando lo que se guarda es un
enlace de leer una vez y no crece (A6). Sólo la pantalla lo elige, y por defecto
la nota **sí** va al vault: escribir en el vault es lo que no se deshace.

Cada entrada lleva además su **`origen`** —`telegram`, `manual` o `enlace`—, que
es lo que la pantalla enseña en cada fila: la nota lo guarda en su `fuente:` y
la línea de una lista en un segmento más.

Dos ejes, y conviene no confundirlos:

  - **`tipo`** dice **dónde cae**: una lista o un archivo. Es lo que ya era.
  - **`clase`** dice **qué es**: una nota, un enlace o algo para ver después.
    Es lo que el usuario pidió distinguir en el vault («si son notas, enlaces,
    cosas para ver después»). `/ver` cae en la lista de enlaces —lo fija
    `tests/test_capture.py`, que lo cuenta como `enlace`— y se marca en la línea
    con `· para ver` para que el vault los separe sin abrir nada.

Regla dura 3: los agentes proponen, el usuario aprueba. El bot **nunca** edita
notas existentes del usuario (`Libros.md`, `Bienvenido.md`). Sólo escribe en
archivos que él mismo posee bajo `Bandeja/`.

Sin LLM en ningún punto: reconocer un comando, una URL o texto suelto no
necesita modelo (regla dura 7).
```

Y su superficie, con la primera línea de cada docstring:

```python
class Entrada:  #
class Resultado:  #
def normalizar(texto)  # Minúsculas, sin acentos, sin puntuación, espacios colapsados.
def es_url(texto)
def _abre_con(texto, comando)  # True si el mensaje abre con ese comando y límite de palabra.
def _comando_de(texto)  # Devuelve (tipo, comando) si el mensaje abre con un comando válido.
def es_comando(texto)  # Un comando explícito o una URL pelada cuentan como captura.
def detectar_tipo(texto)  # Dónde cae el mensaje: `libro`, `enlace`, `nota`, o `None` si no se captura.
def clase_de(texto)  # Qué es el mensaje: una nota, un enlace o algo para ver después.
def clase_de_suelto(texto)  # Qué es un mensaje **sin** comando: si trae una URL es un enlace; si no, una nota.
def _tipo_de(clase)  # El destino de cada género: una nota es un archivo, lo demás es una lista.
def _quitar_comando(texto)
def parsear(texto)  # Extrae la entrada de un mensaje de captura.
def destino_lista(raiz_vault, tipo)
def destino_nota(raiz_vault, titulo)  # El archivo de la nota: el que ve Obsidian, o el que se queda en VictorIA.
def _clave_de_linea(linea, tipo)  # Extrae lo comparable de una línea ya guardada.
def _clave_de_entrada(entrada)
def ya_existe(ruta, entrada)  # Idempotencia en las listas: mismo enlace, o mismo título de libro.
def formatear(entrada, cuando)
def nota_markdown(entrada, cuando)  # Frontmatter mínimo de `04_VAULT_OBSIDIAN.md` §5.
def capturar(raiz_vault, texto)  # Guarda la entrada en el vault. Idempotente en listas, por título.
def _capturar_lista(raiz_vault, entrada, cuando)
def _capturar_nota(raiz_vault, entrada, cuando)
def anadir_nota(raiz_vault, titulo, contenido)  # Crea una nota desde la pantalla, sin pasar por un mensaje (A7).
def _entradas_de_lista(ruta)  # Devuelve las líneas de una lista, sin la cabecera.
def etiqueta_origen(origen)  # El texto que se pinta para un origen.
def _origen_de(segmentos)  # El origen de una línea ya guardada, buscado entre sus segmentos.
def _partes_de_linea(cuerpo, tipo)  # Una línea de lista, separada en lo que la pantalla pinta.
def _url_del_cuerpo(lineas)  # La URL de una nota cuyo cuerpo es sólo un enlace, o nada.
def _leer_nota(ruta)  # Lo que la pantalla necesita de una nota: título, origen y dónde vive.
def listar_bandeja(raiz_vault)  # Lo que hay pendiente en la bandeja, para mostrarlo en el dashboard.
class Adjunto:  #
def _nombre_seguro(nombre, respaldo)  # Sin rutas ni caracteres peligrosos, pero conservando los acentos.
def guardar_adjunto(raiz_vault, nombre, contenido)  # Guarda un archivo recibido. No lo procesa: cuarentena, no ingestión.
def listar_adjuntos(raiz_vault)
```

### `core/telegram.py` — la clasificación de la bandeja

```python
def clasificar(texto: str, atencion: "Atencion") -> str:
    """Qué es este mensaje, con el vocabulario cerrado de `CLASIFICACIONES`.

    Dos capas, en este orden:

      1. Lo que el módulo declaró en `Atencion.clasificacion`. Es lo único que
         sabe de verdad qué es su contenido, y gana sobre la deducción. Un valor
         fuera del vocabulario se ignora: un módulo no puede meter una etiqueta
         que la base y el panel no conocen.
      2. La deducción de respaldo: el nombre del comando que lo atendió. Así un
         `/debe` es una deuda aunque su módulo no declare nada.

    Lo que no se pudo atender, o falló, queda `sin_clasificar`: inventarle una
    etiqueta sería decidir por el usuario justo lo que él pidió decidir. Lo mismo
    vale para el módulo que reclama un mensaje y no declara qué es: no hay
    deducción que inventar si el mensaje no tiene nombre de comando.
    """
    declarada = getattr(atencion, "clasificacion", None)
    if declarada in CLASIFICACIONES:
        return declarada
    if atencion.motivo or not atencion.destino:
        return SIN_CLASIFICAR
    directa = _POR_DESTINO.get(atencion.destino)
    if directa is not None:
        return directa
    return SIN_CLASIFICAR
```

### `core/router.py` — la privacidad

```python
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
```

### `core/module.py` — el vocabulario cerrado

```python
CLASIFICACIONES = ("private", "internal", "public")
```

### La bandeja, que es donde el agente leería

```sql
ESQUEMA_TELEGRAM = """
CREATE TABLE IF NOT EXISTS telegram_update (
    update_id   INTEGER PRIMARY KEY,
    chat_id     INTEGER,
    user_id     INTEGER,
    message_id  INTEGER,
    texto       TEXT NOT NULL DEFAULT '',
    recibido_at TEXT NOT NULL,
    estado      TEXT NOT NULL DEFAULT 'pendiente',
    destino     TEXT,
    respuesta   TEXT,
    motivo      TEXT,
    -- Qué es el mensaje, no a qué módulo fue: la etiqueta con la que el panel
    -- deja entrar filtrado (`odd/tasks/telegram-clasificacion.md`, S2). Nula en
    -- una fila que todavía no se despachó, que es lo mismo que sin clasificar.
    clasificacion TEXT,
    -- Lo que dedujo el bot, escrito una sola vez. Si el usuario corrige la
    -- etiqueta, ésta se queda: la diferencia entre las dos es el dato que dice
    -- dónde están mal las reglas de deducción (S6). Nula en una fila cuya
    -- deducción no se conoce —las de antes de la columna—: no se adivina.
    clasificacion_sugerida TEXT,
    -- Cuándo el usuario hizo algo con esta fila. Es la acción manual la que la
    -- saca de la bandeja, no el estado: que el bot ya la haya ingerido no es
    -- que el usuario la haya visto (S6).
    revisado_at TEXT,
    -- El adjunto que trajo el mensaje, para poder volver a pedirlo (S4). La
    -- bandeja no lo descarga: guarda con qué pedirlo. `adjunto_file_id` es lo
    -- que se le pasa a `getFile` para la miniatura —de una foto, el del tamaño
    -- mayor— y caduca, así que se pide al pintar en vez de copiarse a disco.
    -- `adjunto_nombre`, `adjunto_mime` y `adjunto_bytes` son del documento.
    --
    -- Vacías y en 0, no `NULL`: no traer adjunto es un dato sabido, no uno que
    -- falte, y así la pantalla no distingue dos ausencias que son lo mismo.
    adjunto_tipo    TEXT NOT NULL DEFAULT '',
    adjunto_file_id TEXT NOT NULL DEFAULT '',
    adjunto_nombre  TEXT NOT NULL DEFAULT '',
    adjunto_mime    TEXT NOT NULL DEFAULT '',
    adjunto_bytes   INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS telegram_update_estado
    ON telegram_update (estado, update_id);

CREATE TABLE IF NOT EXISTS telegram_estado (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
"""
```

## 8. Mi sospecha principal, que quiero que refutes o confirmes

Creo que el agente es **la pieza más peligrosa del proyecto** y también la que menos falta
hace: todo lo demás funciona sin él y está probado. El agente introduce un modelo pequeño
decidiendo, fatiga de confirmación y un 15% de basura silenciosa en el vault. Si eso es
cierto, la decisión correcta no es «qué agente», sino **«qué umbral de duda justifica
llamar a un modelo»** — y quizá la respuesta sea: ninguno, y el usuario clasifica a mano
en la pantalla, que para eso ya existe.

Si te parece una tontería, decilo con la misma claridad.
