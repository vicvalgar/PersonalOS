# VictorIA — Auditoría consolidada y arquitectura recomendada

*3 de noviembre de 2026 · Consolida la primera auditoría, la segunda revisión (mensajería, portátil, Syncthing) y la decisión del modo limitado en el portátil. Donde difiera de las versiones anteriores, **este documento manda**. Sin código.*

## Cómo leer este documento

Cada afirmación lleva una etiqueta:

- **\[V\]** verificado en esta auditoría (fuente al final)
- **\[C\]** dato de terceros o comunidad; con cautela
- **\[I\]** inferencia técnica mía
- **\[P\]** conocimiento previo, no re-verificado hoy
- **\[R\]** recomendación

**Lo que no pude comprobar** (no lo des por hecho):

- `charlesneimog/PocketReader` y `dzimmerer/paperreader`: las búsquedas no devolvieron esos repos. Sin evaluar.
- Los repos `apache/pouchdb` y `syncthing/syncthing`, y la documentación actual de Syncthing: usé su FAQ antigua y guías de terceros.
- Los precios de WhatsApp tras el 1-oct-2026: las fuentes discrepan. Confirmar en la página de Meta.
- Los términos de datos de Google AI Studio para el EEE: los vi citados por un tercero, no en la web de Google.
- La calidad real en español de Kokoro, Piper, los modelos locales y los LFM: requiere pruebas tuyas.
- Toda cifra de velocidad de modelos sale de fuentes de terceros o es estimación mía. **Hay que medirla en tus equipos.**

Las estimaciones de tiempo asumen \~8–10 h/semana.

---

## 1. Resumen ejecutivo

### Recomendación definitiva

**El PC es la autoridad de los datos operativos y el Markdown del vault es la fuente de verdad del conocimiento, desde el dispositivo en que se edite. El móvil habla con VictorIA por Telegram (un bot con sonda larga) y, cuando haya red, por la web que sirve el PC. El portátil usa esa web contra el PC y, con el PC apagado, ofrece un modo limitado de solo Knowledge con IA básica local. Syncthing sincroniza únicamente ficheros (el vault y los backups). No hay motor de sincronización de estado en las fases iniciales. WhatsApp queda descartado.**

### Las diez decisiones que sostienen todo

1. **Monolito modular + un proceso worker.** Sin microservicios.
2. **SQLite (WAL) como único motor de base de datos en los equipos con backend, con instancias independientes por dispositivo**, con FTS5 y búsqueda vectorial embebida. Sin Qdrant; PostgreSQL solo si surge un motivo real.
3. **Tres planos que no se mezclan:** datos de VictorIA (servidor en el PC), ficheros (Syncthing) y conversación (Telegram).
4. **Sin réplica de estado en el móvil** al empezar: comandos idempotentes al PC y vistas de lectura. La sync bidireccional completa queda como plan de reserva.
5. **Telegram sí, WhatsApp no.** Pero Telegram **no es una cola durable** (24 h) ni un canal cifrado de extremo a extremo.
6. **Knowledge es siempre local en el portátil.** No hay «modo» que conmutar para las notas: lo que cambia es de dónde sale la IA y qué otros módulos están disponibles.
7. **Markdown/Obsidian es la fuente de verdad.** Índices y embeddings son reconstruibles; los agentes proponen y tú apruebas.
8. **IA como capa opcional** con un router estático: tu Qwen3.6-35B-A3B como carril «frontier», un modelo pequeño para tareas rápidas, y proveedores externos solo para datos no privados.
9. **Seguridad y backups desde la Fase 1**, con simulacro de restauración.
10. **MVP = Core + Telegram + captura + Finance** (≈ 8–12 semanas). El resto se construye después.

### Qué cambió respecto a lo que se dijo antes

| Antes | Ahora | Por qué |
| --- | --- | --- |
| PWA offline con motor de sync propio (6–10 semanas de trabajo) | Nivel 0 sin réplica; sync completa de reserva | La mensajería y el PC como autoridad eliminan casi todo el problema |
| HTTPS estable como bloqueo crítico | Solo hace falta si mantienes la PWA con cola | El bot solo hace conexiones salientes **\[V\]** |
| `gpt-oss:20b` como modelo base | Qwen3.6-35B-A3B como «frontier»; `gpt-oss:20b` como alternativa | Ya lo tienes funcionando |
| Portátil con IA local de \~4B–9B | Modelo de 1–2B (o MoE de 1B activo) y contexto corto | El T490 no da para más (sección 4.6) |
| Carpeta de backups SQLite en el portátil | Solo cifrada, o sin datos de Finance | El portátil se pierde con más facilidad |

---

## 2. Principios y restricciones

1. Proyecto personal, privado y principalmente local.
2. Costes recurrentes obligatorios ≈ 0.
3. El PC ejecuta los procesos pesados y los modelos grandes.
4. La IA es una capa adicional: ningún módulo depende de ella.
5. Modular, sin microservicios innecesarios.
6. Mantenible por una sola persona.
7. Sin servicios comerciales obligatorios para almacenar los datos.
8. Datos exportables y recuperables.
9. Obsidian/Markdown es la fuente de verdad del Second Brain.
10. Privacidad por encima de la comodidad.
11. Contempla PC, portátil y móvil.
12. **Sin multi-master:** existe una autoridad por cada clase de dato: el PC para los datos operativos y los ficheros Markdown para el conocimiento.

---

## 3. Arquitectura recomendada

### 3.1 Los tres planos

| Plano | Qué lleva | Cómo | Conflictos |
| --- | --- | --- | --- |
| **Datos de VictorIA** | Finanzas, fitness, capturas, ajustes | Servidor en el PC; comandos y consultas | Control de versión al editar (`If-Match`); idempotencia |
| **Ficheros** | Vault Markdown, documentos, copias de backup | Syncthing, continuo | A nivel de fichero (`.sync-conflict-*`) |
| **Conversación** | Entradas rápidas, avisos, entrega de audio | Telegram | No aplica |

### 3.2 Componentes y flujos

```
 Móvil                         Telegram                          PC (autoridad)
 ┌──────────────┐ mensajes  ┌──────────────────────┐ getUpdates ┌──────────────────────────────┐
 │ Telegram app │─────────▶│ cola del bot (≤24 h)│◀─(saliente)─│ Adaptador Telegram           │
 │ (+ PWA opc.) │◀─respuestas│                     │───────────▶│   ↓ comandos y consultas     │
 └──────────────┘          └─────────────────────┘            │ Core (FastAPI) + worker      │
 ┌──────────────┐   navegador por LAN o VPN                     │  módulos: capture, finance…│
 │ Portátil T490 │───────────────────────────────────────▶│ SQLite · blobs · cola jobs   │
 │ Obsidian +   │◀═ Syncthing (ficheros) ═════════════▶│ Vault (Git) · docs · backups  │
 │ Core reducido│                                             │ llama-server · Ollama · TTS  │
 └──────────────┘                                             └───────────────────────────┘
```

El bot es un **adaptador** más, igual que la web. Cada módulo expone `commands` (escrituras idempotentes) y `queries` (lecturas). Así la mensajería no es el producto: es una puerta.

### 3.3 Qué ejecuta y almacena cada dispositivo

| Dispositivo | Ejecuta | Almacena |
| --- | --- | --- |
| **PC** (RTX 5060 Ti 16 GB, 32 GB RAM, Windows) | Core completo, worker, adaptador de Telegram, `llama-server` con el modelo frontier, Ollama o equivalente para modelos pequeños y embeddings, TTS, Syncthing, backups | SQLite principal, blobs, vault (Git), documentos, backups. **Fuente de verdad** |
| **Portátil (ThinkPad T490):** Navegador, Obsidian, Syncthing y plugins de IA local durante la Etapa A. Si esta solución no satisface los criterios de aceptación, se desarrollará el perfil `knowledge-lite` (Etapa B). Almacena una copia de trabajo del Vault, un índice FTS5 local y no contiene datos de Finance en claro. |
| **Móvil** (Android) | Telegram; opcionalmente navegador/PWA; opcionalmente Obsidian + fork de Syncthing | Historial del chat (espejo); en la PWA, solo una cola diminuta de comandos pendientes |

### 3.4 Software

- **Backend:** FastAPI + SQLAlchemy + Alembic sobre SQLite. **Frontend:** React + TypeScript + Vite; una sola UI para escritorio y móvil.
- **Bus de eventos en proceso** y cola de trabajos en una tabla SQLite (sin Redis ni Celery). Un **worker** aparte (mismo código) para trabajos largos y para serializar el uso de la GPU.
- **Perfiles de ejecución:** una sola base de código y una sola API; la configuración decide qué módulos arrancan (`full` en el PC, `knowledge-lite` en el portátil).
- Backend como proceso normal (Programador de tareas de Windows), no como contenedor. Docker solo para servicios opcionales.

```
victoria/
├─ apps/web/               # React + TS: la UI
├─ core/
│  ├─ platform/            # db, jobs, events, files, auth, ai, perfiles
│  ├─ modules/             # capture, finance, fitness, knowledge, reader, assistant
│  │   (cada uno: models, service, commands, queries, api, tests)
│  └─ adapters/            # telegram, vault_fs, llm, tts, web_extract, kraken
├─ packages/api-types/     # tipos TS generados desde OpenAPI
├─ ops/                    # backups, simulacro de restauración, arranque
└─ docs/                   # ADR + C4
(vault)/                     # FUERA del repo: su propio repo Git, ruta configurable
```

**Aclaración: un motor, varias instancias.** SQLite es el único motor de base de datos de VictorIA, pero no existe una instancia compartida entre dispositivos.

- **PC:** base de datos principal con los datos operativos (Finance, Fitness, capturas, configuración).
- **Portátil:** base de datos local e independiente con índices, metadatos y datos derivados de Knowledge.
- **Móvil:** almacenamiento local limitado del navegador para la cola de comandos pendientes, solo si se activa la PWA con cola.

Las bases de datos locales no se sincronizan con Syncthing: cada dispositivo mantiene sus propios datos derivados, reconstruibles desde sus fuentes originales.

**Aclaración: perfiles de ejecución.** Una sola base de código, una API común y perfiles según el dispositivo:

- **`full` (PC):** Core completo, todos los módulos, worker, servicios de IA y almacenamiento principal.
- **`knowledge-lite` (portátil):** solo Knowledge y Basic AI, sobre el vault local y su propia base de índices.

Ambos perfiles comparten modelos de datos, contratos API, lógica reutilizable y componentes del frontend siempre que sea posible. No se mantienen dos implementaciones ni se sincronizan sus bases de datos: la configuración decide qué módulos y servicios hay en cada instancia.

### 3.5 Almacenamiento: qué va dónde

| Dato | Dónde | ¿Reconstruible? |
| --- | --- | --- |
| Datos operativos (finanzas, fitness, capturas, ajustes) | SQLite del PC | **No** (fuente de verdad) |
| Notas | Vault Markdown (Git en el PC) | **No** |
| FTS, vectores, aristas de enlaces | Tablas derivadas en cada dispositivo | **Sí, 100 %** |
| Clips, PDF, EPUB | Disco por hash (`sha256`) | Originales no; derivados sí |
| Audio TTS | Disco por hash | **Sí** |
| Chat y memoria del asistente | SQLite del dispositivo (local) | No |

- **Un hecho, un dueño.** Si el índice y el fichero discrepan, gana el fichero.
- **Integridad:** claves foráneas activas, `CHECK` en repartos, `integrity_check` nocturno.
- **Reconstruir:** `victoria reindex --all` borra las tablas derivadas y reescanea. Medir el tiempo real.
- Los índices viven **fuera** de la carpeta sincronizada.

**Aclaración: autoridad del vault.** Hay que distinguir entre la autoridad de los datos operativos y la fuente de verdad del Second Brain.

- **Datos operativos:** el PC es la autoridad. El portátil y el móvil no mantienen réplicas independientes de Finance, Fitness u otros módulos.
- **Knowledge:** los ficheros Markdown son la fuente de verdad, desde cualquier dispositivo en el que se creen o modifiquen.
- **Git:** el repositorio principal del vault está en el PC. El portátil mantiene una copia de trabajo sincronizada con Syncthing, sin sincronizar `.git`.
- **Índices:** cada dispositivo mantiene los suyos, reconstruibles desde el contenido Markdown.

El PC es la autoridad de los datos operativos, pero no el propietario exclusivo de las modificaciones del vault.

### 3.6 Datos conceptuales y reglas de dinero

- **Núcleo:** `inbox_update`, `audit_log`, `job`, `blob`, `setting`. **Captura:** `capture`. **Finance:** `account`, `category`, `transaction`, `budget`, `group`, `member`, `shared_expense`, `split`, `settlement`. **Fitness:** `exercise`, `routine`, `workout`, `set`, `measurement`. **Reader:** `library_item`, `reading_progress`, `audio_chunk`. **Knowledge:** `note_index`, `chunk`, `edge`, `proposal`. **Asistente:** `conversation`, `message`, `tool_call_log`, `memory_item`.
- Claves **UUIDv7** generadas por el cliente; `rev` y `deleted_at` en toda entidad editable, para dejar abierta la puerta a una sync futura.
- **Dinero en unidades menores (enteros)**; moneda por grupo. `sum(split) = amount` siempre; los céntimos sobrantes, por el método del mayor resto.
- Si adelantas 120 € y tu parte es 30 €, el gasto neto es 30 € y «pendiente de recuperar» es 90 €: ambos **derivados**, nunca guardados. Una liquidación es un registro propio y no genera gasto.

---

## 4. Modo limitado en el portátil

Objetivo: poder trabajar con **Knowledge** y una **IA básica** desde el portátil cuando el PC está apagado, sin multi-master y sin sincronizar bases de datos.

### 4.1 Veredicto

La decisión es sensata y compatible con tus principios, con tres correcciones:

1. **Syncthing solo sincroniza con los dos equipos encendidos a la vez** **\[P\]**. Si apagas el PC antes de terminar de sincronizar, el portátil trabaja sobre un vault viejo y habrá conflictos al volver. Es el punto débil real.
2. **Para Knowledge no hay failover:** el vault y el índice ya están en el portátil, así que Knowledge es **siempre local** allí.
3. **¿Qué aporta VictorIA en el portátil que no dé Obsidian con un plugin?** Con el PC apagado, la integración entre módulos desaparece. Quedan búsqueda e IA sobre notas, que ya cubren plugins con Ollama (Local GPT, MIT; Large Language Models, MIT; Semantic Backlinks con embeddings locales de bge-m3, MIT **\[V\]**). Lo que no dan: citas con ruta y encabezado, y propuestas con comparación por hash.

**Por eso, dos etapas:** **A)** sin código: Obsidian + Syncthing + plugin con modelo local, hasta que notes un hueco real. **B)** el Core reducido.

**Criterio de aceptación de la Etapa A.** Se considera satisfactoria si, con el PC completamente apagado, permite:

1. Consultar y navegar por el vault.
2. Buscar notas y contenido con búsqueda local.
3. Crear, editar, renombrar y eliminar notas.
4. Usar Basic AI para explicar conceptos, reescribir textos, resumir en local las notas cortas (hasta \~1,5K tokens) y, con internet, resumir las largas con la API de Google AI Studio (Gemma 4), solo con tu confirmación y sin enviar contenido private por defecto y sugerir conexiones.
5. Trabajar sin depender de servicios alojados en el PC.
6. Sincronizar después los cambios con el PC sin pérdidas silenciosas.

Si no ofrece una experiencia suficientemente integrada, se desarrolla la Etapa B: el Core reducido con perfil `knowledge-lite`. El objetivo no es construir una segunda aplicación de Knowledge, sino una experiencia integrada que justifique el desarrollo frente a usar Obsidian y sus plugins directamente.

### 4.2 Diseño

- **Una API con perfiles**, no dos servicios. El perfil `knowledge-lite` arranca solo `knowledge` y el asistente básico.
- **Capacidades por módulo**, no un interruptor global: cada módulo declara si es `local` (Knowledge) o `solo remoto` (Finance, Fitness, Reader). La UI muestra «no disponible sin el PC» en los remotos.
- **La UI se sirve desde `localhost` en el portátil** y llama al PC como API remota (CORS y token) cuando hace falta. Evita mezclar orígenes y los permisos de red local de Chrome **\[I\]**. Se prueba en el experimento L3.
- **Estado no derivable de Knowledge:** nada que no sea derivado vive solo en SQLite. Propuestas y salidas van a ficheros del vault (`_proposals/`, `_agent/`); el historial de chat se declara local por dispositivo.
- **Versión de esquema del vault:** un fichero la declara y el Core se niega a escribir si encuentra una más nueva (evita desfases entre PC y portátil).
- **Reglas de portabilidad desde la Fase 1** (cuestan casi nada ahora): solo SQLite, sin dependencia de Docker ni CUDA, rutas configurables, índices fuera del vault, y cuidado con Windows: la escritura atómica por renombrado puede fallar si Obsidian o Syncthing tienen el fichero abierto **\[P\]**.
- **Captura en el portátil:** la misma pipeline puede correr allí (pegar una URL en la web local) y escribir a `_inbox/` con nombre único (UUID + dispositivo). Dos escritores, cero colisiones.

### 4.3 Vault y conflictos

- **Syncthing:** PC ↔ portátil en modo enviar y recibir, versionado escalonado **\[V\]**, `.stignore` para el estado volátil de `.obsidian` (por ejemplo `workspace*.json`).
- **Cuando dos equipos editan el mismo fichero**, El comportamiento de Syncthing ante modificaciones concurrentes, conflictos y combinaciones de borrado y edición debe verificarse con la documentación vigente y mediante pruebas controladas. Hasta entonces, VictorIA no debe depender de una política concreta de resolución automática: los conflictos detectados se conservan y se revisan manualmente.
- **Detección:** el indexador ignora `*.sync-conflict-*` y los lista como tarea pendiente en una pantalla de revisión con comparación de dos versiones. **Nunca se fusiona con IA.**
- **Frescura del vault:** la UI muestra la hora de la última sincronización completa (se puede leer de la API REST de Syncthing **\[P\]**) y avisa si es antigua. Un botón «sincronizar y apagar» en el PC espera a que termine antes de apagar **\[I\]**.
- **Una regla que reduce choques:** VictorIA escribe solo en `_inbox/`, `_proposals/` y `_agent/`. El resto del vault es tuyo.
- **Git:** el repo del vault vive en el PC; `.git` va en `.stignore` en los demás equipos. Las ediciones humanas llegan por Syncthing y un trabajo periódico las registra con `git commit`. En el portátil, un directorio git **separado y sin sincronizar** (`--git-dir` fuera del vault) da historial de lo editado con el PC apagado **\[I\]**. Los dos historiales nunca se fusionan.

La autoridad del vault y de los datos operativos queda definida en la aclaración de 3.5: el Markdown es la fuente de verdad del conocimiento, desde el dispositivo que sea.

### 4.4 Índices FTS5 locales

- Cada dispositivo tiene su propio `index.db`, reconstruible.
- **Detección de cambios:** vigilante de ficheros más una **reconciliación periódica** por `mtime`, tamaño y `sha256`; el vigilante puede perder eventos, la reconciliación no.
- **Renombrados:** una ruta nueva con un `id` (frontmatter) ya conocido actualiza la ruta, sin recalcular.
- **Borrados:** una ruta desaparece y su `id` no aparece en otra → se borran sus filas.
- **En el portátil: solo FTS5 al principio.** Los vectores, solo si una prueba demuestra que compensan: calcular embeddings en una CPU de 15 W es lento. Una opción a estudiar después: que el PC genere los vectores y el portátil los reciba como caché de solo lectura por contenido.

### 4.5 Detección del PC

- Comprobación de salud (`/health` con tiempo límite corto) contra el nombre estable de Tailscale, con **histeresis** (por ejemplo, tres fallos seguidos antes de declararlo caído) y un aviso visible.
- Solo afecta a: (a) el proveedor de IA (PC si responde; si no, el siguiente de la lista) y (b) los módulos remotos.
- Los cambios de Knowledge no dependen de esa detección: siempre van al vault local.

### 4.6 IA básica en el T490

**Realidad del equipo:** i5-8365U (4 núcleos, 15 W), sin GPU útil y, creo, sin AVX-512 **\[P\]**.

- Un test con un i5 de portátil dio 7–10 tok/s en modelos de 3–4B y 18–36 tok/s en los de menos de 2B **\[C\]**. Otro midió el procesado del prompt en \~20 tok/s **\[C\]**.
- Cuenta con **3–7 tok/s** de salida y **\~100 s** para digerir 2K tokens de contexto **\[I\]**. Contexto máximo recomendado: 1,5K.
- El portátil también es tu máquina de trabajo (Anaconda, Power BI, KNIME → consumo de RAM) y el SSD es de solo 256 GB: vigila el espacio.

**Candidatos (decide la prueba L1, no la teoría):**

| Modelo | Por qué | Aviso |
| --- | --- | --- |
| **Qwen3.5 2B** (\~1,5 GB en Q4 **\[C\]**) | Soporte maduro en Ollama y llama.cpp. Opción por defecto provisional | Calidad modesta |
| **LFM3-1.7B** (1,73B parámetros, \~1 GB en 4 bits, contexto de 256K, español entre sus idiomas, entrenado para agentes **\[V\]**) | Diseñado para el borde; muy ligero | Requiere una compilación de llama.cpp con soporte de LFM3 **\[V\]**: puede no estar aún en Ollama **\[I\]**. Licencia LFM Open License v1.0, no Apache: tope de 10 M$ de ingresos para uso comercial **\[C\]**; irrelevante para uso personal |
| **LFM2.5-8B-A1B** (MoE con \~1B activo, contexto de 128K **\[V\]**) | Al activar solo \~1B, debería ir como un modelo pequeño con más conocimiento total **\[I\]** | Ocupa más RAM (\~5 GB **\[I\]**); mismo tipo de licencia |
| Qwen3.5 4B (3,3–4 GB **\[V\]**) | Más calidad, más lento | Solo para tareas no interactivas |

**Sobre los LFM:** Liquid los plantea como modelos de borde que conviene afinar para casos estrechos **\[V\]**. Son buenos candidatos para extracción, clasificación y reescritura corta; no esperes redacción larga en español ni razonamiento complejo. El español está entre sus idiomas **\[V\]**, pero su calidad en tu caso está sin medir. Liquid ofrece además modelos de decisión para clasificar y enrutar, y un embedding de 350M **\[V\]**; ambos son candidatos a probar.

**Uso realista:** reescribir un párrafo, explicar un concepto, extraer etiquetas, clasificar. **No** resumir notas largas ni hacer RAG con mucho contexto en local; para eso, el PC, o un proveedor externo con datos no privados (sección 5.6).

### 4.7 Seguridad, backups y recuperación del modo limitado

- **Dispositivo:** cifrado de disco (BitLocker **\[P\]**), Ollama y Core solo en `127.0.0.1`, token del PC en el Administrador de credenciales, y revocación del dispositivo en Tailscale si se pierde.
- **Finance fuera del portátil:** si el portátil recibe copias de seguridad, van **cifradas** (por ejemplo con `age`/`restic` **\[P\]**) o sin datos de Finance.
- **Backups:** Syncthing no es un backup (replica los borrados **\[V\]**). La red de seguridad es el versionado escalonado en ambos lados, más Git en el PC.
- **Si el portátil muere:** se resincroniza el vault desde el PC y se reconstruye el índice. Solo se pierde lo editado y no sincronizado.

### 4.8 Impacto en el plan

| Pieza | Esfuerzo **\[I\]** | Cuándo |
| --- | --- | --- |
| Etapa A (plugin + Syncthing) | 0–4 h | En cuanto Knowledge esté estable |
| Core reducido mínimo (perfil, FTS5 con reconciliación, revisión de conflictos, proveedor local) | 25–40 h (3–5 semanas) | Después de Knowledge en el PC |
| Vectores en el portátil y conmutación automática avanzada | 20–30 h | Aplazado |
| Reglas de portabilidad | ≈ 0 | **Ya, en la Fase 1** |

La Etapa B es condicional: solo se desarrolla si la Etapa A no cumple los criterios de aceptación de 4.1.

---

## 5. Inteligencia artificial

### 5.1 Router estático y carriles

Una tabla `tarea → proveedor/modelo` en configuración, con alternativa y anulación manual. Un cliente único **compatible con la API de OpenAI**, que sirve para `llama-server`, Ollama y proveedores externos **\[P\]**. Sin router que «adivine» con otro LLM.

| Carril | Modelo | Para qué |
| --- | --- | --- |
| `frontier` | Qwen3.6-35B-A3B (`llama-server`) | Tareas difíciles, agentes, trabajos por lotes |
| `fast` | Modelo pequeño residente (4B–9B en el PC; 1–2B en el portátil) | Extracción, clasificación, respuestas cortas |
| `embed` | `bge-m3` (o `embeddinggemma`) | Búsqueda semántica |
| `external` | Opcional | Solo datos `public` |

**Sensibilidad de datos:** cada dato lleva `public`, `internal` o `private` (por defecto `private`). El router **impide** enviar `private` a un proveedor externo y registra cada llamada externa. La misma etiqueta gobierna lo que sale por Telegram.

### 5.2 Tu modelo frontier: Qwen3.6-35B-A3B

- **Qué es:** MoE de 35B con \~3B activos. En Q4 pesa \~20 GB **\[C\]**, así que no cabe en 16 GB de VRAM: lo haces funcionar descargando expertos a la RAM.
- **Inteligencia:** en el índice de Artificial Analysis v4.0 saca 43, frente a 33 de gpt-oss-120b **\[C\]**. La mediana de modelos abiertos de tamaño parecido es 15 **\[C\]**. **Solo se pueden comparar índices de la misma versión:** en otra versión la misma pareja sale 18 frente a 12 **\[C\]**. No lo pondría al nivel de los modelos de pago punteros (sin medir).
- **Alternativas mejores en benchmarks:** Qwen3.6-27B denso (46 **\[C\]**) y Qwen3.8-27B (14-ago-2026, Apache-2.0, razonamiento activo por defecto **\[C\]**; 52 en un listado de terceros, una sola fuente **\[C\]**). Son densos y su Q4 ronda los 16,7 GiB **\[C\]**: en tu GPU se desbordan a RAM y pierden velocidad (\~15 tok/s en la comparativa que usé antes **\[C\]**), además de gastar más tokens razonando.
- **Gemma 4 26B-A4B** es peor en herramientas (68 frente a 81 en TAU2) pero mejor en Arena Elo **\[C\]**. Candidata para redactar en español.
- **Decisión \[R\]:** mantener el 35B-A3B como `frontier`. Antes de cambiarlo, comparar **a ciegas** con Qwen3.8-27B (y Gemma 4 26B-A4B en español) en 15–20 tareas reales con un presupuesto de tokens fijo, midiendo calidad, tok/s y tiempo total (experimento M1).

### 5.3 Modelos por tarea (PC de 16 GB de VRAM)

La tabla viene de **una sola** comparativa de terceros del 26-oct-2026 medida en tu GPU **\[C\]**; úsala como lista corta para reproducir.

| Tarea | Principal | Alternativa | Notas |
| --- | --- | --- | --- |
| Conversación y agentes | Qwen3.6-35B-A3B | `gpt-oss:20b` (13 GB, \~95 tok/s, cabe con 64K de contexto) **\[C\]** | `gpt-oss` es el carril rápido de razonamiento |
| Redacción en español | Gemma 4 (26B-A4B o `12b-it-qat`) | Qwen3.6-35B-A3B | Sin medir |
| Extracción y clasificación | `qwen3.5:9b` (6,6 GB, \~68 tok/s) **\[C\]** | LFM (modelos de decisión) | Salida con esquema; razonamiento desactivado |
| Código | El frontier local; para trabajo serio, un proveedor externo | — | Que VictorIA no dependa de ello |
| Embeddings | `bge-m3` (1,2 GB, 1024 dim., 8K de contexto) **\[C\]** | `embeddinggemma` | Mejor en CPU para no pelear VRAM |
| Reranking | **Ninguno al inicio** | Evaluar solo si M1 lo justifica | Un servicio más |
| Visión (tickets) | Gemma 4 `12b-it-qat` | `qwen3.5:9b` | Opcional |

### 5.4 VRAM

- Con el frontier cargado, los embeddings y el TTS compiten por la VRAM. **Hay que medir** cuánto ocupa el frontier con tu descarga de expertos y qué sobra para `bge-m3` y Kokoro (experimento M2).
- Cola de trabajos con **carriles de GPU**: el carril `llm` es exclusivo; TTS y embeddings entran cuando está libre. `llama-server` no cambia de modelo en caliente como Ollama: si necesitas varios modelos residentes, hay herramientas de intercambio **\[P\]**.

### 5.5 Agentes, memoria y RAG

- **Un orquestador** con habilidades por tarea, no una flota de agentes autónomos. Límite de pasos y registro de cada herramienta en `tool_call_log`.
- **Memoria explícita:** una tabla `memory_item` con hechos que tú apruebas. Nada de memoria implícita opaca.
- **RAG:** fragmentos por encabezado (orientativo 300–800 tokens **\[I\]**), con ruta de nota y encabezado como metadatos. Toda respuesta cita ruta y encabezado; si no recupera nada, dice que no lo sabe.
- **Búsqueda híbrida:** FTS5 + vectores con fusión por rangos recíprocos (k=60, como en el repo de referencia **\[V\]**) y expansión a un salto por enlaces. GraphRAG pesado, no.

### 5.6 Proveedores externos

- **Gemma 4 por Google AI Studio/Gemini API:** Gemma 4 31B y 26B-A4B figuran gratis en el nivel gratuito **\[C\]**; los límites por modelo se ven en la consola **\[C\]**. En el nivel gratuito Google puede usar el contenido para mejorar sus productos **\[C\]**. Según los términos citados por un tercero, en el EEE se aplican las condiciones del nivel de pago incluso sin pagar **\[C\]**. **Verifícalo en la web de Google antes de enviar nada privado.** Encaje: solo datos `public`, o texto que elijas enviar tú. Es la mejor «IA potente» del portátil cuando hay internet y el PC está apagado.
- **OpenCode Go** (proveedor de modelos, $10/mes **\[V\]**, planes cambiantes) y **OpenCode** (el agente de terminal) son cosas distintas. Go es un proveedor opcional detrás del router, siempre con datos `public`. Sus condiciones para uso automatizado no están verificadas (experimento E8).

**Regla para resúmenes con la API de Google AI Studio.** Es el camino previsto para los resúmenes largos del portátil cuando no hay PC, y exige:

- Internet; sin red, se resume en local (solo notas cortas) o se aplaza.
- **Confirmación en cada petición**, con vista previa de exactamente qué texto se envía.
- Nada de contenido `private` por defecto: solo notas marcadas como `public` o texto que elijas enviar tú.
- Registro de cada envío en `tool_call_log`.
- Verificar antes en la web de Google cómo trata los datos en el EEE (hoy solo lo he visto citado por un tercero).

---

## 6. Móvil y mensajería

### 6.1 Telegram frente a WhatsApp

| Aspecto | Telegram (Bot API) | WhatsApp (Cloud API) |
| --- | --- | --- |
| Alta | Crear el bot con @BotFather **\[V\]** | Cuenta de Meta verificada, número, tokens y plantillas aprobadas **\[C\]** |
| Recepción | `getUpdates` (sonda larga, sin endpoint público) o webhook; son excluyentes **\[V\]** | Solo webhook: endpoint HTTPS público **\[C\]** |
| Con el servidor apagado | Telegram guarda las novedades **hasta 24 h** **\[V\]** | Meta reintenta un tiempo limitado **\[P\]**, sin verificar |
| Coste | La API no cobra; la difusión masiva de pago es opcional **\[V\]** | Responder dentro de 24 h es gratis; las plantillas fuera de la ventana, de pago **\[C\]**. Las fuentes discrepan sobre si desde el 1-oct-2026 también se cobran respuestas y plantillas de utilidad dentro de la ventana **\[C\]**: confirmar |
| Notificaciones de VictorIA | Libres hacia un chat que ya te escribió el bot | Fuera de la ventana exigen plantilla (de pago): para avisarte a ti mismo es el caso normal |
| Archivos | Descarga hasta 20 MB y subida hasta 50 MB; con un servidor local de la Bot API, subida de 2000 MB **\[V\]** | Sin verificar |
| Límites de envío | \~1 mensaje/s por chat; \~30/s en difusión **\[V\]** | Según plantillas y calidad del número **\[P\]** |
| Privacidad | Cifrado cliente-servidor; Telegram puede acceder al contenido de los chats en la nube. Solo los chats secretos son de extremo a extremo, y son entre personas **\[C\]** | Meta aloja la API y procesa los mensajes **\[I\]** |
| Alternativas no oficiales | — | Librerías que imitan el cliente van contra los términos y Meta banea números **\[C\]**: descartadas |

**WhatsApp, descartado:** obliga a exponer un endpoint público, cobra los avisos a ti mismo fuera de la ventana y exige verificación de empresa, sin darte privacidad extra que yo haya podido verificar. **No evaluadas:** Signal (sin API oficial de bots **\[P\]**), Matrix (requiere montar un servidor **\[P\]**) y `ntfy` para avisos de una sola dirección **\[P\]**.

### 6.2 Qué funciona bien por chat

| Caso | ¿Por Telegram? | Comentario |
| --- | --- | --- |
| Registrar un gasto | **Sí** | Gramática corta determinista (`12,5 cena @pareja`) + botón de confirmar. Sin LLM |
| Consultar saldo o gastos | **Sí, con decisión de privacidad** | La cifra pasa por la nube de Telegram (6.5) |
| Consultar la rutina | **Sí** | El bot la empuja por la mañana; queda en el chat |
| Registrar muchas series | **±** | Funciona, pero 20 mensajes son más lentos que una pantalla |
| Enviar un artículo o un PDF | **Sí** (hasta 20 MB descargables **\[V\]**) | «Compartir» → Telegram es nativo en Android **\[P\]** |
| Consultar el Second Brain | **Sí**, solo lectura | Respuestas con cita y ruta |
| Escuchar lo capturado | **Sí, muy bien** | El reproductor de Telegram resuelve el segundo plano. A confirmar (T4) |
| Aviso de proceso terminado | **Sí** | Lo que mejor hace un bot |
| Revisar un diff, resolver un conflicto, ajustes y borrados | **No** | Web u Obsidian |

### 6.3 Con el PC apagado o sin conexión

| Necesidad | Lo que da Telegram | Lo que hay que construir |
| --- | --- | --- |
| Conservar la petición si el móvil no tiene red | El cliente de Telegram reintenta al volver la red **\[P\]** | Nada |
| Conservarla si el PC está apagado | El servidor guarda las novedades hasta 24 h **\[V\]** | Nada hasta 24 h; **más allá no hay nada** |
| Procesar al volver | `getUpdates` entrega el atraso en orden, con `update_id` creciente **\[V\]** | Guardar cada novedad en la BD **antes** de confirmar el `offset` |
| No ejecutar dos veces | El `offset` evita duplicados **\[V\]** | Tabla `inbox_update` con `update_id` único + clave de idempotencia |
| Informar del estado | Nada | Respuesta del bot al terminar; reacción en el mensaje si la API lo permite **\[P\]** |
| Avisar de que el PC está apagado | Imposible | Solo con un receptor siempre encendido |

**El problema real son las 24 horas.** Un mensaje que nadie recoge en ese plazo se pierde. Cinco opciones:

| Opción | Cómo | A favor | En contra |
| --- | --- | --- | --- |
| **O1. Aceptar y medir** | Sin nada extra; si no ves «✅» en 24 h, reenvíalo | 0 trabajo, sin terceros | Pérdida silenciosa posible |
| **O2. Relé en la nube** | Webhook sin estado en un servicio gratuito que guarda en cola y responde «PC apagado» | Durable, con acuse | Un tercero más; endpoint público; código extra **\[I\]** |
| **O3. Aparato siempre encendido en casa** | Raspberry Pi o NAS que solo recibe y encola | Sin tercero extra | Hardware y otro punto de fallo **\[I\]** |
| **O4. Cliente de usuario sobre «Mensajes guardados»** | Lee el historial completo con tu cuenta | Durable, sin 24 h | Credenciales de **tu cuenta** en el PC; términos sin verificar **\[P\]** |
| **O5. PWA con cola de comandos** | Para entradas críticas (gastos), la web guarda el comando hasta que el PC lo confirma | Durable | Reintroduce una pequeña parte de la PWA offline |

**Recomendación:** empezar con **O1 y medir** (T2). Si el PC pasa más de 24 h apagado con frecuencia, añadir **O5 solo para gastos**, y **O3** si te pesa no tener acuse. O4, último recurso.

**Ciclo de vida de una petición:** `recibida (guardada) → [pendiente de confirmación] → aplicada | rechazada | duplicada`. Las operaciones con dinero o sobre datos existentes piden un botón de confirmación con caducidad corta.

### 6.4 El papel de la PWA en el móvil

Telegram es el canal inicial del móvil. La web que sirve el PC es imprescindible: la usa el portátil y el móvil la abre cuando hay red. Lo condicional es la PWA instalable con cola local de comandos, que se activa solo si T2 muestra que el PC pasa más de 24 h apagado con frecuencia (opción O5). Si se activa, estos son los cuidados:

- **Cola diminuta:** solo comandos sin confirmar, cada uno con su clave de idempotencia. Se borran solo con el acuse del PC. Botón «exportar pendientes» y `persist()` activado. Nada de copia de datos.
- **Doble canal:** un mismo gasto por Telegram y por la PWA tiene claves distintas y puede duplicarse. Hace falta una detección de posibles duplicados (mismo importe, fecha y descripción en una ventana corta) **\[I\]**.
- **HTTPS y nombre estable:** la PWA instalable y su service worker exigen contexto seguro **\[P\]**; con Tailscale y su certificado se resuelve. Si no mantienes la PWA, no hace falta.
- **Audio en segundo plano:** una PWA solo reproduce desde la página, no desde el service worker **\[V\]**, y puede cortarse si Android mata el proceso **\[V\]**. Por eso el audio sale por Telegram.

### 6.5 Seguridad y privacidad de la mensajería

Telegram es un **transporte con almacenamiento temporal**, no tu sistema de registro: los chats con bots son chats en la nube **\[C\]**.

| Clase | Ejemplos | ¿Por Telegram? |
| --- | --- | --- |
| `public` | Artículos web públicos, su audio, títulos | **Sí** |
| `internal` | Rutinas, estados de proceso, conteos | **Sí** |
| `private` | Importes, saldos, documentos, notas privadas | Entradas sí (hay que escribir el importe). Respuestas mínimas («✅ gasto registrado»). Cifras por chat solo con activación explícita y borrado automático del mensaje del bot **\[P\]** |

Si no quieres que ni un importe pase por Telegram, Finance se queda en la web y el bot recibe solo URLs y PDFs públicos y envía avisos.

| Área | Medida |
| --- | --- |
| Autenticación | Lista blanca por **id numérico** de usuario (no por `@nombre`), solo chat privado; todo lo demás se descarta y se registra |
| Cuenta | Verificación en dos pasos y bloqueo de la app **\[P\]**; si toman tu cuenta, toman el bot |
| Suplantación | Con sonda larga no hay endpoint que falsificar; con webhook, cabecera `secret_token` **\[V\]** |
| Token del bot | En el almacén de credenciales; quien lo tenga recibe tus mensajes futuros: revocar con @BotFather **\[P\]** |
| Qué es una instrucción | Solo el texto que tú escribes. Reenviados, citas, adjuntos y enlaces son **datos no confiables** **\[P\]** |
| Permisos por comando | Lectura (auto) · escritura reversible (auto, con registro) · escritura sobre datos existentes o dinero (botón de confirmación con caducidad) · borrados y ajustes (**solo web**) |
| Lectura/escritura | Consultas sin efectos; escrituras con clave de idempotencia y `audit_log` |
| Archivos recibidos | Cuarentena, límite de tamaño, tipo por contenido, nunca se ejecutan, extracción en proceso sin red ni herramientas |
| Datos expuestos | Telegram ve lo que se envíe o reciba, archivos y metadatos; la VPN ve metadatos de conexión **\[P\]** |
| Lenguaje natural | El LLM solo **propone** un comando; lo ejecuta el código tras tu botón. Límite de tasa y de tamaño |

**Decisión pendiente: privacidad de Telegram.** Antes de implementar los comandos financieros hay que documentar qué información financiera se acepta transmitir por este canal. Reglas provisionales:

- **`public`:** puede enviarse y recibirse libremente.
- **`internal`:** operaciones y notificaciones de carácter general.
- **`private`:** no se envía a proveedores externos por defecto; su transmisión por Telegram exige una decisión explícita.

Para Finance: registrar gastos por Telegram, con respuestas limitadas a confirmaciones mínimas. Saldos, historiales y detalles se quedan en la web hasta que se apruebe expresamente su exposición por el bot.

---

## 7. Sincronización

### 7.1 Tres niveles

| Nivel | Qué es | Esfuerzo **\[I\]** | Cuándo |
| --- | --- | --- | --- |
| **0. Sin réplica** | El móvil envía comandos y lee lo que el PC sirve o empuja. Edición con `If-Match` (409 si alguien editó antes) | \~10–20 h | **Por defecto, fases 1–4** |
| **1. Réplica de solo lectura + cola de comandos** | Copia de lectura reemplazable (saldos, rutina, artículos) y cola de comandos pendientes. Sin fusión | \~25–40 h | Si tras Finance echas de menos leer sin red |
| **2. Sync bidireccional completa** | Diseño de 7.3 | \~60–100 h (6–12 semanas) | Solo si necesitas **editar** entidades complejas sin red |

**Lo que desaparece con el Nivel 0:** replicar tablas, changelog, pull paginado, snapshots, tombstones y su compactación, diario de 60 días, detección de retroceso del servidor, *rebase*. **Lo que se queda:** idempotencia, control de versión al editar, backups, y el vault vía Syncthing.

### 7.2 Reevaluación de la sync propia

- La estimación original de «600–900 líneas» era de código, no de esfuerzo. Con pruebas de caos, borrados concurrentes, paginación con marcas de agua y recuperación tras interrupciones, el esfuerzo real es de **semanas largas**.
- Idempotencia, conflictos, borrados, paginación y recuperación **son** la parte difícil; el Nivel 2 no puede saltarlos.
- **PouchDB/CouchDB tampoco es gratis:** los conflictos son ramas que la aplicación debe resolver **\[V\]**, añade un servidor, y Finance necesita invariantes relacionales (que un reparto sume el total) que SQLite impone y CouchDB no **\[I\]**. Obsidian LiveSync demuestra que funciona en producción **\[V\]**: es el plan B si el prototipo propio se pasa de 2 semanas.
- RxDB (premium desde 1.300 €/año **\[V\]**), PowerSync (servicio FSL **\[V\]**) y ElectricSQL (sin verificar) siguen descartados.
- **Antes de usar el Nivel 2 con Finance:** pruebas de propiedades (convergencia, cero pérdidas, idempotencia), la prueba de restaurar un backup y que el móvil reponga lo perdido, y al menos un mes con datos no críticos.

### 7.3 Diseño de reserva (Nivel 2), resumido

- **Identidad:** UUIDv7 generados en el cliente para entidades y operaciones (`op_id`). Ninguna operación depende del reloj del móvil.
- **Servidor:** cada fila lleva `rev`, `deleted_at` y `updated_seq`; un `changelog` con `seq` global, `op_id` único, `base_rev` y el parche; `sync_conflict` y `device`.
- **Protocolo manual «Sincronizar ahora»:** primero **empujar** (`push`, por lotes, idempotente por `op_id`), luego **traer** (`pull` de filas con `updated_seq > N`, con checkpoint atómico), y *rebase* si quedaba algo pendiente.
- **Conflictos por campo:** si el servidor cambió un campo desde `base_rev` y el cliente también, gana la política del campo (`manual`, `server_wins`, `client_wins`, `max`, `set_union`); **el valor perdedor siempre se guarda**. Borrar frente a editar: gana la edición. Una fila huérfana (grupo borrado) va a cuarentena, no se pierde.
- **Recuperación:** el cliente guarda 60 días de operaciones confirmadas; si el servidor «retrocede» (backup antiguo) las reenvía. Tombstones purgados a los 90 días y solo cuando todos los dispositivos los han visto; snapshot completo para dispositivos muy atrasados.
- **Fuera del motor:** derivados (saldos, estadísticas), el vault y los ficheros grandes (canal propio por `sha256`).

### 7.4 Papel de Syncthing

| Uso | ¿Syncthing? | Configuración |
| --- | --- | --- |
| Vault PC ↔ portátil | **Sí** | Enviar y recibir; versionado escalonado **\[V\]**; `.stignore` para estado volátil de Obsidian |
| Vault ↔ móvil | **Opcional** | Solo si editas notas en el móvil. La app oficial de Android se discontinuó en dic. 2024 y quedan forks **\[V\]**; el acceso a almacenamiento puede degradar el rendimiento **\[V\]** |
| Documentos originales | **Sí**, en `docs/` | VictorIA indexa por hash; no duplica ficheros |
| Backups | **Como transporte**, no como backup | Copias numeradas y cerradas; en el portátil, cifradas. Existe modo de recepción cifrada para equipos no confiables **\[V\]** |
| Bases de datos activas | **Nunca** | `.stignore` para la BD y sus ficheros auxiliares; sincronizar solo copias cerradas **\[I\]** |

**¿Mantener el principio de «Sincronizar ahora»?** Para los datos de VictorIA: con el Nivel 0 no hay botón porque no hay réplica. Para los ficheros: Syncthing es continuo por diseño; puedes pausarlo a mano **\[P\]** (no he verificado si el fork de Android admite horarios o condiciones). No chocan: manejan clases de dato distintas.

---

## 8. Second Brain

### 8.1 Decisiones

| Pregunta | Respuesta |
| --- | --- |
| ¿Qdrant? | **No.** Otro servicio para un volumen pequeño |
| ¿PostgreSQL para metadatos? | **No al inicio.** SQLite |
| ¿Reutilizar harness-wiki? | **Sus convenciones, sí; su código, no.** Es una plantilla para OpenCode, no un backend |
| ¿Qué adaptar? | Contrato `AGENTS.md`, bandeja única de captura, validadores deterministas, permisos duros por carpeta |
| ¿Duplicar información? | El fichero manda; el índice guarda ruta, `note_id` y hashes |
| ¿GraphRAG? | **No** ahora; los wikilinks ya son un grafo: tabla de aristas y expansión a un salto |

### 8.2 Convenciones del vault

- Cada nota lleva un **`id` estable** (UUID) en el frontmatter: clave para detectar renombrados.
- Carpetas reservadas a VictorIA: `_inbox/`, `_proposals/`, `_agent/`. El resto del vault es tuyo: VictorIA lo lee, no lo escribe.
- El vault es un repo Git propio. VictorIA nunca borra ni sobrescribe notas existentes.

### 8.3 Flujo: de la captura de un artículo a la nota

1. Compartes una URL o un PDF con el bot (o la pegas en la web). La URL a veces llega en el campo `text` **\[V\]**: se extrae de ambos.
2. Se guarda la petición (`inbox_update`) y se encola `capture.fetch`.
3. El worker descarga **en el PC**, con protección SSRF (sin redes privadas, redirecciones limitadas), guarda el HTML original como blob y extrae el contenido con Readability/defuddle.
4. **Deduplicación:** URL normalizada + hash del contenido limpio.
5. Se escribe `_inbox/AAAA-MM-DD-slug.md` de forma atómica con frontmatter (`id`, `source`, `captured_at`, `status: inbox`, `hash`) y se hace commit.
6. Syncthing la lleva al portátil (y al móvil si lo activaste).
7. Se indexa (FTS5 + vectores si hay).
8. La IA, si interviene, deja una **propuesta** en `_proposals/`: resumen, etiquetas, enlaces candidatos.
9. Tú apruebas en Obsidian o en la web: cambios simples (etiquetas, un enlace) con botón «aplicar/descartar» en Telegram con comparación por hash; cambios con diff, en la web u Obsidian. Cada aplicación es un commit; el rollback es `git revert`.

### 8.4 Guardarraíles

- El agente **no tiene** herramientas de borrar ni de sobrescribir. Puede: buscar, leer, crear en `_inbox/`, proponer una edición (genera un diff).
- Aplicar una propuesta lo hace código determinista con comparación por hash (`expected_sha256`): si la nota cambió desde la propuesta, se aborta.
- El texto de terceros se procesa con el patrón de cuarentena (sección 10).

---

## 9. Reader y TTS

### 9.1 Decisión

No hay un proyecto que sea «el Reader de VictorIA». Construir un Reader **fino** (extracción + biblioteca + Kokoro + entrega de audio + progreso), usando ideas de OpenReader y Yapit; **OpenReader tal cual** como solución de transición.

| Proyecto | Licencia | Categoría | Nota |
| --- | --- | --- | --- |
| OpenReader | MIT **\[C\]** | Integrar (transición) | v5.4.0 del 28-oct-2026, Kokoro local con español **\[V\]**; BD y auth propias |
| Yapit | AGPL-3.0 **\[V\]** | Inspiración | Limpia LaTeX y citas antes de leer; pila pesada |
| Savr | GPL-3.0 **\[V\]** | Inspiración | PWA «leer después»; extrae en el cliente con proxy CORS |
| PocketReader, paperreader | — | **Sin evaluar** | No localicé los repos |

### 9.2 Kokoro frente a Piper

| Aspecto | Kokoro-82M | Piper |
| --- | --- | --- |
| Licencia | Apache-2.0 **\[V\]** | GPL-3.0 en la rama mantenida; el repo MIT original está archivado desde oct-2025 **\[V\]**; cada voz tiene su licencia |
| Español | 3 voces: `ef_dora`, `em_alex`, `em_santa` **\[V\]** | Varias voces **\[C\]** |
| Marcas de tiempo por palabra | Solo inglés (v1) **\[V\]** | Sin evaluar |
| Calidad real en español | **Sin veredicto: hay que escucharlo** | **Sin veredicto** |

Decisión provisional: Kokoro principal, Piper alternativa; **E5** lo cierra con una escucha ciega.

### 9.3 Entrega del audio

- El PC genera el audio por **fragmentos** (1–3 min) y los envía como audios por Telegram: el reproductor nativo resuelve el segundo plano y los controles de bloqueo. Con la API estándar caben 50 MB por archivo **\[V\]**; para más, servidor local de la Bot API.
- **Solo contenido `public`:** el audio pasa por servidores de Telegram.
- Resaltado por frase, no por palabra.
- A confirmar en T4: reanudación tras cerrar y volver, velocidad y comportamiento con la pantalla apagada.
- Si Telegram no basta, plan B: Capacitor con un plugin de reproducción en segundo plano; la UI no cambia. Expo/React Native, descartado.

---

## 10. Seguridad

### 10.1 Acceso y red

- Un propietario: contraseña larga con hash moderno (argon2id **\[P\]**) y sesión web con cookie `HttpOnly` y `SameSite=Strict`.
- Cada dispositivo: **token de dispositivo** de un solo uso al darlo de alta (QR generado en la web del PC), guardado solo como hash y revocable.
- El backend escucha en `127.0.0.1` y en la interfaz de la VPN. **Sin reenvío de puertos.** HTTPS siempre. CORS y CSRF restrictivos, límites de tasa.
- Acceso remoto: Tailscale al inicio (plan Personal gratuito, uso no comercial **\[V\]**). Es un plano de control comercial: el protocolo es HTTPS plano, así que se puede sustituir por Headscale o WireGuard sin tocar la app.
- Secretos en el almacén de credenciales de Windows, nunca en el repo ni en notas. Claves de Kraken, solo lectura.

### 10.2 Permisos de agentes (valen para la web, Telegram y el asistente)

| Nivel | Qué permite | Confirmación |
| --- | --- | --- |
| **0. Lectura** | Buscar y leer el vault; leer módulos acotados a la tarea | Automática |
| **1. Escritura segura y reversible** | Crear en `_inbox/`, crear propuestas y capturas | Automática, con registro |
| **2. Con confirmación** | Aplicar una propuesta a una nota existente; editar o borrar registros; enviar contenido a un proveedor externo; descargar una URL fuera de la lista permitida; cualquier escritura con dinero | **Cada vez**, con vista previa |
| **3. Prohibido en el MVP** | Terminal, borrar ficheros, `git push`, instalar paquetes, salir de las rutas del vault y los blobs | — |

### 10.3 Inyección de instrucciones y SSRF

- **Patrón de cuarentena:** el modelo que lee texto no confiable (artículos, PDFs, correos) **no tiene herramientas** y devuelve JSON con esquema estricto. El orquestador con herramientas nunca ve el texto crudo, solo campos validados.
- Mostrar salidas de modelos sin imágenes ni enlaces remotos y con `img-src 'self'`, para impedir la exfiltración por URL en imágenes Markdown **\[I\]**.
- El texto de terceros va delimitado y nunca se mezcla con instrucciones del sistema.
- **SSRF:** la descarga de URLs bloquea redes privadas, `localhost` y enlace local, fija la IP resuelta y limita redirecciones, tamaño y tiempo. Yapit usa un proxy Smokescreen para esto **\[V\]**.
- Un pequeño corpus de ataques de inyección como prueba de regresión.

---

## 11. Backups y recuperación

| Qué | Cómo | Frecuencia | Destino | Prueba |
| --- | --- | --- | --- | --- |
| SQLite | API de copia en caliente **\[P\]** | Diaria | Disco externo + copia cifrada opcional | Restaurar y `integrity_check` |
| Vault | `git bundle` | Diaria | Disco externo + copia cifrada | `git fsck` + abrir en Obsidian |
| Blobs | Copia incremental (restic **\[P\]**) | Semanal | Disco externo | Verificación por hash |
| Config | Exportación cifrada manual | Al cambiar | Dos lugares | — |

- Regla 3-2-1. **Syncthing no es un backup** (replica los borrados **\[V\]**); tampoco el móvil.
- Cifrar **antes** de subir a cualquier nube (por ejemplo `age` o `restic` **\[P\]**).
- **Simulacro de restauración mensual**, el primero en la Fase 1: restaurar en una carpeta limpia, arrancar, `integrity_check`, comparar conteos y ejecutar `reindex --all`.
- **Portátil como servidor de emergencia:** solo a mano, restaurando el último backup allí, y con el PC **sin arrancar** su base de datos antigua. Dos servidores a la vez son un *split-brain* que no se fusiona sin el Nivel 2.

---

## 12. Roadmap

Principios: cada fase deja algo usable; lo que condiciona el modelo de datos va primero; los riesgos de plataforma se validan con experimentos baratos *antes* de construir. Duraciones: estimaciones **\[I\]** a 8–10 h/semana.

| Fase | Contenido | Duración | Criterio de aceptación |
| --- | --- | --- | --- |
| **0** | Experimentos T1–T8, L1, M1; decisión de las clases `public/internal/private`; reglas de portabilidad | 1–2 semanas | Cada experimento con resultado escrito (qué, cómo, qué equipo) |
| **1** | Core mínimo, adaptador de Telegram (lista blanca, idempotencia), captura de URL y PDF en cuarentena, web mínima para el portátil, **backups y simulacro de restauración** | 3–4 semanas | Apagar el PC, enviar 5 mensajes, arrancar y ver los 5 sin duplicados; restaurar un backup en limpio |
| **2** | Finance: web pensada para el portátil + comandos `/gasto` | 4–6 semanas | `sum(split) = amount` siempre; el caso de 120 € → 30 € netos y 90 € pendientes sale bien; liquidaciones sin duplicar gasto |
| **Puerta G1** | ¿Echas de menos leer sin red en el móvil? Sí → Nivel 1. ¿Necesitas editar sin red? → valorar Nivel 2 | — | Decisión escrita tras usar Finance |
| **3** | Vault + Knowledge en el PC, Syncthing PC ↔ portátil, **Etapa A en el portátil** | 3–5 semanas | Editar, renombrar y borrar una nota actualiza el índice; `reindex --all` reproduce resultados; los agentes no pueden borrar ni sobrescribir; `git revert` deshace una propuesta |
| **3b** | Core reducido en el portátil (solo si la Etapa A se queda corta) | 3–5 semanas | Con el PC apagado: buscar, editar, ver conflictos y usar el modelo local; sin conflictos silenciosos |
| **4** | Fitness: rutina empujada por la mañana + registro | 2–3 semanas | Una sesión completa registrada y sin duplicados |
| **5** | Reader + TTS con audio por Telegram (solo `public`) | 4–6 semanas | Audio con pantalla apagada y reanudación tras cerrar, o decisión documentada de pasar a Capacitor |
| **6** | Asistente: carriles de IA, RAG con citas, herramientas por niveles | 3–5 semanas | Cada respuesta cita ruta y encabezado; el corpus de inyección no ejecuta herramientas; un dato `private` nunca sale a un proveedor externo (prueba automatizada) |
| **7** | Study Hub, File Manager, Crypto | Oportunista | Antes de construir, probar una semana las herramientas existentes |

**Condición de entrada a la Fase 2:** la política de privacidad de Telegram (6.5) debe estar documentada antes de implementar los comandos financieros. **T2 no bloquea la Fase 0** (ver 15).

**MVP:** fases 0 + 1 + 2 ≈ **8–12 semanas**: capturas desde el móvil, gastos, reparto de gastos compartidos, todo con backups probados y sin depender de ningún LLM. Knowledge usable en el portátil hacia las semanas 14–20.

---

## 13. Costes

| Tipo | Concepto | Coste |
| --- | --- | --- |
| Inicial | Software (todo lo recomendado es gratuito) | 0 € |
| Inicial | Disco externo para backups | Estimación **\[I\]**: unas decenas de euros, si no tienes uno |
| Recurrente **obligatorio** | Electricidad del PC cuando está encendido | Ya lo pagas; ningún servicio de pago obligatorio |
| Opcional | OpenCode Go | $10/mes **\[V\]**; los planes cambian |
| Opcional | Tailscale Personal | 0 €, uso no comercial **\[V\]** |
| Opcional | Gemma 4 por Google AI Studio | 0 € en el nivel gratuito **\[C\]** |
| Opcional | Copia cifrada en OneDrive | 0 € si ya tienes espacio |
| Evitar | RxDB Pro | Desde 1.300 €/año **\[V\]** |
| Evitar | PowerSync Cloud, Obsidian Sync, WhatsApp Cloud API | Pagos o dependencias innecesarias |
| Solo si publicas | App Android en Google Play (Capacitor) | Tasa única **\[P\]**; no hace falta para un APK propio |

Mantenimiento (tiempo): 1–2 h al mes con todo estable **\[I\]**. El portátil con Core reducido añade una segunda instalación que actualizar.

---

## 14. Riesgos

| # | Prioridad | Riesgo | Mitigación | Fase |
| --- | --- | --- | --- | --- |
| R1 | Alta | Pérdida silenciosa de mensajes tras 24 h con el PC apagado **\[V\]** | Medir (T2); O5 para gastos u O3 | 0–1 |
| R2 | Alta | Datos financieros en la nube de Telegram **\[C\]** | Clases `public/internal/private`; respuestas mínimas | 0 |
| R3 | Alta | Cuenta o token de Telegram comprometidos | Dos pasos, almacén de credenciales, revocación | 1 |
| R4 | Alta | Vault del portátil desactualizado porque Syncthing solo sincroniza con ambos encendidos **\[P\]** | Indicador de frescura, «sincronizar y apagar» | 3 |
| R5 | Alta | Agentes con permisos de escritura sin rollback | Niveles, comparación por hash, Git | 3 |
| R6 | Alta | Inyección de instrucciones desde artículos y PDFs | Cuarentena, CSP, SSRF | 3–6 |
| R7 | Alta | Backups sin probar | Simulacro desde la Fase 1 | 1 |
| R8 | Media | Alcance excesivo para una persona | MVP recortado; módulos aplazados | 0–2 |
| R9 | Media | Contención de VRAM entre frontier, embeddings y TTS | Carriles de GPU; medir (M2) | 5–6 |
| R10 | Media | IA local lenta en el T490 | Modelo de 1–2B, uso acotado, Gemma por API para datos públicos | 3b |
| R11 | Media | Dependencia de un fork de Syncthing en Android **\[V\]** | Vault en el móvil opcional | 3 |
| R12 | Media | *Split-brain* si arrancan dos Core con datos | Procedimiento manual de emergencia | 1 |
| R13 | Media | Gastos duplicados por doble canal | Detección por importe, fecha y descripción | 2 |
| R14 | Media | Calidad del TTS en español y marcas de tiempo solo en inglés **\[V\]** | E5; resaltado por frase | 5 |
| R15 | Media | Redondeo del dinero | Enteros en unidades menores; mayor resto | 2 |
| R16 | Baja | Telegram como puerta comercial | Es un adaptador sustituible | — |
| R17 | Baja | Docker en Windows como pieza frágil | Procesos normales; Docker solo opcional | 1 |
| R18 | Baja | Licencias: Piper (GPL-3.0), Yapit (AGPL-3.0), Savr (GPL-3.0), wger (AGPL-3.0) **\[V\]**; LFM con tope de 10 M$ para uso comercial **\[C\]** | Sin problema para uso personal; revisar si distribuyes | — |

---

## 15. Decisiones y experimentos

### Cerradas

1. Monolito modular + worker; sin microservicios.
2. SQLite como único motor de base de datos en los equipos con backend, con instancias independientes por dispositivo; sin Qdrant.
3. PC autoridad; portátil cliente con Knowledge local; Nivel 0 por defecto.
4. WhatsApp descartado; Telegram como adaptador con capa de comandos y consultas.
5. Syncthing para ficheros; nunca para bases de datos activas; `.git` solo en el PC.
6. Clases de datos `public/internal/private` y la regla general de qué viaja por Telegram. La política concreta para datos private sigue abierta (6.5).
7. Lista blanca por id numérico, chat privado, niveles de permisos, borrados solo en web.
8. Idempotencia por `update_id` desde la primera línea.
9. Router estático; frontier = Qwen3.6-35B-A3B; Expo descartado.
10. Reglas de portabilidad desde la Fase 1.

### Abiertas (las cierra un experimento)

| Decisión | La cierra |
| --- | --- |
| ¿O1, O3 u O5 para el PC apagado más de 24 h? | T2 |
| ¿El reproductor de Telegram basta para el Reader? | T4 |
| ¿Vault en el móvil con el fork de Syncthing? | T5 |
| ¿Qué datos `private` aceptas por Telegram? | T6 y tu criterio |
| ¿Modelo del portátil: Qwen3.5 2B, LFM3-1.7B o LFM2.5-8B-A1B? | L1 |
| ¿Frontier: seguir con el 35B-A3B o pasar a Qwen3.8-27B? | M1 |
| ¿Kokoro o Piper en español? | E5 |
| ¿Nivel 1 o 2 de sync? | Puerta G1 |

**Pendiente documental:** la política de privacidad de Telegram (6.5) debe quedar escrita antes de implementar los comandos financieros.

### Experimentos, ordenados por impacto ÷ (coste × dificultad)

| ID | Qué se prueba | Coste | Criterio de éxito |
| --- | --- | --- | --- |
| **T2** | Medir 4 semanas cuántas veces el PC pasa más de 24 h apagado | 0 | Decide O1, O3 u O5 |
| **T1** | Bot mínimo con sonda larga, lista blanca, `inbox_update`; apagar, enviar 5 mensajes, arrancar | 2 h | Llegan en orden, sin duplicados |
| **T3** | Desde el móvil: compartir una URL desde Chrome, un PDF de 15 MB y otro de 25 MB, una foto | 1 h | Ves cómo llega la URL y que el de 25 MB falla en la API estándar **\[V\]** |
| **T4** | Audio de 30–60 min por el bot: pantalla apagada, controles, velocidad, reanudación | 0,5 d | Sigue sonando y retoma donde lo dejaste |
| **T5** | Syncthing: vault de prueba PC ↔ portátil, conflicto provocado, `.stignore`, versionado; móvil con fork | 0,5 d | Sin pérdidas; conflictos como ficheros |
| **L1** | En el T490: `llama-bench` (4, 6 y 8 hilos) y 10 tareas reales en español con Qwen3.5 2B, LFM3-1.7B y LFM2.5-8B-A1B; medir tok/s, prefill, RAM y calidad | 0,5 d | Un modelo con ≥ 5 tok/s y calidad aceptable en reescribir y explicar |
| **L2** | «Sincronizar y apagar»: leer el estado de Syncthing y retrasar el apagado | 3 h | El portátil siempre queda al día tras apagar el PC |
| **L3** | UI servida desde `localhost` en el portátil llamando al PC por la VPN | 1 h | Funciona sin avisos de permisos de red local |
| **M1** | Qwen3.6-35B-A3B frente a Qwen3.8-27B (y Gemma 4 26B-A4B en español): 15–20 tareas, ciego, presupuesto de tokens fijo | 1 d | Calidad, tok/s y tiempo total comparados |
| **M2** | VRAM con el frontier, `bge-m3` y Kokoro a la vez | 2 h | Todo cabe sin desbordar |
| T6, T7, T8 | Borrado automático de mensajes del bot; portátil por LAN y VPN; servidor local de la Bot API si hacen falta PDFs de más de 20 MB | 1–2 h | — |
| E5, E7, E8 | TTS en español (escucha ciega); índice del vault (tiempo de reconstrucción y renombrados); términos de OpenCode Go | 1 h–2 h | — |

**Calendario de T2.** T2 necesita cuatro semanas de observación, así que no bloquea el cierre de la Fase 0. Se inicia en la primera semana y corre en segundo plano; T1, T3, T4, L1, M1 y el resto de experimentos que no dependen de él se ejecutan en paralelo. Se documentan los resultados parciales y la decisión entre O1, O3 y O5 se toma al terminar el periodo. La Fase 0 mantiene su duración de 1–2 semanas para las validaciones iniciales.

---

## 16. Plan de acción inmediato

**Semana 1**

1. Crear el repo con la estructura de 3.4 y `docs/` para ADR.
2. Ejecutar **T1, T3 y T4** y arrancar **T2** (medir el apagado del PC) en segundo plano.
3. ADR 001: «PC como autoridad; Knowledge siempre local en el portátil».

**Semana 2**

4. **L1** (modelos del T490), **M1** (frontier) y **T5** (Syncthing).
5. Decidir las clases `private` con los resultados de T6.
6. Esquema SQLite de la Fase 1: `inbox_update`, `audit_log`, `job`, `blob`, `capture`.

**Semanas 3–5**

7. Adaptador de Telegram con lista blanca e idempotencia; captura de URL y PDF en cuarentena.
8. Web mínima servida por el PC; primer backup y primer simulacro de restauración.

T2 sigue midiendo hasta aproximadamente la semana 5. La decisión entre O1, O3 y O5 se toma entonces; si resulta O5, debe estar tomada antes de empezar los comandos de gasto de la Fase 2.

**Hito de salida de la Fase 1:** apagas el PC, mandas 5 enlaces y 1 PDF por Telegram desde el móvil, enciendes el PC y todo aparece sin duplicados; restauras un backup en una carpeta limpia y arranca. Entonces empieza Finance.

---

## 17. Reutilización de open source

| Categoría | Proyecto | Para qué | Licencia |
| --- | --- | --- | --- |
| **Adoptar** | Kokoro-82M | TTS | Apache-2.0 **\[V\]** |
| **Adoptar** | Syncthing (solo ficheros) | Vault y backups | MPL-2.0 **\[P\]** |
| **Adoptar con cautela** | SQLite FTS5 + sqlite-vec (versión 0.1.x **\[V\]**) | Búsqueda léxica y vectorial | — |
| **Integrar** | OpenReader | Reader de transición | MIT **\[C\]** |
| **Integrar** | Plugins de Obsidian con Ollama (Local GPT, Large Language Models, Semantic Backlinks) | Etapa A del portátil | MIT **\[V\]** |
| **Integrar** | wger (catálogo de ejercicios) | Fitness | AGPL-3.0 **\[V\]**; revisar la licencia de los datos |
| **Adaptar** | harness-wiki | Convenciones del vault | MIT **\[V\]** |
| **Inspiración** | second-brain, local-brain, dync, Spliit, Savr, Yapit, Actual Budget | Patrones de búsqueda híbrida, protocolo de sync, reparto de gastos, extracción | MIT / GPL / AGPL según el caso |
| **Evaluar en vez de construir** | Ghostfolio (cripto), paperless-ngx (documentos), Actual Budget (presupuesto) | Crypto, File Manager, Finance personal | Sin verificar |
| **Descartar** | Qdrant, RxDB, PowerSync, ElectricSQL, WhatsApp Cloud API, Obsidian Sync, Expo | — | — |
| **Sin evaluar** | PocketReader, paperreader | — | — |

---

## Fuentes

**Repositorios y documentación de proyectos**

- harness-wiki: https://github.com/javierpa95/harness-wiki · second-brain: https://github.com/mshtawythug/second-brain · local-brain: https://glama.ai/mcp/servers/ksohos333/local-brain
- OpenReader: https://github.com/richardr1126/openreader (v5.4.0: https://github.com/richardr1126/openreader/releases/tag/v5.4.0) · Yapit: https://github.com/yapit-tts/yapit · Savr: https://github.com/jonocodes/savr
- dync: https://github.com/anfen/dync · Obsidian LiveSync: https://github.com/vrtmrz/obsidian-livesync/releases · Spliit: https://github.com/spliit-app/spliit
- Piper archivado: https://github.com/rhasspy/piper · continuación GPL: https://github.com/OHF-Voice/piper1-gpl · Kokoro (voces): https://replicate.com/alphanumericuser/kokoro-82m
- Plugins de Obsidian: https://community.obsidian.md/plugins/local-gpt · https://community.obsidian.md/plugins/large-language-models · https://community.obsidian.md/plugins/semantic-backlinks

**Plataformas y servicios**

- Telegram Bot API: https://core.telegram.org/bots/api · FAQ de bots: https://core.telegram.org/bots/faq.md · límites de archivos: https://grammy.dev/guide/files · sonda larga y webhook: https://telegram-bot-sdk.com/docs/guides/webhook-updates
- Cifrado de Telegram (terceros): https://www.kaspersky.com/blog/telegram-privacy-security/38444/ · https://www.eset.com/blog/en/home-topics/privacy-and-identity-protection/telegram-privacy-explained
- WhatsApp: https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing.md · cambio de oct-2026 (terceros): https://blog.omnichat.ai/whatsapp-business-api-pricing-updates/ · https://www.unipile.com/whatsapp-business-api-pricing/
- Syncthing: https://docs.syncthing.net/v0.11.7/users/faq · https://aicybr.com/blog/syncthing-self-hosting-guide · https://forum.syncthing.net/t/sync-conflicts/14400 · app Android: https://itsfoss.com/news/syncthing-android-app-no-more/
- Tailscale: https://tailscale.com/pricing/ · RxDB premium: https://rxdb.info/premium/ · PowerSync: https://powersync.com/legal
- Android, audio y PWA: https://developer.chrome.com/docs/capabilities/web-apis/web-share-target · https://developer.android.com/about/versions/17/changes/bg-audio · https://github.com/w3c/mediasession/issues/232 · https://github.com/finitelyart/player
- Google AI Studio (terceros): https://apidog.com/blog/gemini-api-free-tier/ · https://www.developersdigest.tech/models/free-api/google · https://benchlm.ai/md/free-tier/google-ai-studio.md
- OpenCode Go: https://opencode.ai/docs/go/ · https://llmgateway.io/blog/devpass-vs-opencode-go-vs-zen

**Modelos**

- Comparativa de modelos para 16 GB (26-oct-2026): https://computingforgeeks.com/ollama-models-cheat-sheet/
- Qwen3.6-35B-A3B: https://artificialanalysis.ai/models/comparisons/qwen3-6-35b-a3b-vs-gpt-oss-120b · https://huggingface.co/blog/mishig/local-moores-law · https://www.labellerr.com/blog/qwen3-6-35b-a3b-open-source-ai-model/ · https://regolo.ai/gemma-4-31b-vs-qwen3-6-35b-a3b-when-to-use-which/
- Qwen3.8-27B: https://www.hardware-corner.net/qwen3-8-27b-hardware-tests/ · https://atomic.chat/blog/guides/how-to-run-qwen-3-8-locally · https://insiderllm.com/guides/qwen-models-guide/
- IA en CPU: https://itsfoss.com/testing-local-llms-without-gpu · https://localaimaster.com/blog/run-llm-cpu-only · https://insiderllm.com/pdfs/cpu-only-llms-what-actually-works.pdf · https://www.promptquorum.com/local-llms/small-local-llm-models
- LFM: https://huggingface.co/LiquidAI/LFM3-1.7B · https://www.liquid.ai/blog/lfm3 · https://docs.liquid.ai/lfm/help/faqs · https://aifoss.dev/blog/lfm2-5-liquidai-family-review-2026/
- Búsqueda vectorial: https://github.com/MakiDevelop/memory-hall · https://encore.dev/articles/pgvector-vs-qdrant
