# VictorIA · Bitácora

Una entrada por sesión: fecha, qué se hizo, qué queda, bloqueos.

---

## 2026-11-11 · Un color por módulo, iconos, el cielo de la portada y el módulo Papers

**Qué se hizo**

- `e896bcc` — el color de un módulo se muda de sus tarjetas al fondo de la página (`body[data-tono]`), el menú lateral gana un icono por módulo con su tono, y la portada pinta el cielo del día con la previsión de Espartinas. La barra del elemento activo deja de ser azul en todos los módulos.
- `1abdaf4` — T1 de `odd/tasks/papers.md`: el módulo `papers` existe, con su contrato (`internal`, `necesita_llm` + `ruta_sin_llm`), sus dos tablas y su estado vacío.
- `9d6584c` — T2: la fuente arXiv, con transporte inyectable, parseo del Atom y caché idempotente por `(fuente, id_externo)`.
- `b78d8e5` — T3: el feed, de uno en uno con `scroll-snap`, sin JavaScript.
- `27280e2` — T4: el resumen por el router de la casa, con fila en `router_tool_call_log`.
- `a20b4d6` — T5: la nota del resumen en `Papers/`, la carpeta que el módulo posee en el vault.

**Lo que se aprendió**

- **Teñir sobre negro resta luz.** El cielo de la portada se mezclaba sobre `--bg-base` = `#000`, así que la página quedaba más oscura que sus propias tarjetas y el título flotaba sobre una banda negra. Es el mismo error que ya se había pagado con los tintes de módulo. Se arregla mezclando sobre `--bg-raised`.
- **Los tests de diseño que exigen icono y tono por módulo registrado hacen su trabajo**: al registrar `papers` se pusieron en rojo solos, antes de que nadie mirara la pantalla.
- **Un test que inyecta sus dependencias no prueba el cableado.** El registro construía `Papers` sin los vaults y la suite entera seguía en verde; en producción el botón habría contestado «no hay vaults configurados» para siempre. Ahora hay un test sobre el registro.
- **La revisión nativa sigue topando con la cuota de Google**: 20 peticiones al día en el free tier. El linaje `review-f1df8e4a17288bae` quedó en `reviewing`, sin captura y sin quemar.

**Qué queda**

- T6 de `papers` (esta entrada y el sistema de diseño) y la entrega de la rama `feat/papers` en rebanadas.
- Mover las cuatro lentes `review-*` fuera de `google/gemini-3.8-flash` en `/gentle:profiles`.
- Decidir si Gastos, Lector, Bandeja y Proyectos se usan o se aparcan: los cuatro siguen con cero filas.

## 2026-11-06 · Auditoría inicial del paquete y cierre de decisiones de arquitectura

**Qué se hizo**

- Lectura completa del paquete: `README`, `00`–`06` y `auditoria/VictorIA_Auditoria_consolidada_2026-11-03.md`.
- `docs/AUDITORIA_AGENTE.md`: 9 contradicciones cerradas, 6 afirmaciones sin verificar acotadas, 9 riesgos nuevos con mitigación, 12 propuestas de cambio, 10 preguntas abiertas con propuesta por defecto, 8 gaps identificados.
- `docs/adr/001-tres-planos-de-datos.md`: original / derivado / operativo. El portátil reconstruye en vez de migrar. Detección de conflictos de Syncthing y `.stignore`.
- `docs/adr/002-router-de-ia-fallo-cerrado.md`: clasificación declarada, default `private`, fallo cerrado, `internal` sólo a Mistral, suite de fuga como primer artefacto de F1.
- `docs/adr/003-dashboard-como-espina.md`: módulos enchufables y removibles, sin imports cruzados, dashboard usable con dos módulos.
- `docs/adr/004-testing-por-riesgo-y-evaluacion.md`: tests de tabla y propiedades para dinero y privacidad; conjunto de 20 preguntas con cita esperada para recuperación.
- `docs/adr/005-registro-de-vaults.md`: registro de vaults en `vaults.yaml`, rutas por variable de entorno, vault ausente se saltea con aviso, citas con prefijo de vault. Corrige el encuadre: el portátil es el origen del conocimiento, el PC es la autoridad operativa.
- `docs/DECISIONES_ABIERTAS.md`: 9 preguntas abiertas y 9 decisiones cerradas.

**Estado de los vaults**

| Vault | Ruta | Contenido |
| --- | --- | --- |
| `master` | `~/Documents/OBSIDIAN PORTATIL` | `Adjuntos`, `Asignaturas` (8), `LocalLlmHub`, `Notas Sucias Generales`, `Prácticas`, `TFM` |
| `general` | `~/Documents/OBSIDIAN CEREBRO` | `Bienvenido.md`, `Libros.md` |

Los dos sincronizados con Syncthing. El `general` se sincronizó en esta sesión.

**Correcciones aplicadas a documentos existentes**

- `04_VAULT_OBSIDIAN.md` §1: cerrada la pregunta abierta sobre qué vault es cuál, con rutas reales.
- `04_VAULT_OBSIDIAN.md` §5: el default de clasificación pasa de `internal` a `private`, alineado con el ADR 002.
- `docs/adr/001-tres-planos-de-datos.md`: la bandeja de entrada es `Notas Sucias Generales/`, no una carpeta `_inbox/` nueva.

**Decisiones tomadas por el usuario en esta sesión**

- Fuera las estimaciones de horas y semanas.
- VictorIA es un dashboard con todas las funciones integradas (estado final).
- Opción B, con Finance antes que Project Designer.
- TradingAgents se prueba como experimento acotado; si no convence, se borra.
- Vault sincronizado en los dos dispositivos vía Syncthing.
- Aprobadas las siete propuestas de arquitectura A1–A7, con A2 y A6 reformuladas.

**Qué queda**

- F0a: crear el repositorio, estructura de carpetas, `.gitignore`, `.env.example`, plantillas de ADR y ficha de repo, y `docs/AÑADIR_MODULO.md`.
- F0b: experimentos uno por sesión — T1 (Telegram), L1 (modelos del portátil), M1 (modelos locales del PC), UI1 (tokens), D1 (Designer), S1 (Open Notebook sin Docker).
- Verificar `V1` (créditos usables por API) y `V2` (términos de datos de los proveedores) antes de diseñar el router.
- Aplicar el `.stignore` mínimo al vault del máster (ADR 005).

**Bloqueos**

- Ninguno. Las 8 preguntas abiertas restantes tienen propuesta por defecto y no bloquean F0a.

---

## 2026-11-06 · F0a · Repositorio y esqueleto del proyecto

**Qué se hizo**

- `docs/adr/006-contexto-por-tarea-y-escalado.md`: escalado explícito en tres modos (`solo_pregunta`, `fragmentos_marcados`, `payload_completo`), plantillas por tarea en `prompts/`, fine-tuning descartado con motivos, selección de modelo por tarea.
- `git init -b main`. Sin commit todavía.
- `.gitignore`: secretos, planos derivado y operativo, modelos, Python, Node, sistema.
- `vaults.yaml`: los dos vaults registrados, rutas por `${USERPROFILE}`, clasificación y exclusiones por vault.
- `providers.yaml`: proveedores con niveles admitidos, `local` para todo, `mistral` para `internal`/`public`, `deepseek`/`glm`/`gemini` sólo `public`. Bloque de escalado.
- `docs/repos/_plantilla.md`: ficha de repo con licencia, coste de integración y decisión.
- Esqueleto de carpetas: `core/`, `modules/`, `ui/`, `prompts/`, `scripts/`, `tests/`, `docs/eval/`, `docs/repos/`.

**Decisiones tomadas por el usuario**

- Vault del máster `private`, con opción de redirigir un pedido puntual a un proveedor externo cuando el modelo local no alcance.
- Fine-tuning no por ahora; contexto preparado por tarea sí.

**Pendiente de esta fase**

- `.env.example`: **bloqueado por la política de seguridad del harness** (ruta sensible). Ver bloqueo abajo.
- `docs/AÑADIR_MODULO.md`: se escribe en F1 junto al módulo `echo` que lo prueba (ADR 003).
- Aplicar el `.stignore` mínimo al vault del máster.

**Bloqueos**

- `.env.example` no se pudo escribir: la política de seguridad del harness bloquea rutas de entorno. El usuario creó `.env` (con valores reales, correctamente ignorado por `.gitignore:5`). Falta la plantilla `.env.example` sin valores para versionar.

---

## 2026-11-06 · Corrección del eje de clasificación de proveedores

**Qué se hizo**

- Verificado `V2`: Mistral sirve modelos open-weight de terceros (`zai-glm-5-3-flash` GA, `deepseek-v4-1-flash-1017` Public Preview) en su propia infraestructura. Por defecto los datos se alojan en la UE; los Regional Endpoints fijan la inferencia ahí.
- **Corregido un error propio**: el ADR 002 y `providers.yaml` clasificaban por origen del modelo (`region: cn` → `public`). El eje correcto es **quién procesa el dato**. Un modelo chino servido en la UE no envía datos a China.
- `providers.yaml` reescrito: `procesador` y `region_procesador` por proveedor, `endpoint: eu` obligatorio para Mistral, `admite` por procesador.
- `docs/adr/002-router-de-ia-fallo-cerrado.md`: añadida la corrección del 2026-11-06 y reescrita la regla 3.
- `docs/AUDITORIA_AGENTE.md`: `V2` pasa a `[V]` verificado; `P-07` reformulada.
- `docs/DECISIONES_ABIERTAS.md`: Q4 cerrada.

**Decisiones tomadas**

- `internal` sólo por Mistral con `endpoint: eu`. DeepSeek y GLM admiten `internal` por esa vía.
- OpenRouter queda en `public`: es un agregador y la ruta decide quién procesa.
- Groq y Gemini en `public` hasta verificar `V3`.

**Advertencias registradas**

- Los modelos de terceros no son productos de Mistral: «as is», sin garantía.
- DeepSeek V4.1 Flash está en Public Preview: no sostener dependencia.
- Revisar subprocesadores en el Trust Center (posibles transferencias temporales fuera de la UE).
- ZDR sólo en planes de pago y llamadas stateless.

**Pendiente**

- `.env` tiene indentación de tres espacios al inicio de cada línea. Funciona, pero conviene limpiarla.
- `VICTORIA_DB_PATH` en `.env` es redundante: se deriva de `VICTORIA_DATA_DIR`.

---

## 2026-11-06 · Cierre de F0a e inferencia remota en la LAN

**Qué se hizo**

- `.stignore` creado en los dos vaults (`OBSIDIAN PORTATIL` y `OBSIDIAN CEREBRO`): workspace, cache, `.trash`, `.stfolder`.
- `docs/CONFIGURACION.md`: referencia completa de variables, archivos de configuración y notas de seguridad. Sustituye a `.env.example`, que la política de seguridad del harness bloquea.
- `docs/adr/007-inferencia-remota-lan.md`: el portátil usa la GPU del PC por la LAN cuando está en casa, con chequeo de salud, clave de API, lista blanca de redes y fallback al modelo local.
- `providers.yaml`: `local` se divide en `local-pc` (LAN, 5060 Ti) y `local-laptop` (T490). Añadida `preferencia_local` como cadena de fallback.
- `docs/adr/002-router-de-ia-fallo-cerrado.md`: `private` pasa a significar «no sale de los dispositivos del usuario», no «no sale de esta máquina».
- `docs/DECISIONES_ABIERTAS.md`: D8 (Study con Mistral), D9 (inferencia en la LAN), Q11 (qué modelo concreto).

**Decisiones tomadas por el usuario**

- Study usa Mistral de momento, con `endpoint: eu`.
- Interés explícito en aprovechar la GPU del PC desde el portátil cuando el PC está encendido.

**F0a cerrada.** Pendientes menores que no bloquean: limpiar la indentación de `.env`, quitar `VICTORIA_DB_PATH`.

**Cerrado el 2026-11-07**: `.env` limpio. La indentación de tres espacios estaba en las líneas de comentario, no en las claves; `VICTORIA_DB_PATH` eliminada tras comprobar que ningún módulo la lee (`core/config.py:101` sólo consulta `VICTORIA_DATA_DIR` y deriva la base). Verificado: `config.cargar()` resuelve `data/victoria.db` y los 176 tests pasan.

**Siguiente**: F0b, experimento M1 — medir qué modelo local corre en la 5060 Ti y qué tolera el T490, y de paso el coste de una sesión de estudio típica por Mistral.

---

## 2026-11-06 · F0b · Experimento M1 completado

**Qué se hizo**

- `docs/experimentos/M1-modelo-local.md` (446 líneas): cuatro grupos de medición con `llama-bench` sobre `Qwen3.6-35B-A3B-UD-Q4_K_M.gguf`, más un control de reproducibilidad.
- `providers.yaml`: `local-pc.grande` fijado al modelo real. Añadido bloque `limites_medidos` con el techo interactivo y la regla de TTFT.

**Números medidos**

| Métrica | Valor |
| --- | --- |
| Generación | 38–43 tok/s, plana hasta 32k de profundidad |
| Prefill | ~465 tok/s sostenidos |
| TTFT | ≈ tokens de prompt ÷ 450 segundos |
| Pico de VRAM | 12.589 MiB de 16.311 → **3,7 GiB libres** |
| Mínimo de RAM libre | 0,36 GiB durante el test de 32k |
| Reparto del modelo | 9.447 MiB en VRAM + 12.564 MiB en RAM |

**Hallazgos**

1. **La generación es plana.** Profundizar el contexto casi no cuesta: 40,5 tok/s a 0 y 38,4 a 32k. Un 12 % entre el mejor y el peor caso.
2. **El prefill es el cuello de botella, y es bueno.** El techo interactivo es ~4.000 tokens de prompt (8,8 s de TTFT). A 8k son 17 s; a 32k, 70 s.
3. **La VRAM no es el recurso escaso: la RAM sí.** 12,5 GiB de pesos viven en RAM y dejan 1,5–2 GiB libres en el mejor caso.
4. **`-c 262144` no está validado.** El KV cache a 262k se estima en ~10,6 GiB sobre 20,6 GiB de pesos, contra 31,16 GiB de RAM total. La configuración actual del servidor está en el límite o por encima.
5. **Hay 3,7 GiB de VRAM sin usar.** Bajar `--n-cpu-moe` de 24 movería expertos a la GPU: más velocidad y menos presión de RAM a la vez.

**Decisiones abiertas nuevas**

- Q12: bajar `-c` a 32768 para uso interactivo.
- Q13: probar `--n-cpu-moe` 18–20 en un M1b.
- Q11 reformulada: falta medir el modelo chico del PC (M1b) y el del portátil (L1).

**Pendiente**

- Comparación de coste con Mistral: no medida, requiere llamadas reales a la API.
- L1: modelos del T490. El 35B-A3B no es opción ahí.
- `--presence-penalty 1.5` del script de arranque es contraproducente para tareas de cita literal; debe ser parámetro por plantilla (ADR 006).

---

## 2026-11-06 · M1b · Contexto de 262k validado y comparación con Mistral

**Qué se hizo**

- `docs/experimentos/M1b-contexto-grande-y-mistral.md`: validación del servidor con `-c 262144` y tres llamadas reales a Mistral.
- `docs/DECISIONES_ABIERTAS.md`: Q12 cerrada (se mantiene 262k), Q14 abierta.

**Contexto de 262k: funciona**

| Métrica | Valor |
| --- | --- |
| Tiempo hasta listo | 8 s |
| VRAM cargado | 15.231 MiB de 16.311 |
| Margen de VRAM | **~1.080 MiB** |
| RAM libre mínima | 8,38 GiB (mucho mejor que los 0,36 GiB de M1) |
| `n_ctx_slot` | 262.144 real, sin errores |

El usuario tenía razón: funciona. La diferencia de RAM con M1 se explica porque `llama-server` usa `mmap` y pagina bajo demanda, mientras que `llama-bench` toca todo el modelo. **La RAM no es el límite con esta configuración; la VRAM sí, con ~1 GiB de margen.**

Corrección a M1 §7: la estimación de KV cache a 262k (~10,6 GiB) era pesimista. El incremento real de VRAM fue +2.660 MiB.

**El modelo razona**

Con `max_tokens: 8` devuelve `content: ""` y todo el presupuesto en `reasoning_content`. Los tokens de pensamiento consumen presupuesto antes de la respuesta. Refuerza el ADR 006 §5: modelo chico para clasificar y enrutar, grande sólo para razonar.

**Mistral: los tres modelos responden**

| Modelo | Latencia | Prompt tok | Generados |
| --- | --- | --- | --- |
| `mistral-large-latest` | 7,50 s | 3.644 | 700 |
| `zai-glm-5-3-flash` | 4,96 s | 3.606 | 700 |
| `deepseek-v4-1-flash-1017` | **2,05 s** | 3.715 | 523 |

Coste verificado sólo para GLM 5.3 Flash: **~0,00089 $ por llamada**. Una sesión de estudio de diez consultas cuesta menos de un céntimo. El coste no es factor de decisión.

El modelo externo es **más de cuatro veces más rápido al primer token** que el local (2,05 s contra 8,8 s) y no consume VRAM ni RAM.

**Tensión detectada (Q14)**

D8 dice que Study usa Mistral; Q3 clasifica el vault del máster como `private`. Con las dos, el router bloquearía Study. Tres salidas posibles, ninguna obvia. Recomendación: reclasificar el vault del máster a `internal`.

**Pendiente**

- Medir si los modelos **citan** en vez de parafrasear. Es la regla dura 5 y no se midió: la prueba fue un resumen.
- Precio y calidad de `mistral-large-latest` y `deepseek-v4-1-flash-1017`.
- Q13 (`--n-cpu-moe` reducido), Q11 (modelo chico del PC), L1 (T490).

---

## 2026-11-06 · Q14 cerrada · Clasificación por carpeta

**Decisión del usuario**

No hay contenido privado en el vault, salvo el TFM. Vault del máster a `internal`; `TFM/` en `private`.

**Qué se cambió**

- `vaults.yaml`: techo del vault del máster `private` → `internal`. Añadido `clasificacion_por_carpeta` con las cinco carpetas declaradas y `TFM: private`.
- `docs/adr/005-registro-de-vaults.md`: enmienda de la regla 5. La clasificación sigue al contenido, no al contenedor. Precedencia: techo del vault → carpeta → nota. Una carpeta sólo puede bajar el techo; una carpeta no declarada no se indexa.
- `04_VAULT_OBSIDIAN.md` §5: una nota sin frontmatter **hereda** la clasificación de su carpeta, en lugar del default `private` por nota.
- `docs/DECISIONES_ABIERTAS.md`: Q14 cerrada, Q3 marcada como sustituida.

**Por qué se cambió el default por nota**

Con `private` por nota, Study sobre el máster quedaba bloqueado salvo etiquetar cientos de apuntes a mano: usable en teoría, inútil en la práctica. El fallo cerrado se mueve al punto que importa, la declaración explícita de carpetas. Una carpeta no declarada no se indexa y no sale a ningún proveedor.

**Consecuencia que queda visible**

`Prácticas/` está en `internal` y contiene `CV`. Si se quiere excluir, es una línea en `vaults.yaml`. No se cambió sin preguntar.

**Estado**: Study desbloqueado para F2. Quedan 7 preguntas abiertas (Q2, Q5–Q11, Q13).

---

## 2026-11-06 · Conjunto de evaluación y línea base

**Qué se hizo**

- `docs/eval/recuperacion.jsonl`: 20 casos verificados sobre tres asignaturas reales (12 `literal`, 4 `parafrasis`, 4 `ausente`). Cada caso lleva la fuente, el encabezado exacto y las claves que deben aparecer en el pasaje citado.
- `scripts/eval_recuperacion.py`: runner de sólo stdlib. Modos `--verify-only`, `--rescore` y ejecución contra `local` o `mistral`. Cuatro criterios: A referencia, B fundamento, C respuesta, D sin referencia inventada.
- `docs/eval/LINEA_BASE.md`: comandos, tabla caso por caso y lectura.

**Línea base**

| Modelo | Puntaje | Media | Total |
| --- | --- | --- | --- |
| Local (Qwen3.6-35B-A3B) | **20/20** | 42,0 s | 841 s |
| GLM 5.3 Flash | **20/20** | **3,3 s** | 66 s |

**Corrección de una lectura propia**

La primera pasada dio local 20/20 y GLM 16/20, y se leyó como que GLM perdía por no citar una negativa. **Era un artefacto del criterio A, que no debía aplicarse a casos ausentes.** Exigir una cita para aprobar una prueba cuyo propósito es detectar invención crea el incentivo que produce referencias falsas. Se reemplazó por el criterio D: una negativa sin referencia pasa; una negativa que cite otra fuente falla. Con eso, los dos modelos puntúan 20/20.

**Hallazgos del set**

- Los dos modelos **se niegan correctamente** en los cuatro casos ausentes y **ninguno inventa una referencia**. Es la prueba que importa y la pasan los dos.
- La diferencia real es latencia (42 s contra 3,3 s) y consumo de recursos, no corrección.
- Tres claves eran frágiles y se reemplazaron: dos LaTeX que una respuesta correcta puede no reproducir, y una que aparecía en el encabezado y se regalaba al citar.
- **Dos archivos de Herramientas no tienen encabezados markdown** (`Tema 7 Inferencia Estadística`, `Tema 8 Estimación por intervalos`): no se pueden citar y quedaron fuera del set. El indexador tendrá el mismo problema en F2.

**Privacidad**

`docs/eval/resultados-*.json` contienen el razonamiento completo del modelo citando apuntes reales. Se añadieron a `.gitignore`: el resumen versionado es `LINEA_BASE.md`, los crudos se quedan en local.

**Commits**

Rama `feat/f0-fundacion`, cinco unidades de trabajo:

```
7d87ab2 docs: import initial VictorIA project package
c1dc766 docs: add agent audit, architecture decisions and open questions
251e61b chore: add repository skeleton and configuration
15be6ad feat(eval): add retrieval evaluation set and runner
f0abe69 docs: record local model experiments M1, M1b and M1c
```

**Pendiente**

- El commit del set pesa 1.321 líneas, de las cuales 1.067 son el runner. Es el más pesado de la rama y conviene revisarlo aparte.
- F0b restante: L1 (modelos del T490), T1 (Telegram), UI1 (tokens), D1 (Designer), S1 (Open Notebook sin Docker).
- Poner encabezados a los dos temas de Herramientas que no tienen.

---

## 2026-11-06 · F1 · Primera rebanada vertical: el clima funciona

**Qué se hizo**

F1 no se construyó como un core abstracto, sino como una **rebanada vertical** con un módulo real dentro. Si el contrato del ADR 003 no aguanta un módulo de clima, no va a aguantar diez.

| Archivo | Qué es |
| --- | --- |
| `core/config.py` | Carga `.env`, `vaults.yaml`, `providers.yaml`. Expande `${VAR}`. Nunca imprime secretos |
| `core/db.py` | SQLite con WAL, `schema_version` y transacciones explícitas |
| `core/module.py` | El contrato del ADR 003, con validación que falla cerrado |
| `modules/registry.py` | El único archivo a tocar para añadir o quitar un módulo |
| `modules/weather/service.py` | Open-Meteo con celda de rejilla gruesa y caché de 3 h |
| `modules/weather/module.py` | El módulo, cumpliendo el contrato |
| `app.py` | Shell FastAPI. No conoce ningún módulo por su nombre |
| `ui/` | `tokens.css` + tres plantillas |
| `tests/test_weather.py` | 12 tests |

**Resultado**: `uvicorn app:app --port 8000` sirve la previsión real de Espartinas a 7 días, con lluvia y viento, en HTML y en JSON.

**Desviación declarada**: **no se usa React en F1.** HTML server-rendered con los tokens del ADR. React + Vite añade un segundo servidor, un paso de build y `node_modules` para una rebanada que tiene que probar el contrato. Entra cuando haya una pantalla que lo justifique.

**Dos bugs que sólo aparecieron al ejecutar**

1. **SQLite cruzando hilos.** FastAPI ejecuta los endpoints síncronos en un pool de hilos, y una conexión SQLite no se puede usar desde otro hilo. Arreglado con un proveedor de conexión: una por consulta.
2. **Firma de `TemplateResponse`.** Starlette moderno quiere `request` como primer argumento. Con la firma vieja, el error era `TypeError: unhashable type: 'dict'`, que no dice nada.

Los tests pasaban con los dos bugs presentes. Sólo aparecieron al levantar el servidor. Es la razón por la que la verificación funcional no es opcional.

**Privacidad del clima**

Se piden coordenadas de **rejilla gruesa** (`37.4,-6.1`, ~11 km), no las exactas. La previsión es la misma y no se revela dónde vive el usuario. Caché de 3 horas: una consulta cada tres horas, no una por visita. Open-Meteo no pide clave ni registro.

**Pendiente de F1**

- Backups y simulacro de restauración (regla dura 9).
- Router de proveedores con la suite de tests de fuga (ADR 002).
- Captura por Telegram sobre el arnés de T1.
- `docs/AÑADIR_MODULO.md`, escrito probando la receta con este módulo.

---

## 2026-11-07 · Backups con simulacro de restauración

**Qué se hizo**

- `core/backup.py`: crear, verificar, rotar y restaurar.
- `scripts/backup.py`: CLI con `--crear`, `--verificar`, `--listar`, `--restaurar`.
- `tests/test_backup.py` (13 tests) y `tests/test_config.py` (9 tests).

**Qué se respalda y qué no**

- **Sí**: la base operativa `data/victoria.db`. Es el único dato original que no vive en ningún otro sitio.
- **No**: `.env`. Contiene claves en texto plano y las claves se regeneran. Una copia de secretos es más riesgo que comodidad.
- El vault son archivos, y ya lo cubren Syncthing y Git. Los índices son derivados y se reconstruyen (ADR 001).

**La regla que hace útil el módulo**

Una copia no cuenta hasta que se restauró. `--crear` **verifica siempre** lo que acaba de crear: integridad, tablas y conteos contra el original. Una copia que no pasa no se anuncia como buena.

**Cuatro bugs, y dos sólo aparecieron al ejecutar**

1. **SQLite cruzando hilos** (al levantar el servidor): FastAPI usa un pool de hilos y una conexión SQLite no cruza. Arreglado con proveedor de conexión.
2. **Firma de `TemplateResponse`** (al levantar el servidor): Starlette quiere `request` primero. El error era `unhashable type: 'dict'`.
3. **Variable de entorno vacía** (al correr el backup): `VICTORIA_DATA_DIR=` vacío devuelve `""`, no el default, y `Path("")` es `.`. La base y los backups acabaron en la raíz del repo.
4. **Comparación invertida** (al escribir el test): `clasificacion_de` devolvía la clasificación del vault cuando la carpeta era más restrictiva. `TFM` salía `internal` en vez de `private`.

El cuarto es el más serio: era un fallo de privacidad silencioso, y lo encontró un test escrito para fijar el modelo del ADR 005, no la ejecución.

**Resultado real**

```
master: techo=internal
   Asignaturas            -> internal
   TFM                    -> private
   LocalLlmHub            -> None   (no se indexa)
```

**Pendiente**

- Backup del vault por Git antes de operaciones masivas (`04` §7).

**Cerrado el 2026-11-07**: la tarea **VictorIA Backup** quedó registrada (diaria a
las 20:00) y ejecutada a mano una vez: copia nueva, verificada, rotación a 7.
Se corrigieron dos ajustes que la volvían inútil en este equipo:
`StartWhenAvailable` estaba apagado (si el PC está apagado a las 20:00, la copia
se salta sin avisar) y la tarea se detenía al pasar a batería (cortar una copia
a mitad deja un archivo a medias). Cómo recrearla: `docs/CONFIGURACION.md`.

---

## 2026-11-07 · Router de proveedores con fallo cerrado

**Qué se hizo**

- `core/router.py`: el guard de privacidad del sistema.
- `tests/test_router.py`: 43 tests, sin red y sin claves reales.
- `docs/router.md`: API, esquema de la tabla, ambigüedades resueltas.
- `app.py`: la tabla `router_tool_call_log` se crea al arrancar y el router aparece en `/estado`.

**Las seis barreras, en orden de fallo**

| Si… | Entonces |
| --- | --- |
| La clasificación es desconocida o está vacía | Se trata como `private` |
| Es `private` y el procesador no es local | Se rechaza, sin llamada |
| Es `internal` y el procesador no infiere en la UE | Se rechaza |
| El proveedor no admite el nivel | Se rechaza, no se degrada |
| Un campo del payload es más restrictivo que el pedido | Se bloquea el envío completo |
| El proveedor elegido no tiene clave | Se rechaza, no cae a otro |

**Los tests que más importan**

- `private` con externos configurados: rechazo y **cero llamadas HTTP, cero sondeos**.
- Escalado que no persiste: el siguiente pedido sin el flag vuelve a rechazarse.
- `solo_pregunta` no arrastra el contexto: el texto del contexto no aparece en el cable.
- Un campo `private` dentro de un payload `public` bloquea el envío entero.
- El registro guarda **sólo el hash**, nunca el payload. Los rechazos se registran con hash vacío.

**Ambigüedades que resolvió el worker**

Ocho puntos que los ADR no fijan, todos resueltos del lado restrictivo y documentados en `docs/router.md` §10. Los tres que conviene revisar:

1. **`public` prefiere lo local**: coste cero y no sale del domicilio. No lo pide ningún ADR.
2. **El escalado no salta la comprobación de payload mixto**: el ADR 002 dice «se bloquea el envío completo» sin excepciones. Un payload mixto se corrige en el origen.
3. **Se registran también los rechazos**, con hash vacío. Da el contador de intentos que el dashboard necesita sin guardar huella de un payload que nunca salió.

**Pendiente**

- `TransporteHTTP` sólo está probado por construcción: nunca se ejercitó contra un `llama-server` ni contra Mistral reales.
- El etiquetado `[FUENTE: ...]` de los fragmentos inyectados es responsabilidad del armado de contexto, no del router (ADR 006 §3).

## 2026-11-07 · Finance completo, y después Finance como Tricount

**Qué se hizo**

- `core/money.py`: importes en enteros, reparto por mayor resto, redondeo explícito.
- `core/ids.py`: UUIDv7, ordenable por tiempo.
- Diez tablas, seis triggers, servicio, web y bot (`/gasto`, `/debe`), presupuesto mensual por categoría y deudas personales.
- Rediseño posterior: el grupo compartido pasa a ser la pantalla principal (`/modulo/finance`) y lo personal se mueve a `/modulo/finance/personal`.

**Las cuatro trampas que costaron tiempo**

| Trampa | Qué pasó |
| --- | --- |
| `CHECK (sum(split) = amount)` | **Imposible en SQLite**: un CHECK es por fila y no admite subconsultas. La invariante vive en seis triggers con estado borrador/cerrado |
| `with conn:` | No cierra, sólo hace commit. Dejaba un descriptor abierto sobre la base toda la vida del proceso |
| Borrado suave + `UNIQUE` | Un registro borrado sigue ocupando la clave. Toda tabla con las dos cosas necesita una función que reviva |
| Sumar monedas distintas | El resultado es plausible y falso. Apareció tres veces |

**Lo que se decidió, no lo que se programó**

- Una deuda personal es **un préstamo, no un gasto compartido**: se modela aparte.
- El reparto entre participantes elige quiénes, y la liquidación busca el mínimo número de transferencias.
- **El céntimo se redondea en pantalla, nunca en el dato.**

**Pendiente**

- Probar Finance con datos reales: cuentas, categorías y deudas de verdad. Sigue sin hacerse.

## 2026-11-07 · Markets: la cartera sale de las operaciones

**Qué se hizo**

- Las posiciones no se guardan: se derivan de las operaciones, con coste medio ponderado (decisión, no obviedad: FIFO es más caro y no es lo que se usa para fondos en España).
- Precios de Yahoo, tipos de cambio del BCE, importación de posiciones desde un script.
- Pantalla de cartera con tabla de posiciones, actualización de precios y asignación de ticker.

**Los tres arreglos que salieron de usarla**

1. `actualizar()` usaba `Decimal` sin importarlo: cualquier cartera con precios lanzaba `NameError` justo en la línea que guarda la valoración del día. La API respondía 500 y no se guardaba nada. Lo destapó un test escrito por otro motivo.
2. Un ticker que no existe devolvía el texto crudo de Yahoo. Ahora sugiere los tickers parecidos que ya funcionan en la cartera, sin salir a la red: `difflib` contra lo que el usuario ya tiene asignado.
3. La página pedía un ticker sin explicar qué es. Ahora dice qué es, qué significa el sufijo del mercado y dónde buscarlo.

**Pendiente**

- La tabla de posiciones todavía formatea con `float`. La composición ya se calculó en `Decimal`; la tabla no.

## 2026-11-07 · El proyecto en GitHub, y la revisión nativa que se atascó

**Qué se hizo**

- Repositorio privado `Grimauldus-7/VictorIA`, PR #1 mergeado, `main` publicado.
- La trampa del squash: los commits de la rama no llegan a `main` con su SHA, así que cualquier referencia a ellos deja de servir.

**La revisión nativa, que es la parte que vale**

- Un candidato de 2.629 líneas **sí** se puede revisar: corrió entero con las lentes en `gemini-3.8-flash` (135 KB de prompt cada una). La conclusión anterior —«hay un techo de tamaño»— era falsa: el problema era el proveedor, no el tamaño.
- Las lentes se rutean en `config/gentle-ai/models.json`, **no** en `subagents.json`. Reiniciar el host no arregla lo que nunca se lee.
- Dos defectos de la herramienta, con informe en `docs/reportes/`: `ABANDON` es inejecutable (la fachada exige `input` como string y el esquema acepta objeto) y `START` devuelve `replayed` con un linaje viejo **ignorando el `baseRef` pedido**, mientras `inspect` ofrece uno nuevo. Sobrevive al reinicio: es estado nativo.

**Pendiente**

- Publicar los dos informes como issues. No hay `gh` instalado.

## 2026-11-08 · El clima, de lista a vista del día

**Qué se hizo**

- Tres rondas de diseño antes de tocar código, y el usuario eligió en el canvas las dos veces.
- Escenas de **línea fina** en SVG: hay imágenes sin fotos remotas, sin claves y sin gradientes ni brillos.
- Tarjetas por día que se abren en su sitio con `<details>`/`<summary>`: **cero JavaScript**.
- La tarjeta abierta ocupa la rejilla y se vuelve la vista del día: franja de 24 horas con temperatura y lluvia sobre la misma escala, más amanecer, atardecer, sensación, humedad, ráfaga y UV.
- Al pasar la flecha o enfocar una hora: `15 h · 80 % · 1,2 mm`. Sin JavaScript: celda enfocable con `aria-label` y tooltip en CSS.

**Lo que hubo que cambiar en los datos**

El módulo sólo pedía agregados diarios. Se amplió la petición a Open-Meteo con `precipitation_probability_max`, `sunrise`, `sunset`, `uv_index_max`, `wind_gusts_10m_max` y las series horarias de temperatura, probabilidad, precipitación, sensación, humedad y ráfaga. Un valor ausente es `None`, nunca `0`: un cero es una afirmación que el dato ausente no sostiene. Una caché vieja degrada a `None` en vez de romper.

**Las dos lecciones de operación**

1. **Primero reiniciar, después limpiar la caché.** Al revés, el proceso viejo repuebla la caché con el payload viejo y parece que el código no funciona.
2. **El proceso vivo no recarga módulos.** Las plantillas Jinja sí se releen; el Python no. Cualquier cambio en `modules/` exige reiniciar.

**Pendiente**

- En táctil el tooltip depende de `:focus`; funciona, pero no hay hover. Un tooltip que siga al dedo necesitaría JavaScript.

---

## 2026-11-08 · La portada no espera a la red

**Qué se hizo**

- La portada dejó de salir a internet. Medido con la red colgada y la caché vacía: **7 ms** (antes podía llegar a ~20 s).
- Los tipos del BCE se guardan en `markets_tipo_cambio`. El camino normal de la cartera ya no depende de que el BCE conteste: **2 ms** con los tipos guardados.
- `previsión(refrescar=False)` y `cartera(refrescar=False)` son el contrato de la portada: leen lo guardado y no consultan. Las pantallas de módulo siguen refrescando.
- Plazos de red a 4 s (eran 10 s en Open-Meteo y 20 s en el BCE).
- Lo que se sirve viejo se dice: «Previsión del 6 nov» en vez de «Hoy», y «Tipos del BCE del 1 ene» junto al total.

**Por qué**

La portada es la pantalla que se abre todos los días. Una landing que tarda 20 s porque la red se colgó no es una landing: es una espera. Y el arreglo no es un timeout más corto —eso sólo acorta la espera—, es que la portada no tenga nada que esperar.

**Lo que no cambia**

- La pantalla del clima y la de cartera sí refrescan: caché fresca, o consulta, o estado vacío con el motivo. Una previsión de hace una semana no se hace pasar por fresca ahí.
- Sin tipos guardados no se asume 1:1: el total sigue siendo `None` y la pantalla lo dice.
- 533 tests en verde (10 nuevos). Comprobado contra el servidor real: 52 ms con caché vieja, 11 ms con tipos de enero y una posición en USD.

**Decisión**

Guardar los tipos del BCE no inventa nada: el BCE publica una vez al día. Lo que sí habría sido inventar es un total convertido con un cambio de hoy que no existe.

---

## 2026-11-08 · Dos propuestas de alcance: F6 y F5

**Qué se hizo**

- `docs/propuestas/F6-reader-tts.md` y `docs/propuestas/F5-trading-agents.md`. Propuestas, no tareas: nada se implementa hasta que se elija.
- Una corrida de investigación sobre repos de más de 100 estrellas para los dos frentes, con estrellas y licencias verificadas aparte.
- `DECISIONES_ABIERTAS.md`: **Q14** (modelo de privacidad de F5, **bloqueante**) y **Q15** (cómo obtiene el texto el Reader).

**La decisión que cambió el rumbo de F6**

El roadmap ya decía «Reader + TTS con **Kokoro**» y Q7 lo daba por hecho. La investigación propuso Piper, así que hubo que comprobar el dato: Piper migró a `OHF-Voice/piper1-gpl` con **GPL-3.0** y el `rhasspy/piper` original quedó **archivado** en octubre de 2025. Kokoro es **Apache-2.0**, 82 M de parámetros, y con `kokoro-onnx` no arrastra torch: RTF 0,12 en CPU (8× tiempo real), primer audio a 1,4 s, 934 MB de pico. Gana en las tres dimensiones que importan acá.

Dos advertencias quedaron escritas antes de empezar: **int8 no es gratis** —en CPUs sin VNNI el RTF pasa de 0,27 a 1,26 y deja de ser tiempo real— y **las tres voces en español son latinoamericanas**, no de España.

**El bloqueo de F5**

El informe proponía alimentar al agente con «posiciones públicas». No existen: Cartera es `private` y el router falla cerrado. Quedaron tres modelos —sólo datos públicos, LLM local, híbrido— y la propuesta por defecto es el primero, porque es el único que no obliga a decidir antes un modelo local. **F5 no arranca hasta que eso se elija.**

**Lección de método**

Un subagente de investigación puede traer datos correctos y una recomendación equivocada: los repos y las estrellas estaban bien; lo que falló fue no leer el roadmap del propio proyecto, que ya tenía el motor decidido. **Antes de investigar afuera, leer lo que el proyecto ya decidió.** Y cuando una recomendación contradice una decisión previa, verificar el dato que la sostiene —la licencia de Piper cambió y eso no estaba en ningún resumen— en vez de aceptar la nueva.
