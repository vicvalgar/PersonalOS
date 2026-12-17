# ADR 006 · Contexto preparado por tarea y escalado explícito a proveedor externo

Fecha: 2026-11-06 · Estado: aceptado · Desarrolla ADR 002

## Contexto

El vault del máster se clasifica `private` (`Q3`, cerrada el 2026-11-06). Consecuencia: Study sólo puede usar modelos locales sobre el contenido del máster. El modelo grande vive en el PC, en `C:\models`, fuera del repositorio.

Eso abre dos preguntas legítimas del usuario:

1. Si el modelo local no alcanza para una tarea concreta, ¿hay forma de redirigirla?
2. ¿Se puede afinar el modelo, o darle un contexto preparado por tarea?

La segunda pregunta mezcla tres técnicas distintas con costes y resultados muy diferentes. Conviene separarlas antes de que se conviertan en un desvío de semanas.

## Decisión

### 1 · Escalado explícito, por pedido, con payload visible

Cuando el modelo local no alcanza, el usuario puede redirigir **ese pedido** a un proveedor externo. La regla que lo hace seguro: **se aprueba el payload, no la intención.** Lo que viaja es el prompt ya armado, con el contexto adentro, así que la vista previa muestra el texto exacto que sale.

Tres modos, de menor a mayor exposición:

| Modo | Qué se envía | Uso |
| --- | --- | --- |
| `solo_pregunta` | La pregunta, sin contexto del vault | **Default.** Muchas veces alcanza y no filtra nada |
| `fragmentos_marcados` | La pregunta más los fragmentos que el usuario seleccione | Cuando hace falta razonar sobre un pasaje concreto |
| `payload_completo` | Todo el contexto armado | Último recurso, con confirmación adicional |

Guardarraíles:

1. **Nunca persistente.** Se habilita por pedido. No existe un interruptor global que anule la clasificación.
2. **Registro obligatorio** en `tool_call_log`: clasificación original, clasificación anulada, modo usado, hash del payload, proveedor, tokens y coste.
3. **La respuesta se marca** como generada por proveedor externo. Nunca se presenta como si fuera local.
4. **Contador visible en el dashboard.** Si el escalado se vuelve diario, la señal es que el modelo local no alcanza; la respuesta es cambiar de modelo, no relajar la regla.

### 2 · Contexto preparado por tarea

Cada tipo de tarea tiene una plantilla en `prompts/<tarea>.md`, versionada en el repositorio. Cinco secciones obligatorias:

1. **Rol y objetivo** — qué es esta tarea y qué no es.
2. **Contrato de contexto** — qué recibe y qué no debe recibir nunca.
3. **Formato de salida** — estructura exacta.
4. **Política de cita** — ver §2.bis. La referencia es obligatoria siempre; la literalidad varía.
5. **Regla de ignorancia** — cuando no hay fuente: decir «no lo sé», nunca improvisar (regla dura 6). **Una negativa no lleva cita obligatoria** (corregido el 2026-11-06). Se invita a indicar dónde se buscó, pero no se exige: exigir una referencia para aprobar una prueba cuyo propósito es detectar invención crea el incentivo que produce referencias falsas. Formulación para las plantillas: «Si la respuesta no está en el contexto, dilo exactamente así: NO ESTA EN EL CONTEXTO. Puedes indicar qué fuente revisaste, pero no inventes una referencia para cumplir el formato.»

Plantillas previstas: `explicar_mas_facil`, `resumir_asignatura`, `generar_test`, `clasificar_nota`, `brief_proyecto`, `revisar_gasto`.

Esto es donde las reglas duras dejan de ser una promesa en un documento y pasan a ser texto que el modelo efectivamente lee. Es la pieza de mayor impacto del sistema por unidad de esfuerzo.

### 2.bis · Política de cita: la referencia es el invariante, no la literalidad

Aclaración del usuario (2026-11-06): los modelos citan y parafrasean, y **cuál corresponde depende del tipo de fuente**. En artículos y papers sirven las dos cosas; en apuntes depende del contenido.

Eso obliga a separar dos cosas que la regla dura 5 junta:

| | Qué es | ¿Varía por tarea? |
| --- | --- | --- |
| **Referencia** | `vault:ruta/archivo.md#Encabezado`, o documento + página si viene de PDF | **Nunca. Obligatoria siempre** |
| **Cita literal** | El texto copiado entre comillas | Sí, según tipo de fuente y pedido |

**El invariante es la referencia.** Una paráfrasis con referencia es verificable; una paráfrasis sin referencia es una alucinación con buena prosa. Lo que la regla dura 5 protege no es la literalidad: es que el usuario pueda ir a comprobar.

Tres modos, declarados por plantilla:

| Modo | Cuándo | Salida |
| --- | --- | --- |
| `literal` | Definiciones, fórmulas, datos, texto normativo | Cita exacta + referencia |
| `parafrasis` | Relato de clase, contexto, ideas propias | Explicación con palabras propias + referencia |
| `ambas` | Papers y artículos | Cita de la frase clave + explicación + referencia |

Default por tipo de fuente, usando el campo `tipo:` que ya existe en el frontmatter (`04_VAULT_OBSIDIAN.md` §5):

- `tipo: bibliografia` → `ambas`.
- `tipo: apunte` → `literal`.
- Sin frontmatter → hereda la política de su carpeta, igual que la clasificación (ADR 005).

`explicar_mas_facil` no es un modo global: es la plantilla que cambia explícitamente a `parafrasis` manteniendo la referencia. Que exista como plantilla separada es justamente la prueba de que la paráfrasis es un pedido, no un default.

**Consecuencia para la verificación**: "¿el modelo cita o parafrasea?" es la pregunta equivocada. Lo medible es si **respeta la política que se le dio** y si **la referencia que emite contiene de verdad la afirmación**. Ver ADR 004.

### 3 · Armado de contexto por tarea

Para cada tarea se declara **qué entra en la ventana**. No es un detalle de implementación: es lo que determina la calidad percibida.

Ejemplo: `explicar_mas_facil` no usa los k fragmentos más similares; usa el fragmento que el usuario está leyendo más el contexto de su encabezado. Es una estrategia distinta y sin plantilla no se puede expresar.

**Requisito obligatorio (medido en M1c, 2026-11-06): todo fragmento inyectado en el contexto va etiquetado con su fuente.**

```
[FUENTE: master:Asignaturas/<asignatura>/<archivo>.md#<Encabezado>]
<texto del fragmento>
```

Sin esa etiqueta, el modelo **inventa la referencia**. No es una hipótesis: en M1c, GLM razonó literalmente «el contexto no tiene un nombre de archivo explícito, pero parece ser apuntes de clase. Debo usar una referencia razonable» — que es exactamente el fallo que el ADR 004 define. Con la etiqueta, los dos modelos citaron correctamente.

**La cita verificable es responsabilidad del armado de contexto, no del prompt.** Pedirle a un modelo que cite algo que nunca se le dio es pedirle que alucine.

**Segundo requisito: normalización de respuestas.** Cada proveedor devuelve el razonamiento en un lugar distinto — el local en `reasoning_content`, GLM dentro de `content` como bloque `thinking`. El router normaliza ambas formas antes de entregar la respuesta a un módulo. Sin eso, un módulo que lea `content` recibe razonamiento en vez de respuesta.

**Tercer requisito: presupuesto de salida.** Los modelos de razonamiento gastan tokens pensando antes de responder. Con `max_tokens: 1500` el modelo local devolvió `content` **vacío** sin ningún error. Para el modelo local, `max_tokens` ≥ 2.500.

### 4 · Fine-tuning descartado por ahora

No se afina el modelo. Motivos, en orden de peso:

- **El fine-tuning enseña forma, no hechos.** Sirve para estilo y formato; para hechos hace falta recuperación, que es lo que ya hacen Knowledge y Study.
- **Requiere un dataset curado** de cientos o miles de ejemplos que no existe.
- **No entra en 16 GB de VRAM.** Un MoE de 35B con QLoRA no es realista; se terminaría afinando un modelo chico, que es el que no necesitaba ayuda.
- **Cada tuneo es un artefacto más** que versionar, evaluar y rehacer con cada versión del modelo base.
- **Degrada en silencio** por olvido catastrófico: mejora en la tarea afinada y empeora en todo lo demás.

**Única excepción admitida, y no antes de F5**: un modelo chico (1–3B) afinado para un trabajo angosto —clasificar notas o enrutar consultas—, entrenado con las correcciones que el usuario ya hizo al sistema. Barato, rápido y no compite con el modelo grande.

### 5 · Selección de modelo por tarea

El router elige modelo por tarea, no por preferencia global:

- **Modelo chico**: clasificación, enrutado, extracción de metadatos.
- **Modelo grande**: razonamiento sobre apuntes, explicaciones, generación de tests.

Los modelos son artefactos descargables, no código: viven fuera del repositorio, en una ruta configurable (`VICTORIA_MODELS_DIR`), y el `.gitignore` los cubre.

## Alternativas consideradas

- **Afinar el modelo con los apuntes del máster.** Descartada por los cinco motivos de arriba. Es el camino más caro y el que peor resuelve el problema real, que es de recuperación.
- **Permitir un interruptor global que anule la clasificación.** Descartada: convierte el guard del ADR 002 en decoración. El escalado es por pedido.
- **Enviar siempre el payload completo al escalar.** Descartada: expone más de lo necesario en el caso más frecuente. El modo `solo_pregunta` resuelve la mayoría de los casos sin filtrar nada.
- **Sin plantillas, prompts escritos al vuelo en el código.** Descartada: hace imposible versionar, comparar y evaluar la calidad.
- **Elegir un solo modelo para todo.** Descartada: derrocha VRAM en tareas triviales y compite por ella con las que importan.

## Consecuencias

**A favor**

- El modelo local se usa para lo que sirve, y el escalado es una decisión consciente, visible y contada.
- Las plantillas son el punto donde las reglas duras se vuelven ejecutables.
- Se evita el desvío de semanas que sería un fine-tuning sin dataset ni VRAM.
- El armado de contexto por tarea queda expresable y comparable.

**En contra**

- Cada tarea nueva necesita su plantilla y su estrategia de contexto. Es trabajo real, y es el trabajo que da calidad.
- El escalado añade una ruta de código que hay que probar con el mismo rigor que el guard: un escalado mal implementado es una fuga.
- El contador de escalados es una métrica que hay que mirar, no sólo registrar.
