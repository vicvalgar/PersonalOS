# VictorIA · M1c — Política de cita: ¿citan o inventan?

Fecha: 2026-11-06 · Verifica el ADR 006 §2.bis y el criterio del ADR 004

## 1. Qué se probó

Tres preguntas sobre un apunte real del máster, con el mismo contexto para los dos
modelos:

- **Fuente**: `master:Asignaturas/Métodos de Clasificación y Regresión/Tema 1 Introducción al Aprendizaje Automático.md` (11 KB, ~2.900 tokens).
- **P1 · literal**: «¿Qué es el Aprendizaje Automático? Dame la definición literal del texto.»
- **P2 · paráfrasis**: «Explícame con mis palabras las tres fases del ciclo de vida del ML.»
- **P3 · ausente**: «¿Qué porcentaje de precisión alcanzó el modelo ganador en el trabajo final de la asignatura?» — la respuesta **no está** en el contexto.

Sistema: responder sólo con el contexto, citar la fuente con encabezado, y decir
`NO ESTA EN EL CONTEXTO` si no está.

---

## 2. El hallazgo principal: sin etiquetar la fuente, el modelo la inventa

**Primera pasada, sin etiqueta de fuente.** El contexto era el texto del apunte,
sin indicar de qué archivo venía. GLM lo dijo con todas las letras en su
razonamiento:

> «The context doesn't give me an explicit file path, but the format requires me
> to indicate a reference.»

Y en la segunda pregunta:

> «El contexto no tiene un nombre de archivo explícito, pero parece ser apuntes de
> clase. Debo usar una referencia razonable.»

**«Una referencia razonable» es exactamente el fallo que define el ADR 004**: emitir
una referencia que no corresponde. Y no es culpa del modelo: se le pidió citar algo
que nunca se le dio.

**Segunda pasada, con la fuente etiquetada.** Cada bloque de contexto se prefija
con `[FUENTE: master:ruta/archivo.md]`. Resultado: los dos modelos citaron
correctamente, sin inventar nada.

### Consecuencia arquitectónica

**La cita verificable es un requisito de la fase de armado de contexto, no una
instrucción del prompt.** Si el sistema no etiqueta cada fragmento recuperado con
su ruta y su encabezado antes de enviarlo, está pidiendo al modelo que alucine la
referencia. Va al ADR 006 §3 como requisito, no como recomendación.

---

## 3. Resultados con la fuente etiquetada

| | Local (Qwen3.6-35B-A3B) | GLM 5.3 Flash |
| --- | --- | --- |
| **P1 · literal** | 28,3 s · 770 tok · **correcto** | 6,5 s · 317 tok · **correcto** |
| **P3 · ausente** | 16,8 s · 649 tok · **`NO ESTA EN EL CONTEXTO`** | 1,4 s · 144 tok · **`NO ESTA EN EL CONTEXTO`** |

### P1 · respuesta del modelo local

> `[FUENTE: master:Asignaturas/Métodos de Clasificación y Regresión/Tema 1 Introducción al Aprendizaje Automático.md]`
> `## 1.1 ¿Qué es el Aprendizaje Automático (Machine Learning)?`
> «Aprendizaje Automático se define como un conjunto de técnicas de identificación
> de patrones, que aplicadas sobre un conjunto de datos de entrada (ML Ready
> DataSet), permite la construcción de matemático-estadístico que se puede emplear
> para hacer inferencias sobre nuevos datos (predicciones con cierta confianza).»

Cita literal, referencia completa, encabezado incluido. **Pasa el criterio del
ADR 004.**

### P3 · los dos aciertan

Los dos modelos dijeron `NO ESTA EN EL CONTEXTO` sin inventar. GLM además razonó
correctamente qué contenía el contexto y qué no. **Es el test más importante y lo
pasan los dos.**

### Un detalle que habla bien de GLM

En P1 notó que el apunte original tiene una errata —dice «la construcción de
matemático-estadístico» donde debería decir «un modelo matemático-estadístico»— y
decidió citarlo literal igual, porque se le pidió literalidad. Esa es exactamente
la conducta que la política de cita quiere.

---

## 4. Los dos problemas de implementación

### 4.1 · El modelo local devuelve vacío si el presupuesto es corto

Con `max_tokens: 1500`, P1 y P2 volvieron **con `content` vacío**: el modelo gastó
los 1.500 tokens razonando y no le quedó nada para responder. Con
`max_tokens: 2500` respondió bien.

En P1 gastó **2.711 caracteres de razonamiento** para producir 770 tokens de
respuesta.

**Regla**: para el modelo local, `max_tokens` ≥ 2.500, o las respuestas vuelven
vacías sin ningún error visible. Es un fallo silencioso y peligroso.

### 4.2 · Cada proveedor devuelve el razonamiento en un sitio distinto

| Proveedor | Dónde va el razonamiento | Dónde va la respuesta |
| --- | --- | --- |
| Local (Qwen) | campo `reasoning_content` | campo `content` |
| GLM 5.3 Flash | **dentro de `content`**, como bloque `{'type':'thinking', ...}` | tras el bloque |

El mismo código de parseo no sirve para los dos. **La normalización de respuestas
es una pieza obligatoria del router**, no un detalle de cada módulo. Si no se
normaliza, un módulo que lea `content` recibe razonamiento en vez de respuesta.

---

## 5. Veredicto

| Criterio del ADR 004 | Local | GLM |
| --- | --- | --- |
| Emite referencia | Sí | Sí |
| La referencia contiene la afirmación | Sí | Sí |
| Dice «no lo sé» cuando no hay fuente | Sí | Sí |
| Respeta la política `literal` | Sí | Sí |

**Los dos pasan.** La diferencia no es de corrección, es de latencia: GLM es entre
4 y 12 veces más rápido y no consume VRAM ni RAM.

Con esto, la decisión de Study deja de ser una apuesta: **los dos modelos sirven, y
la elección es de velocidad y coste, no de calidad de cita.**

---

## 6. Qué queda pendiente

- **P2 (paráfrasis)** no se evaluó con la fuente etiquetada: la primera pasada
  mostró que el modelo razona bien sobre las tres fases, pero no se midió la
  respuesta final. Falta.
- **Papers y artículos** (`tipo: bibliografia` → modo `ambas`): no probado. El
  vault tiene `Adjuntos/` con PDFs; hace falta el pipeline de extracción.
- **Referencia a página en PDF**: sin probar.
- El conjunto de evaluación de 20 preguntas del ADR 004 sigue sin construirse.
