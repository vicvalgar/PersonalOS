# VictorIA · M1b — Contexto de 262k y comparación con Mistral

Fecha: 2026-11-06 · Complementa `M1-modelo-local.md`

## 1. Contexto de 262.144 tokens en el servidor real

M1 midió con `llama-bench`, que carga el modelo de forma distinta al servidor. Este
experimento arranca `llama-server` con la configuración real de
`C:/models/start-qwen.bat` y mide el estado cargado.

**Flags**: `-c 262144 -fa on --jinja -ctk q8_0 -ctv q8_0 --n-cpu-moe 24 -np 1 --port 8081`

| Métrica | Valor |
| --- | --- |
| Tiempo hasta `{"status":"ok"}` | 8 s |
| VRAM en reposo, cargado | **15.231 MiB** de 16.311 |
| Margen de VRAM | **~1.080 MiB (1,05 GiB)** |
| VRAM pico durante la tanda | **15.333 MiB** |
| Margen mínimo de VRAM | **978 MiB** |
| RAM libre tras cargar | 10,84 GiB |
| RAM libre mínima durante la tanda | 8,38 GiB |
| `n_slots` / `n_ctx_slot` | 1 / **262.144** (contexto completo asignado) |
| Errores en el log | ninguno |

### Lectura

**Funciona, y el usuario tiene razón.** El contexto completo de 262.144 tokens se
asigna de verdad (`n_ctx_slot = 262144`) y el servidor responde.

**Pero el margen de VRAM es de ~1 GiB.** No es un riesgo teórico: es el espacio
que ocupa cualquier otra aplicación con aceleración por hardware. Un navegador
con vídeo, una pestaña con WebGL o una actualización de driver pueden consumirlo.

**La RAM no es el problema con esta configuración.** 8,38 GiB libres en el peor
momento, muy lejos de los 0,36 GiB que reportó M1. La diferencia no es un error de
ninguna de las dos mediciones: `llama-bench` carga y toca el modelo completo,
mientras que `llama-server` lo mapea con `mmap` y lo pagina a medida que lo usa.
Son dos formas distintas de cargar, y el servidor es más amable con la RAM.

**Corrección a M1 §7**: la estimación de KV cache a 262k era de ~10,6 GiB. El
incremento real de VRAM respecto a la configuración de M1 fue de +2.660 MiB, y el
resto vive en RAM mapeada. La estimación era pesimista porque asumía asignación
completa en VRAM.

### Recomendación, no bloqueo

Mantener `-c 262144` es defendible: el usuario lo usa para procesar mucho
material en modo estudio y confirma que funciona. Dos precauciones que no cuestan
nada:

1. **Cerrar el navegador** antes de una sesión de contexto largo. Es el
   consumidor de VRAM más probable.
2. **Vigilar el margen**: si en algún momento `nvidia-smi` muestra menos de
   ~500 MiB libres con el servidor cargado, la siguiente asignación falla.

### Nota sobre el modelo: es de razonamiento

La prueba de completación con `max_tokens: 8` devolvió `finish_reason: "length"`
con `content: ""` y todo el presupuesto gastado en `reasoning_content`. Es un
modelo con razonamiento explícito: **los tokens de pensamiento consumen
presupuesto antes de producir respuesta.** Consecuencias para el diseño:

- `max_tokens` tiene que ser generoso o la respuesta sale vacía.
- El coste real por respuesta es mayor que el de la respuesta visible.
- Para tareas de extracción simple (clasificar una nota, enrutar una consulta) es
  el modelo equivocado: gasta razonamiento en algo que no lo necesita. Refuerza
  la decisión del ADR 006 §5 de usar un modelo chico para esas tareas.

---

## 2. Comparación con Mistral

Tres llamadas reales con `endpoint` por defecto de Mistral (UE). Prompt de
~3.700 tokens construido con `docs/AUDITORIA_AGENTE.md` (contenido público del
proyecto, nunca del vault). `max_tokens: 700`.

| Modelo | Latencia | Tokens de prompt | Tokens generados | Estado |
| --- | --- | --- | --- | --- |
| `mistral-large-latest` | 7,50 s | 3.644 | 700 | OK |
| `zai-glm-5-3-flash` | 4,96 s | 3.606 | 700 | OK |
| `deepseek-v4-1-flash-1017` | **2,05 s** | 3.715 | 523 | OK |

Los tres responden con la clave actual. Ninguno requiere configuración adicional.

### Coste

Sólo hay un precio verificado en las fuentes consultadas:

| Modelo | Entrada | Salida | Coste por llamada de ~3,7k in / 700 out |
| --- | --- | --- | --- |
| `zai-glm-5-3-flash` | 0,15 $/M | 0,50 $/M | **~0,00089 $** |
| `mistral-large-latest` | sin verificar | sin verificar | pendiente |
| `deepseek-v4-1-flash-1017` | sin verificar | sin verificar | pendiente |

**Lectura**: a precio de GLM 5.3 Flash, una sesión de estudio de diez consultas
cuesta **menos de un céntimo de dólar**. El coste no es un factor de decisión en
este proyecto; la privacidad y la calidad sí.

### Comparación con el modelo local

| | Local (Qwen3.6-35B-A3B) | Mistral (DeepSeek V4.1 Flash) |
| --- | --- | --- |
| TTFT con 3,7k de prompt | **~8,8 s** | **2,05 s** (total, incluida generación) |
| Velocidad de generación | ~40 tok/s | no medida por token |
| Consumo de VRAM | 15.333 MiB | 0 |
| Consumo de RAM | ~10 GiB | 0 |
| Coste | 0 | ~0,001 $ por llamada |
| Privacidad | total | procesador europeo |

El modelo externo es **más de cuatro veces más rápido al primer token** y no
consume recursos locales. Esa es la ventaja real, y es grande.

### Detalle de implementación

`zai-glm-5-3-flash` devolvió el contenido como bloque de tipo `thinking`, no como
texto plano. El parseo de respuestas tiene que contemplar bloques estructurados y
no asumir `content` como cadena. Aplica también al modelo local, que devuelve
`reasoning_content`.

---

## 3. La tensión que queda abierta

El usuario decidió que **Study use Mistral** (D8). Pero el vault del máster está
clasificado `private` (Q3), y el ADR 002 dice que `private` nunca sale de los
dispositivos del usuario.

Con las dos decisiones juntas, Study sobre el máster **no puede usar Mistral**:
el router lo bloquearía. Hay tres salidas y ninguna es obvia:

1. **Reclasificar el vault del máster a `internal`.** Permite Mistral con
   `endpoint: eu`. Es la vía que hace operativa la decisión D8, y el precio es que
   el contenido de estudio deja de ser estrictamente local.
2. **Mantener `private` y usar escalado explícito** por consulta (ADR 006). Cumple
   la regla, pero convierte cada pregunta de estudio en un diálogo de aprobación.
3. **Mantener `private` y usar sólo el modelo local** para el máster. Contradice
   D8, pero es lo más coherente con la regla dura 1.

Queda registrada como **Q14**. No se resuelve en este documento.

---

## 4. Qué falta medir

- Precio y calidad de `mistral-large-latest` y `deepseek-v4-1-flash-1017` para
  tareas de estudio reales (citas literales, no resúmenes).
- Si alguno de los tres **cita** en vez de parafrasear. Es el criterio de la regla
  dura 5 y no se midió: la prueba fue un resumen, no una pregunta con cita.
- ~~Velocidad del modelo local con `--n-cpu-moe` reducido (Q13).~~ Medido en §5.
- Modelo chico del PC (Q11) y modelos del T490 (L1).

---

## 5. Medición Q13: `--n-cpu-moe` con `-c 262144` y escritorio activo

Fecha: 2026-11-26 · RTX 5060 Ti (`16.311 MiB`), línea base de escritorio `2.378 MiB` en uso.
Flags de producción (`C:/models/start-qwen.bat`): `-c 262144 -fa on --jinja -ctk q8_0 -ctv q8_0 -np 1 --presence-penalty 1.5`, prompt de `492` tokens y salida de `120–160` tokens.

| `--n-cpu-moe` | VRAM libre (rep. / tras req.) | Prefill (tok/s) | Gen (tok/s) | Tiempo total | Lectura |
| --- | --- | --- | --- | --- | --- |
| `22` | `30 / 51 MiB` | 24,62 | 17,44 (160 tok) | 29,11 s | Desborda a RAM compartida WDDM (-29 % gen) |
| `24` (tanda 1) | `35 / 311 MiB` | 23,54 | 24,43 (160 tok) | 27,43 s | Al límite físico de VRAM con escritorio abierto |
| `24` (tanda 2) | `299 / 287 MiB` | 25,20 | 7,39 (120 tok) | 35,64 s | Paginación WDDM al oscilar la VRAM del escritorio |
| `25` | `488 / 409 MiB` | **33,90** | **21,00** (120 tok) | **20,19 s** | Colchón estable sin paginar |
| `26` | `398 / 234 MiB` | 35,51 | 13,03 (120 tok) | 23,00 s | Más capas MoE en CPU penalizan generación |

**Conclusión:** con `-c 262144` no hay margen para bajar de `24` a `18–20` (la suposición de `M1` venía de `llama-bench` sin los `262k` de contexto). Mantener `24` exige cerrar aplicaciones con GPU antes de cargar; usar `25` aporta margen estable cuando el escritorio está abierto.
