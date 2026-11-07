# VictorIA · S1 — Open Notebook o módulo nativo

Fecha: 2026-11-06 · Decisión: **S-A (módulo nativo)**

## 1. Qué había que decidir

De `02_ADENDA_v2.md` §C:

| Opción | Cómo |
| --- | --- |
| **S-A** · Módulo nativo | Sobre el RAG de Knowledge (FTS5 + sqlite-vec), vista «cuaderno» |
| **S-B** · Integrar Open Notebook | Servicio aparte con Docker y SurrealDB, consumido por API REST |
| **S-C** · Híbrida | Open Notebook como prototipo para aprender, después módulo nativo |

La adenda recomendaba S-C con un experimento de 1–2 días. Criterios: calidad de las
citas, VRAM, esfuerzo de mantenimiento y coherencia con la auditoría.

## 2. Lo verificado

`lfnovo/open-notebook`, revisado en el repositorio, no en terceros:

| Hecho | Fuente |
| --- | --- |
| **MIT** | `LICENSE` en la raíz; el README lo declara |
| **Exige Docker Desktop** como prerrequisito | README, «Prerequisites» |
| **Dos servicios**: `surrealdb` + `open_notebook` | README, paso 1 |
| Stack: Python, FastAPI, Next.js, React, **SurrealDB**, LangChain | README, «Built With» |
| Puertos 8502 (UI) y 5055 (API) | README, paso 2 |
| **Sin contraseña por defecto** | README lo advierte explícitamente |
| Soporta Ollama y Mistral | matriz de proveedores |
| Necesita un modelo de **embeddings** aparte del de lenguaje | README, paso 4 |

## 3. Por qué S-B queda descartada

No por gusto. Por cuatro restricciones duras del proyecto, cada una suficiente:

**1 · Exige Docker.** La regla de portabilidad de la auditoría (§3.4) y `00` §9 dicen
explícitamente «sin dependencia de Docker en el núcleo». Open Notebook no funciona sin
él: no hay instalación nativa en Windows que no pase por contenedores.

**2 · Exige SurrealDB.** Rompe «solo SQLite» y crea un **segundo modelo de datos** para
el mismo conocimiento. El ADR 001 dice que el markdown es la fuente de verdad y que los
índices son derivados y reconstruibles. Con SurrealDB habría dos índices que pueden
discrepar, y ninguna regla que diga cuál gana.

**3 · No entra en la VRAM.** Es la restricción medida, no estimada. M1b midió **978 MiB
de margen** con el modelo de 35B cargado. Open Notebook necesita además un modelo de
embeddings, SurrealDB, Next.js y un worker de fondo. En 16 GB de VRAM y 31 GiB de RAM,
junto al modelo grande, no cabe.

**4 · Sus citas son básicas.** La adenda ya lo marcaba `[C]` y el README lo confirma:
«Answers cite the sources, notes and insights they used». Eso es citar el documento, no
el pasaje. Y M1c demostró que lo que hace funcionar una cita verificable es **etiquetar
la fuente en el contexto** y **comprobar que el pasaje contiene la afirmación**. Eso es
ingeniería nuestra, no una función que se herede.

## 4. Por qué S-C tampoco

La premisa de S-C es «prototipar con Open Notebook para aprender qué importa».

**Ya lo sabemos.** M1c lo midió: la cita funciona cuando el contexto va etiquetado con
`[FUENTE: ruta#Encabezado]`, cuando la plantilla exige la referencia, y cuando el
evaluador comprueba el pasaje. Eso está en `docs/adr/006` §3 y en `docs/eval/`.

Prototipar otro producto para re-descubrir eso cuesta 1–2 días, instala Docker en su
máquina y no aporta nada que no esté ya escrito y medido.

## 5. Lo que sí se pierde

Honestidad sobre el coste de la decisión. Open Notebook tiene cosas que no vamos a
tener:

- **Podcasts multi-locutor** con perfiles de voz. Es su función estrella.
- **20+ proveedores** ya integrados, con UI de configuración.
- **Ingestión multimodal** de vídeo y audio.
- **API REST documentada** desde el primer día.

Nada de eso está en el alcance de Study. Los podcasts son F6+ (Reader + TTS con Kokoro),
y cuando llegue ese momento se puede reconsiderar **como servicio aislado**, igual que
TradingAgents: proceso aparte, sin entrar en el núcleo.

## 6. La decisión

**S-A · módulo nativo**, sobre el RAG de Knowledge.

Argumentos a favor, más allá de que S-B esté descartada:

1. **Un solo motor de datos.** FTS5 + `sqlite-vec` en el mismo SQLite que el resto.
2. **Citas propias.** Controlamos el etiquetado de fuente, que es lo que M1c demostró
   que importa.
3. **El conjunto de evaluación ya existe.** `docs/eval/recuperacion.jsonl` mide
   exactamente lo que Study necesita. Un módulo nativo se enchufa directo; Open
   Notebook necesitaría un puente.
4. **Funciona con el modelo apagado.** FTS5 responde sin LLM (regla dura 7).
5. **Cabe en la máquina.** Sin SurrealDB ni Next.js ni worker extra.

## 7. Qué queda por hacer en F2

- Ingestión de PDF/EPUB/diapositivas con extracción de encabezados y páginas.
- Troceado por encabezado, no por caracteres: la cita necesita un ancla.
- `sqlite-vec` para la búsqueda semántica, con FTS5 como respaldo léxico.
- Vista «cuaderno» por asignatura.
- Las plantillas `explicar_mas_facil`, `resumir_asignatura`, `generar_test` de
  `prompts/`.
- Ampliar el conjunto de evaluación a 40–50 casos cuando haya más asignaturas.

## 8. Nota sobre el método

**No ejecuté Open Notebook.** Esta decisión se cierra por eliminación sobre hechos
documentados del repositorio y sobre mediciones propias de M1b y M1c, no por un
experimento de 1–2 días como pedía la adenda.

Es una desviación consciente, y el criterio para revisarla es concreto: **si alguna de
las cuatro restricciones deja de aplicar**, la decisión se reabre. Por ejemplo, una
máquina con 24 GB de VRAM y ganas de podcasts. Hoy ninguna aplica.
