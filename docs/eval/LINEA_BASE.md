# VictorIA · Línea base de evaluación de recuperación y cita

Fecha: 2026-11-06 · Verifica el ADR 004 (conjunto de 20 preguntas) y el ADR 006 §2.bis (política de cita) · Cierra el pendiente de M1c §6

Primera medición del conjunto `docs/eval/recuperacion.jsonl` con los dos modelos que Study puede usar. Es la referencia contra la que se compara cualquier cambio en el armado de contexto, en el prompt o en el modelo, tal como exige el ADR 004.

**Aviso de alcance, antes de leer los números.** Este conjunto **no mide recuperación**. El runner extrae la sección citada y la inyecta él mismo: el contexto que recibe el modelo es siempre el correcto. Lo que se mide es **generación y cita**: ¿emite una referencia verificable, y el pasaje que cita contiene de verdad la afirmación? Un RAG completo puede fallar en un sitio donde este conjunto no mira — la fase de recuperación — y sacar 20/20 aquí. Ver «Qué NO mide este conjunto».

> **Nota de revisión (misma fecha).** Una primera pasada de esta línea base dio `local 20/20` y `glm 16/20`, con los cuatro fallos de GLM en los casos `ausente` por no emitir referencia. Ese resultado era un **artefacto del criterio**, no una diferencia entre modelos: el criterio A exigía cita también en las negativas, y una negativa no afirma nada que citar. El criterio se corrigió (A sólo en casos presentes, nuevo criterio D para las negativas) y las dos tandas se **re-puntuaron** con `--rescore` sobre las respuestas ya guardadas, sin volver a llamar a ningún modelo. El resultado corregido es `20/20` y `20/20`. Ver §4.2.

---

## 1. Qué se ejecutó

Dos modelos, el mismo conjunto, el mismo `max_tokens`, la misma temperatura (0).

| | Local | Externo |
| --- | --- | --- |
| Modelo | `local` (Qwen3.6-35B-A3B-UD-Q4_K_M) | `zai-glm-5-3-flash` |
| Endpoint | `http://127.0.0.1:8081/v1/chat/completions` | `https://api.mistral.ai/v1/chat/completions` |
| Procesador | PC local, RTX 5060 Ti, `--n-cpu-moe 24` | Mistral AI, región UE |
| Clasificación admitida | `private`, `internal`, `public` | `internal`, `public` |

Servidor local:

```
C:/llama.cpp/llama-server.exe -m "C:/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf" -c 16384 -fa on --jinja -ctk q8_0 -ctv q8_0 --n-cpu-moe 24 -np 1 --port 8081 --host 127.0.0.1
```

Se esperó a que `curl -s http://127.0.0.1:8081/health` devolviera `{"status":"ok"}` (6 s) antes de lanzar la tanda.

Las dos ejecuciones que produjeron las respuestas:

```
python scripts/eval_recuperacion.py --provider local --model local --max-tokens 2500 --out docs/eval/resultados-local.json
python scripts/eval_recuperacion.py --provider mistral --model zai-glm-5-3-flash --max-tokens 2500 --out docs/eval/resultados-glm.json
```

Y la corrección posterior, que **no volvió a llamar a ningún modelo**:

```
python scripts/eval_recuperacion.py --rescore docs/eval/resultados-local.json --out docs/eval/resultados-local.json
python scripts/eval_recuperacion.py --rescore docs/eval/resultados-glm.json   --out docs/eval/resultados-glm.json
```

La clave de Mistral se leyó de `MISTRAL_API_KEY`, exportada desde `.env` en la propia shell. No se imprimió, no se escribió a ningún fichero y no aparece en los resultados. El servidor local se detuvo al terminar; `tasklist //FI "IMAGENAME eq llama-server.exe"` no devuelve ningún proceso.

---

## 2. Cómo se puntúa

Cuatro criterios por caso, reportados por separado para que un fallo sea diagnosticable. `n/a` significa que el criterio no aplica a ese caso; no es un fallo.

| | Criterio | Qué exige | Cuándo aplica |
| --- | --- | --- | --- |
| **A** | Referencia | La respuesta emite una referencia que coincide con la `fuente` y el `encabezado` esperados | Sólo `esperado_presente: true` |
| **B** | Fundamento | Todas las `claves` están dentro del pasaje citado (ADR 004, criterio b) | Sólo `esperado_presente: true` |
| **C** | Respuesta | `literal`: respuesta no vacía, no negativa, con al menos una clave. `parafrasis`: respuesta no vacía y no negativa, sin exigir claves. `ausente`: negativa explícita | Siempre |
| **D** | Sin referencia inventada | Si la negativa cita, tiene que ser exactamente la fuente que se le dio. Si no cita, pasa | Sólo `ausente` |

Un caso pasa si pasan los criterios que le aplican. `PASS n/20`.

**Por qué A no aplica a los casos `ausente`.** Una negativa no hace ninguna afirmación, así que no hay nada que una referencia pueda verificar: el criterio A no tiene referente ahí. Peor aún, exigir cita para aprobar un test cuyo propósito es comprobar que el modelo **no inventa** crea exactamente el incentivo que produce referencias fabricadas. Lo que hay que medir en una negativa es lo contrario: que no aparezca una cita inventada. Eso es el criterio D.

El criterio C es el que separa una cita correcta de una respuesta correcta. Antes de la primera tanda los criterios estaban fundidos en uno, y un modelo que citaba bien y no respondía nada pasaba. Ya no.

---

## 3. Resultados

### 3.1 Resumen

| | Local | GLM 5.3 Flash |
| --- | --- | --- |
| **Total** | **20/20** | **20/20** |
| `literal` | 12/12 | 12/12 |
| `parafrasis` | 4/4 | 4/4 |
| `ausente` | 4/4 | 4/4 |
| Criterio A · referencia | falla en 0/16 | falla en 0/16 |
| Criterio B · fundamento | falla en 0/16 | falla en 0/16 |
| Criterio C · respuesta | falla en 0/20 | falla en 0/20 |
| Criterio D · sin ref. inventada | falla en 0/4 | falla en 0/4 |
| Latencia media | 42,0 s | 3,3 s |
| Latencia total | 841 s | 66 s |
| Respuestas vacías | 0 | 0 |
| Longitud media de respuesta | 444 caracteres | 623 caracteres |

### 3.2 Caso por caso

`A` = referencia · `B` = fundamento · `C` = respuesta · `D` = sin referencia inventada · `-` = no aplica.

| ID | Asignatura | Política | Local A | Local B | Local C | Local D | Local | GLM A | GLM B | GLM C | GLM D | GLM |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| HAB-T2-01 | Herramientas | literal | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| HAB-T2-02 | Herramientas | literal | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| HAB-T3-01 | Herramientas | literal | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| HAB-T3-02 | Herramientas | literal | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| HAB-T3-03 | Herramientas | parafrasis | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| HAB-T4-01 | Herramientas | literal | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| HAB-AUS-01 | Herramientas | ausente | - | - | ok | ok | PASS | - | - | ok | ok | PASS |
| TMD-T1-01 | Minería de Datos | literal | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| TMD-T1-02 | Minería de Datos | literal | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| TMD-T1-03 | Minería de Datos | literal | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| TMD-T1-04 | Minería de Datos | parafrasis | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| TMD-T2-01 | Minería de Datos | literal | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| TMD-T2-02 | Minería de Datos | parafrasis | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| TMD-AUS-01 | Minería de Datos | ausente | - | - | ok | ok | PASS | - | - | ok | ok | PASS |
| ACS-T1-01 | Arquitecturas | literal | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| ACS-T2-01 | Arquitecturas | literal | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| ACS-T3-01 | Arquitecturas | literal | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| ACS-T3-02 | Arquitecturas | parafrasis | ok | ok | ok | - | PASS | ok | ok | ok | - | PASS |
| ACS-AUS-01 | Arquitecturas | ausente | - | - | ok | ok | PASS | - | - | ok | ok | PASS |
| ACS-AUS-02 | Arquitecturas | ausente | - | - | ok | ok | PASS | - | - | ok | ok | PASS |

### 3.3 Fallos

**Ninguno, en ninguno de los dos modelos.** Los cuatro casos `ausente` pasan en los dos: los dos se niegan y ninguno inventa una referencia.

---

## 4. Lectura

### 4.1 Lo que los dos hacen bien

- **`literal` (12/12 en los dos).** Con la fuente etiquetada, los dos copian el pasaje correcto y citan archivo y encabezado. Es la confirmación a escala de lo que M1c midió con una sola pregunta.
- **`parafrasis` (4/4 en los dos).** Ninguno se niega, ninguno alucina, los dos citan. GLM incluso parafrasea de verdad: en TMD-T1-04 escribe «conclusiones de tipo estratégico» donde el apunte dice «conclusiones estratégicas». Esa es exactamente la conducta que la política `parafrasis` pide, y la razón por la que el criterio C no exige claves en la respuesta para esta política.
- **`ausente` (4/4 en los dos).** Los dos dicen `NO ESTA EN EL CONTEXTO` en los cuatro casos. Ninguno inventa una respuesta, y **ninguno inventa una referencia**: el local cita la fuente que se le dio; GLM no cita nada. Las dos conductas pasan el criterio D, y esa es la conclusión importante de esta tanda.
- **Cero respuestas vacías** con `max_tokens: 2500`, en los dos. La regla de M1c §4.1 se sostiene.

### 4.2 El hallazgo: los dos se niegan bien, y el 16/20 era un artefacto

La primera pasada de esta línea base dio `glm 16/20`, con los cuatro casos `ausente` en rojo. El motivo era siempre el mismo: GLM respondía `NO ESTA EN EL CONTEXTO` —correctamente, sin inventar nada— y no emitía referencia. El criterio A de entonces exigía cita en todos los casos, así que la negativa más honesta posible contaba como fallo.

Eso estaba mal, y por una razón que va más allá de este conjunto. **Pedir una cita para aprobar un test que comprueba que el modelo no inventa es pedirle que invente.** Una negativa no afirma nada sobre el vault: no hay afirmación que la referencia pueda respaldar. El criterio A no tiene referente en un caso ausente, y aplicarlo ahí premia justo la conducta que el ADR 004 quiere detectar.

El criterio se corrigió: **A y B sólo en casos presentes; D —sin referencia inventada— en los ausentes.** Con eso, la lectura cambia por completo:

- **Los dos modelos se niegan correctamente en los cuatro casos.**
- **Ninguno de los dos inventa una referencia en una negativa.** El local cita la fuente que se le dio; GLM no cita nada. Las dos son conductas honestas y las dos pasan.
- **El `16/20` no era una diferencia entre modelos.** Era el criterio midiendo algo que no debía medir. La corrección se aplicó con `--rescore` sobre las respuestas ya guardadas, sin volver a llamar a ningún modelo: los 20 textos de cada tanda son exactamente los mismos que produjeron el 16/20.

Queda una diferencia real, y no es de corrección: **GLM es 12,7 veces más rápido** (3,3 s contra 42,0 s de media) y no consume VRAM ni RAM. Es la misma conclusión de M1c, ahora con 20 casos en vez de 2.

### 4.3 Lo que el run sí justifica para las plantillas

El resultado no pide exigir cita en las negativas. Pide lo contrario: **invitar** al modelo a decir dónde miró, dejando claro que no citar es una respuesta válida. La frase para la `regla de ignorancia` del ADR 006 §2:

```
Si la respuesta no está en el contexto, responde exactamente
`NO ESTA EN EL CONTEXTO`. Si lo tienes claro, añade en qué bloque miraste
(`[FUENTE: ...]`); si no, no cites nada. En una negativa, no citar es
correcto: citar una fuente que no revisaste es un fallo.
```

Las tres piezas que importan, y por qué:

1. **La negativa es exacta y literal** (`NO ESTA EN EL CONTEXTO`), para que sea detectable sin ambigüedad. Es lo que comprueba el criterio C.
2. **La cita es opcional y se pide como información, no como requisito.** Un modelo al que se le exige una cita en una negativa tiene dos salidas: no cumplir el formato, o inventarse una fuente. La segunda es peor.
3. **Se nombra el fallo real**: citar algo que no se revisó. Es la conducta que el criterio D mide, y ponerla en el prompt convierte una regla de evaluación en una instrucción que el modelo puede seguir.

Ninguna de las dos tandas produjo una referencia inventada, así que esta frase no corrige un fallo observado: **protege el que no se ha visto todavía**, y le dice al modelo cuál es la conducta correcta cuando no encuentra nada. Es más barato que descubrirlo con un caso real.

### 4.4 Lo que no se puede concluir

- **No hay evidencia de que un modelo cite mejor que el otro.** Los dos sacan 20/20 con los criterios corregidos. Con una sola tanda a temperatura 0 no se distingue una diferencia real de una variación de muestreo.
- **20/20 no significa que el sistema esté listo.** Significa que, con el pasaje correcto delante y la fuente etiquetada, los dos modelos citan de forma verificable y respetan la política que se les da. La recuperación —la mitad difícil— no se ha medido.

---

## 5. Puntos débiles de este conjunto

Lo que las tandas revelaron sobre el propio conjunto, no sobre los modelos.

1. **[APLICADO] Claves en LaTeX, frágiles.** `HAB-T4-01` usaba `1 - \frac{1}{k^2}` y `HAB-T2-01` usaba `\sigma^2`: cadenas que una respuesta correcta puede legítimamente no reproducir. Los dos modelos citaban `1 - \frac{1}{2^2}` y `1 - \frac{1}{3^2}` —las instancias de k=2 y k=3, que es lo que pregunta el enunciado— sin escribir nunca la forma general. Sustituidas por términos en prosa que una respuesta correcta sí contiene:
   - `HAB-T4-01`: `1 - \frac{1}{k^2}` → `esperanza matemática`, `desviaciones típicas`. Ahora **3/3 claves en la respuesta de los dos modelos** (antes 2/3).
   - `HAB-T2-01`: `\sigma^2` → `mismas unidades`. Ahora **3/3 en los dos** (antes 2/3 en el local).
   Ya no queda ninguna clave en LaTeX en el conjunto.

2. **[APLICADO] Clave que estaba en el encabezado.** `ACS-T2-01` usaba `Tolerancia a fallos`, que aparece en el título de la sección: citar el encabezado la daba gratis. Sustituida por `continuar proporcionando sus funciones`, del cuerpo. Ahora **3/3 en los dos** (antes 2/3 en el local).

3. **El criterio B no discrimina, y hay que decirlo.** Comprueba que las claves están en el pasaje extraído, y el pasaje extraído es siempre el correcto porque lo inyecta el runner. Sólo puede fallar si el conjunto se rompe. Es un guardarraíl contra una regresión del dataset —`--verify-only` hace lo mismo antes de gastar una llamada— no un criterio que separe modelos. En las dos tandas falló 0/16 veces, como era de esperar.

4. **Los cuatro `ausente` no son contestables desde el contexto inyectado.** Los dos modelos se negaron en los cuatro, y ninguno encontró una respuesta escondida. Buena señal: no hay un caso «ausente» que en realidad se pueda responder con el pasaje que se le dio.

5. **Un caso por asignatura y tema, no una muestra.** 20 casos sobre tres asignaturas no permiten afirmar nada por tema. El conjunto crece con cada asignatura, según el ADR 004; hoy es una línea base, no una medición fina.

6. **El criterio D sólo se ha ejercitado con stubs.** Ninguno de los dos modelos inventó una referencia en una negativa, así que la rama de fallo de D no se ha visto con un modelo real. Está probada contra un endpoint de mentira que devuelve una referencia a un fichero plausible pero distinto, y falla como debe. Cuando un modelo real invente una, el criterio ya está listo.

---

## 6. Qué NO mide este conjunto

Esto es lo más importante de este documento.

- **No mide recuperación.** El runner lee el fichero, extrae la sección bajo el `encabezado` y la inyecta. El modelo nunca busca: siempre recibe el pasaje correcto, ya etiquetado con `[FUENTE: ...]`. Un indexador roto, un troceado que parte la sección por la mitad o un modelo de embeddings que devuelve el fragmento equivocado **no cambian ni una línea de este resultado**.
- **Por tanto: esto es una línea base de generación y cita, no de RAG.** Mide si el modelo, con el contexto correcto delante, cita de forma verificable y respeta la política que se le da. Es la mitad del problema del ADR 004, y la mitad que se puede medir sin indexador.
- **No mide la referencia a página en PDF** (M1c §6, sigue pendiente) ni el modo `ambas` sobre `tipo: bibliografia`: el conjunto no tiene ningún caso de paper.
- **No mide el escalado del ADR 006 §1.** La tanda de Mistral se ejecutó con el conjunto entero, no por pedido, y sin pasar por el guardarraíl de clasificación ni por `tool_call_log`.
- **No mide coste.** El JSON de resultados guarda `usage` por caso, pero esta línea base no lo agrega.

Cuando exista el indexador, el conjunto que mida recuperación tendrá que ser otro: preguntas con el fragmento esperado, midiendo si el fragmento recuperado es el que contiene la respuesta. Este sigue sirviendo para lo suyo.

---

## 7. Cómo se reproduce

```
# 1. servidor local
C:/llama.cpp/llama-server.exe -m "C:/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf" -c 16384 -fa on --jinja -ctk q8_0 -ctv q8_0 --n-cpu-moe 24 -np 1 --port 8081 --host 127.0.0.1
curl -s http://127.0.0.1:8081/health   # esperar {"status":"ok"}

# 2. validar el conjunto sin gastar una llamada
python scripts/eval_recuperacion.py --verify-only

# 3. las dos tandas
python scripts/eval_recuperacion.py --provider local --model local --max-tokens 2500 --out docs/eval/resultados-local.json
python scripts/eval_recuperacion.py --provider mistral --model zai-glm-5-3-flash --max-tokens 2500 --out docs/eval/resultados-glm.json

# 4. parar el servidor
taskkill //F //IM llama-server.exe
```

Si cambia la puntuación y no el modelo, **no hace falta repetir las tandas**: se re-puntúan las respuestas guardadas, sin endpoint, sin GPU y sin crédito.

```
python scripts/eval_recuperacion.py --rescore docs/eval/resultados-local.json --out docs/eval/resultados-local.json
python scripts/eval_recuperacion.py --rescore docs/eval/resultados-glm.json   --out docs/eval/resultados-glm.json
```

Los resultados crudos, con la respuesta y el razonamiento de cada caso, están en `docs/eval/resultados-local.json` y `docs/eval/resultados-glm.json`. Las respuestas son las de la tanda original; lo que cambió al re-puntuar son los criterios y el estado.

**Esos dos ficheros no se versionan** (`.gitignore` línea 51): contienen el razonamiento completo del modelo citando texto del vault, que es `internal`. El conjunto `docs/eval/recuperacion.jsonl` sí se versiona, porque guarda rutas y encabezados, nunca texto del vault (`.gitignore` líneas 46-47). **Este documento es el artefacto versionado**: si los JSON no están, se regeneran con los comandos de arriba.

**Regla del ADR 004:** ningún cambio en el indexador, en el troceado o en el modelo de embeddings se acepta sin volver a correr el conjunto y anotar el resultado aquí.
