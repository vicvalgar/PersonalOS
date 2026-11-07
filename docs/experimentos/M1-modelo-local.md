# VictorIA · M1 — Modelo local del PC

*6 de noviembre de 2026 · Experimento M1 (mitad de rendimiento). F0b.*

Este informe mide **cuánto rinde** el modelo local del PC: velocidad de prefill,
velocidad de generación, memoria y el punto de operación real. **No** mide
calidad. La mitad de calidad de M1 (comparación a ciegas contra Qwen3.8-27B y
Gemma 4 26B-A4B en 15–20 tareas) sigue pendiente, según la definición de M1 en
`06_ROADMAP_Y_BACKLOG.md` y `auditoria/VictorIA_Auditoria_consolidada_2026-11-03.md` §15.

Responde parcialmente a **Q11** de `docs/DECISIONES_ABIERTAS.md` («¿qué modelo
concreto sirve `local-pc` y cuál `local-laptop`?»): la mitad `local-pc` queda
respondida con medición; la mitad `local-laptop` no, y se deriva al experimento
**L1** («modelos del T490»), que es donde corresponde.

## Cómo leer este documento

- **[M]** medido en esta sesión, con el comando exacto y el JSON de `llama-bench` detrás.
- **[I]** inferencia o extrapolación mía a partir de lo medido. No verificado.
- **[R]** recomendación.
- **[P]** pendiente: hay que medirlo y todavía no está.

---

## 1. Montaje

### Hardware

| Componente | Valor | Etiqueta |
| --- | --- | --- |
| GPU | NVIDIA GeForce RTX 5060 Ti, 16.311 MiB (15,93 GiB) de VRAM | [M] |
| VRAM libre al empezar | 16.283 MiB según `ggml_cuda_init`; 1.995 MiB ya ocupados por el escritorio | [M] |
| CPU | AMD Ryzen 9 7900, 12 núcleos (`n_threads = 12`) | [M] |
| RAM | 33.456.672.768 B = 31,16 GiB totales | [M] |
| RAM libre al empezar | 21.592.500 KB = 20,59 GiB | [M] |

La VRAM de escritorio se midió en **1.995 MiB** al arrancar el muestreo. La
observación previa del usuario era ~2.312 MiB; el valor varía entre 1,9 y 2,3 GiB
según lo que haya abierto. Todos los picos de VRAM de este informe **incluyen**
esa línea base, así que son directamente comparables con `nvidia-smi`.

### Modelo

| Campo | Valor |
| --- | --- |
| Fichero | `C:/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf` |
| Arquitectura | `qwen35moe`, 35B.A3B (34,66 B de parámetros, 8 expertos activos de 256) |
| Cuantización | Q4_K_M (unsloth dynamic) |
| Tamaño | 22.134.528.992 B = 20,61 GiB |
| Capas | 40 (16 cabezas, 2 cabezas KV, `n_embd_head` 256) |
| Contexto de entrenamiento | 262.144 tokens |
| Reparto | 24 capas MoE en CPU (`-ncmoe 24`) |
| Peso en RAM del sistema | 12.564,33 MiB (`CPU_Mapped model buffer`) |
| Peso en VRAM | 9.447,34 MiB (`CUDA0 model buffer`) |

Este modelo es **híbrido**: sólo 10 de las 40 capas tienen atención completa con
caché KV; las otras 30 usan estado recurrente (`llama_memory_recurrent`,
`ssm_d_state = 128`). Eso explica el resultado más importante del informe: **la
caché KV crece muy despacio con el contexto** (10,62 KiB por token) y por eso la
velocidad de generación casi no se degrada al profundizar. [M]

### Software

| Campo | Valor |
| --- | --- |
| Build de llama.cpp | 10964 (`b29c606e2`) |
| Backend | CUDA |
| Binario | `C:/llama.cpp/llama-bench.exe` |
| `n_batch` / `n_ubatch` | 2048 / 512 (por defecto) |

### Flags exactos (idénticos en todas las ejecuciones)

```
-m "C:/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf" -fa on -ctk q8_0 -ctv q8_0 -ncmoe 24 -o json
```

Coinciden con `C:/models/start-qwen.bat` en todo lo que afecta al rendimiento
(`-fa on -ctk q8_0 -ctv q8_0 --n-cpu-moe 24`). La única diferencia es que el
servidor arranca con `-c 262144`; el banco de pruebas dimensiona el contexto por
test, así que **este informe no valida el contexto de 262.144** (ver §7).

### Grupos ejecutados

| Grupo | Flags de test | Estado |
| --- | --- | --- |
| G1 · base | `-p 512 -n 128 -d 0 -r 2` | [M] completado, 22 s |
| G2 · prefill | `-p 4096,16384 -n 128 -r 1` | [M] completado, 111 s |
| G3 · profundidad | `-p 512 -n 128 -d 8192,32768 -r 1` | [M] completado, 125 s |
| G4 · prefill 32k | `-p 32768 -n 128 -r 1` | [M] completado, 153 s (el «si G2 acaba rápido» del guion) |
| C1 · control | repetición de G3 con muestreo de memoria ampliado | [M] completado, 107 s |

**Ninguna ejecución falló.** Código de salida 0 en las cinco, sin OOM, sin
errores en stderr más allá de las cuatro líneas de arranque del backend CUDA.

### Muestreo de memoria

Sampler en segundo plano, cada ~2 s, durante toda la tanda:

- VRAM: `nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits`
- RAM libre: `(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory`
- En el control C1 se añadió `Win32_PerfRawData_PerfOS_Memory` (`AvailableMBytes`,
  `CommittedBytes`, `CommitLimit`) para contrastar.

170 muestras en la tanda principal. El sampler arrancó antes de G1 y se paró
después de G4.

---

## 2. Resultados

Cada fila es un test de `llama-bench`: o mide prefill (`-p`, columna «prefill») o
mide generación (`-n`, columna «generación»); nunca las dos cosas a la vez, por
eso hay guiones.

| Ejecución | Prompt tok | Gen tok | Profundidad | Prefill tok/s | Generación tok/s | Pico VRAM MiB | Mín RAM libre |
| --- | --- | --- | --- | --- | --- | --- | --- |
| G1 | 512 | — | 0 | **302,79** (±47,70) | — | 12.260 | 1,87 GiB |
| G1 | — | 128 | 0 | — | **40,47** (±2,23) | 12.260 | 1,87 GiB |
| G2 | 4.096 | — | 0 | **465,94** | — | 12.416 | 0,42 GiB |
| G2 | 16.384 | — | 0 | **456,05** | — | 12.416 | 0,42 GiB |
| G2 | — | 128 | 0 | — | **41,00** | 12.416 | 0,42 GiB |
| G3 | 512 | — | 8.192 | **431,12** | — | 12.589 | 0,36 GiB |
| G3 | — | 128 | 8.192 | — | **41,60** | 12.589 | 0,36 GiB |
| G3 | 512 | — | 32.768 | **398,90** | — | 12.589 | 0,36 GiB |
| G3 | — | 128 | 32.768 | — | **38,42** | 12.589 | 0,36 GiB |
| G4 | 32.768 | — | 0 | **469,15** | — | 12.565 | 2,09 GiB |
| G4 | — | 128 | 0 | — | **43,59** | 12.565 | 2,09 GiB |
| C1 (control) | 512 | — | 8.192 | 465,24 | — | 12.571 | 1,63 GiB |
| C1 (control) | — | 128 | 8.192 | — | 42,55 | 12.571 | 1,63 GiB |
| C1 (control) | 512 | — | 32.768 | 425,32 | — | 12.571 | 1,63 GiB |
| C1 (control) | — | 128 | 32.768 | — | 38,81 | 12.571 | 1,63 GiB |

**Sobre las dos últimas columnas.** El sampler corre cada 2 s, así que la
atribución por test individual es aproximada. Los valores de la tabla son el
pico/mínimo **del proceso `llama-bench` que contiene el test** (un proceso por
grupo), que es la cota exacta y conservadora. Valores por grupo:

| Grupo | Pico VRAM | Mín RAM libre | Mín RAM disponible (sólo C1) |
| --- | --- | --- | --- |
| G1 | 12.260 MiB | 1.963.228 KB (1,87 GiB) | — |
| G2 | 12.416 MiB | 443.716 KB (0,42 GiB) | — |
| G3 | **12.589 MiB** | **374.100 KB (0,36 GiB)** | — |
| G4 | 12.565 MiB | 2.186.700 KB (2,09 GiB) | — |
| C1 | 12.571 MiB | 1.711.548 KB (1,63 GiB) | 1.671 MB (1,63 GiB) |

**Máximo absoluto de la tanda: 12.589 MiB de VRAM** (12,29 GiB), es decir
**3.694 MiB de VRAM libre** en el peor momento. **Mínimo absoluto de RAM libre:
374.100 KB ≈ 0,36 GiB**, durante G3.

### Las dos lecturas que importan

**1. La generación es prácticamente plana.** 40,47 → 41,00 → 41,60 → 43,59 tok/s
en contexto vacío, y 41,60 / 38,42 tok/s a 8k / 32k de profundidad. Entre el
mejor y el peor caso hay un 12 %. Con 3 B de parámetros activos y los expertos
repartidos entre GPU y CPU, profundizar el contexto casi no cuesta. [M]

**2. El prefill es el cuello de botella, y es bueno.** 456–469 tok/s sostenidos,
es decir **~2,13–2,19 ms por token de prompt**. El `pp512` de 302,79 tok/s está
deprimido por el coste fijo de arranque del test (y por eso tiene ±47,70 de
desviación entre sus dos repeticiones: 269,058 y 336,513 tok/s). La tasa
marginal real es la de los prompts largos. [M]

**Reproducibilidad.** C1 repite exactamente la configuración de G3 y da 465,24 /
42,55 / 425,32 / 38,81 frente a 431,12 / 41,60 / 398,90 / 38,42. La diferencia
máxima es del 8 % en prefill y del 2 % en generación. Las cifras son estables.

### La memoria es el riesgo real, no la velocidad

El pico de VRAM (12.589 MiB) deja 3.694 MiB de margen: cómodo. El problema está
en **RAM del sistema**.

Con `-ncmoe 24`, **12.564 MiB de pesos viven en RAM** y sólo 9.447 MiB en VRAM.
Durante G3 la RAM libre bajó de 20,48 GiB a **0,36 GiB** de forma monótona y sin
recuperarse hasta que murió el proceso:

```
18:20:45  vram=1969   freeRAM=20,48 GiB   (antes de cargar)
18:21:17  vram=12309  freeRAM= 2,77 GiB
18:21:50  vram=12571  freeRAM= 0,36 GiB   (mínimo)
18:22:51  vram=1969   freeRAM=21,59 GiB   (proceso terminado)
```

Dos matices que evitan una conclusión falsa:

- **No es OOM.** `CommitLimit` era 50,1 GB y `CommittedBytes` llegó a 31,2 GB:
  había 19 GB de margen de compromiso. Windows paginó y todo terminó a la
  velocidad esperada. Nada falló.
- **`FreePhysicalMemory` es RAM libre, no RAM disponible.** En C1 medí las dos a
  la vez y coincidieron (1.671 MB disponibles frente a 1.711.548 KB libres), así
  que aquí no hay caché de standby maquillando la cifra: los 0,36 GiB son reales.
  Pero C1, con la misma configuración que G3, sólo bajó a 1,63 GiB. La diferencia
  entre 0,36 y 1,63 GiB es lo que otras aplicaciones tenían abierto en cada
  momento, no el benchmark.

**Conclusión de memoria:** el setup funciona, pero **no deja margen para tener el
navegador abierto con 40 pestañas mientras el modelo está cargado**. Con el modelo
en VRAM y 12,5 GiB de pesos en RAM, quedan ~1,5–2 GiB libres en el mejor caso. [M]

---

## 3. El punto de operación

**El umbral que defiendo: el tiempo hasta el primer token por debajo de 10
segundos.** No la velocidad de generación, que nunca es el problema.

Con la tasa marginal de prefill medida (~465 tok/s), 10 s de TTFT equivalen a
**~4.650 tokens de prompt**. Ese es el techo de lo interactivo:

| Tamaño de prompt | TTFT | Sensación |
| --- | --- | --- |
| 512 tok | 1,7 s | Instantáneo |
| 2.000 tok | ~4,3 s | Ágil |
| **4.000 tok** | **8,8 s** | **Aceptable: esperas una vez y empieza a escribir rápido** |
| 8.000 tok | ~17 s | Tolerable si sabes que viene |
| 16.000 tok | 35,9 s | Ya no es conversación |
| 32.768 tok | 69,9 s | Sólo por lotes |

**Formulación defendible:**

> La generación se mantiene por encima de **38 tok/s hasta 32.768 tokens de
> contexto**, el máximo probado. El uso interactivo es agradable hasta **~4.000
> tokens de prompt** (TTFT < 10 s) y deja de serlo por encima de **~8.000**
> (TTFT > 15 s).

Para RAG esto es una buena noticia y una mala noticia. La buena: 4.000 tokens de
fragmentos recuperados más la pregunta entran en el rango cómodo, y una vez
arranca la respuesta va a 40 tok/s, que se lee más rápido de lo que se genera.
La mala: **no se puede tirar de 16k o 32k de contexto en un chat interactivo**.
Eso es territorio de trabajo por lotes: resúmenes, indexación, agentes que
trabajan solos mientras haces otra cosa.

Detalle útil para conversaciones largas: el prefill de un turno de seguimiento
**no** reprocesa todo el contexto. Un prompt de 512 tokens con la caché ya a
32.768 de profundidad se procesa a 398,90 tok/s, o sea **1,28 s**. Lo caro es el
primer turno, no los siguientes.

---

## 4. Tiempo hasta el primer token

Derivado del prefill medido en contexto vacío (§2). TTFT ≈ tokens de prompt ÷
tok/s de prefill. No incluye el arranque del servidor ni la carga del modelo
(~10 s, una sola vez).

| Prompt | Prefill medido | TTFT estimado |
| --- | --- | --- |
| 4.096 tok | 465,94 tok/s | **8,8 s** |
| 16.384 tok | 456,05 tok/s | **35,9 s** |
| 32.768 tok | 469,15 tok/s | **69,9 s** |

Cota pesimista, usando el peor prefill observado (398,90 tok/s, medido con la
caché ya a 32.768 de profundidad): 10,3 s / 41,1 s / 82,2 s. El rango realista
está entre ambas filas.

Regla de bolsillo [I]: **TTFT ≈ tokens de prompt ÷ 450**, en segundos. Para
estimar rápido: 1.000 tokens ≈ 2,2 s.

---

## 5. Comparación con Mistral — pendiente

**No se ha hecho ninguna llamada a la API de Mistral en este experimento y no se
ha leído ninguna clave.** Lo que sigue es la lista de lo que habría que medir para
que la comparación signifique algo, no un resultado.

### Lo que hay que medir [P]

1. **TTFT y tok/s de Mistral** con los mismos tamaños de prompt (512, 4.096,
   16.384, 32.768) contra `mistral-large-latest` en el endpoint regional `eu`.
   Sin esto no hay comparación de velocidad, sólo de sensación.
2. **Coste por sesión de estudio típica**: tokens de entrada y de salida
   medidos, multiplicados por el precio vigente. Es lo que decide si el local
   compensa o no.
3. **Calidad sobre el conjunto de 20 preguntas con cita esperada** del ADR 004.
   Es la mitad de calidad de M1 y aplica igual al modelo local.
4. **Si el contexto largo cambia el veredicto.** Mistral no paga el peaje de 70 s
   de TTFT a 32k; si el trabajo real necesita 32k, el local pierde por diseño y
   no por calidad.
5. **Comportamiento en español** con el mismo presupuesto de tokens fijo.

### La restricción que ninguna medición cambia

Según el ADR 002 y `providers.yaml`, **Mistral sólo admite `internal` y `public`.
Nunca `private`.** Así que la comparación sólo es válida para cargas
`internal`/`public`: para datos `private` no hay alternativa que comparar, el
local gana por definición y no por rendimiento. Cualquier tabla que mezcle las
dos cosas está mal planteada.

---

## 6. Recomendación para `providers.yaml`

**Recomendación, no edición.** No se ha tocado `providers.yaml`.

### `local-pc` · modelo `grande`

```yaml
modelos:
  grande: "${VICTORIA_MODELS_DIR}/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf"
```

Es el modelo medido en este informe. Cumple de sobra para el rol `grande`:
38–43 tok/s de generación a cualquier profundidad hasta 32k, ~465 tok/s de
prefill, 12,6 GiB de VRAM y 12,5 GiB de RAM. [R]

Dos condiciones que van con la recomendación:

- **La RAM es el recurso escaso, no la VRAM.** 12,5 GiB de pesos en RAM dejan
  ~1,5–2 GiB libres con el modelo cargado. Si el PC tiene que estar usable
  mientras el modelo vive, esto es el límite real del setup.
- **`-c 262144` no está validado.** Ver §7. Si se quiere garantía, bajar el
  contexto del servidor a algo medido (32.768) y subirlo sólo tras medirlo.

### `local-pc` · modelo `chico`

Sigue **[P]**. No lo he medido y no voy a inventar un nombre de fichero. El
criterio para elegirlo cuando se mida [R]:

- que quepa **entero** en VRAM (≤ 9 GiB de pesos, para dejar sitio a KV y
  buffers con 32k de contexto),
- ≥ 25 tok/s de generación,
- TTFT < 2 s con 4k de prompt,
- y que libere la RAM del sistema: el objetivo del `chico` es no ocupar 12,5 GiB
  de RAM, cosa que el `grande` sí hace.

Un denso de ≤ 8B en Q4_K_M es el orden de magnitud razonable [I], pero hay que
medirlo con el mismo protocolo antes de escribirlo en el YAML.

### `local-laptop` · ThinkPad T490 sin GPU dedicada

**No es un trabajo de M1: es el experimento L1** («modelos del T490»), que ya
está en el backlog de F0b. Este informe no tiene ninguna medición del T490 y no
debe usarse como si la tuviera.

Lo que sí se puede afirmar con lo medido: **el 35B-A3B no es una opción para el
T490.** En el PC, con 12 núcleos Zen 4 y 24 capas en CPU, da 40 tok/s. El T490
tiene 4 núcleos de 8ª generación, sin AVX-512 y con un ancho de banda de memoria
varias veces menor; el mismo modelo ahí sería de un dígito de tok/s, si arranca.
[R]

Recomendación de forma, no de nombre de fichero [R]:

```yaml
  - nombre: local-laptop
    modelos:
      chico: "${VICTORIA_MODELS_DIR}/<pendiente-L1>.gguf"
```

Criterio para L1: un modelo de **1,5–4 B en Q4_K_M** (1–2,5 GiB), que quepa
holgado en los 16–32 GB de RAM del portátil y deje el portátil usable. Rango
esperado [I], **no medido**: 8–15 tok/s para un 4B, 20–30 tok/s para un 1,5B.
Cualquier cifra concreta que se escriba antes de ejecutar L1 es una invención.

### Nota sobre el nombre del modelo

`providers.yaml` usa hoy `${VICTORIA_MODELS_DIR}/<pendiente-F0b>.gguf` en las
cuatro entradas locales. Tras este informe, `local-pc.grande` puede dejar de ser
`<pendiente-F0b>`; las otras tres siguen pendientes (una por medición de `chico`
en el PC, dos por L1 en el portátil).

---

## 7. Límites de este informe

Lo que **no** está medido y no hay que dar por hecho:

- **El contexto de 262.144 de `start-qwen.bat`.** El banco dimensiona el contexto
  por test; el máximo probado fue 33.280. [P]
- **La calidad del modelo.** Este informe no dice nada sobre si el 35B-A3B es
  mejor o peor que Qwen3.8-27B o Gemma 4 26B-A4B. [P]
- **El T490.** Cero mediciones. [P]
- **Mistral.** Cero llamadas. [P]
- **Concurrencia.** Todo se midió con `-np 1`, igual que el servidor. Qué pasa
  con dos peticiones a la vez no está medido. [P]
- **El prompt de sistema real de VictorIA.** Los tests usan tokens sintéticos; un
  prompt real con el mismo número de tokens debería dar lo mismo, pero no se
  comprobó. [I]

### Extrapolación al contexto de 262.144 (no medida)

La caché KV medida a 33.280 tokens es de **345,31 MiB**, o sea **10,62 KiB por
token**. Extrapolando linealmente (sólo 10 de 40 capas tienen KV, así que la
linealidad es plausible) [I]:

| Contexto | KV estimada | VRAM del proceso estimada | VRAM total con escritorio |
| --- | --- | --- | --- |
| 33.280 (medido) | 345 MiB | 10.576 MiB | 12.571 MiB |
| 131.072 | ~1.360 MiB | ~11.591 MiB | ~13.586 MiB |
| 262.144 | ~2.720 MiB | ~12.951 MiB | **~14.946 MiB de 16.311** |

Quedarían **~1,3 GiB de VRAM libre**. Es ajustado, no imposible, y no lo he
probado. Si se quiere usar el contexto completo, hay que medirlo antes de confiar
en él: es exactamente el tipo de cosa que falla en el peor momento. [I]

---

## Anexo · Comandos exactos

Ejecutados desde `C:/llama.cpp/`, en este orden, con el sampler de memoria ya
corriendo:

```bash
# G1 · base
llama-bench.exe -m "C:/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf" -fa on -ctk q8_0 \
  -ctv q8_0 -ncmoe 24 -o json -p 512 -n 128 -d 0 -r 2

# G2 · prefill
llama-bench.exe -m "C:/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf" -fa on -ctk q8_0 \
  -ctv q8_0 -ncmoe 24 -o json -p 4096,16384 -n 128 -r 1

# G3 · generación a profundidad
llama-bench.exe -m "C:/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf" -fa on -ctk q8_0 \
  -ctv q8_0 -ncmoe 24 -o json -p 512 -n 128 -d 8192,32768 -r 1

# G4 · prefill 32k
llama-bench.exe -m "C:/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf" -fa on -ctk q8_0 \
  -ctv q8_0 -ncmoe 24 -o json -p 32768 -n 128 -r 1

# C1 · control (repetición de G3 con muestreo de memoria ampliado)
llama-bench.exe -m "C:/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf" -fa on -ctk q8_0 \
  -ctv q8_0 -ncmoe 24 -o json -p 512 -n 128 -d 8192,32768 -r 1
```

Inspección de la arquitectura y del reparto de memoria:

```bash
llama-bench.exe -m "C:/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf" -fa on -ctk q8_0 \
  -ctv q8_0 -ncmoe 24 -p 512 -n 0 -d 32768 -r 1 -v
# -> n_layer 40, n_head_kv 2, n_embd_head 256, ssm_d_state 128
# -> CPU_Mapped 12564.33 MiB, CUDA0 model 9447.34 MiB
# -> CUDA0 KV 345.31 MiB, CUDA0 RS 62.81 MiB, CUDA0 compute 497.02 MiB
```

Muestreo, cada ~2 s, durante toda la tanda:

```bash
nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits
powershell -NoProfile -Command "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory"
# en C1, además:
powershell -NoProfile -Command "\$p=Get-CimInstance Win32_PerfRawData_PerfOS_Memory; \
  Write-Output ('{0},{1},{2}' -f \$p.AvailableMBytes,\$p.CommittedBytes,\$p.CommitLimit)"
```

Tiempo total de la tanda: 22 + 111 + 125 + 153 + 107 = **518 s** (8 min 38 s),
más ~10 s de carga por proceso. Ningún proceso quedó vivo al terminar: la VRAM
volvió a 1.969 MiB, el valor de partida.
