# VictorIA · Decisiones abiertas

Última revisión: 2026-11-08

Nota de la revisión del 2026-11-08: **Q2 se está usando en su propuesta por defecto** —las
posiciones entraron por script, no por API de Kraken— y sigue abierta hasta que el usuario
decida. Q6, Q7, Q8 y Q10 también siguen en su valor por defecto, sin cambio. Q9 (licencia)
cambia de contexto: el repositorio ya es privado en GitHub y la licencia sigue sin decidirse.

Cada entrada tiene una **propuesta por defecto**. Mientras el usuario no decida, se avanza con la propuesta y se anota como tal. Nada de esta lista bloquea la Fase 0a.

## Pendientes de decisión del usuario

| ID | Decisión | Propuesta por defecto | Impacto | Bloquea |
| --- | --- | --- | --- | --- |
| **Q2** | ¿Origen de las posiciones de Markets: CSV manual o API de Kraken de sólo lectura? | CSV manual primero; API después si el CSV se queda corto. **En vigor por defecto desde 2026-11-07** | Medio | F4 (Markets) |
| **Q11** | ¿Qué modelo chico sirve `local-pc` y cuál `local-laptop`? El `grande` ya está decidido por M1 | Un denso ≤ 8B que quepa entero en VRAM y libere RAM en el PC. L1: 1,5–4B Q4_K_M para el T490 | Medio | F1 (router) |
| **Q13** | ¿Se baja `--n-cpu-moe` de 24 para mover expertos a la GPU libre? M1 midió 3,7 GiB de VRAM sin usar | Probar 18–20 en un M1b: más velocidad y menos presión de RAM | Medio | F1 (tuning) |
| **Q6** | ¿El móvil usa Syncthing (fork comunitario) o sólo Telegram? | Sólo Telegram. Menos piezas móviles que mantener | Bajo | F1 (Capture) |
| **Q7** | ¿TTS Kokoro en el portátil o sólo en el PC? | Sólo en el PC. El T490 no tiene margen para modelo grande + TTS | Bajo | F6+ (Reader) |
| **Q8** | ¿Fitness entra en el roadmap o se corta? | F6+, después de que el dashboard sea usable a diario | Bajo | Nada |
| **Q9** | ¿Licencia del repositorio? | Repo privado; licencia a decidir cuando haya código que compartir | Bajo | Nada |
| **Q10** | ¿Idioma de la interfaz? | Español en UI y documentación; inglés en identificadores y código | Bajo | F1 (UI) |
| **Q15** | ¿Reader descarga la URL o recibe el HTML pegado? Ver `docs/propuestas/F6-reader-tts.md` | Descarga, con User-Agent propio y plazo corto, igual que el clima | Bajo | Nada |

Las decisiones de alcance de cada propuesta están numeradas **P1–P5** (F6) y **P6–P10**
(F5) dentro de su documento. Acá sólo suben las que bloquean una fase o cambian un contrato
compartido.

## Decisiones cerradas

| ID | Decisión | Fecha | Dónde consta |
| --- | --- | --- | --- |
| **C2** | Roadmap: Opción B (Study y Designer antes que Finance), **con Finance antes que Designer** | 2026-11-06 | `docs/AUDITORIA_AGENTE.md` §1 |
| **C8** | Se eliminan fechas y horas del roadmap. Clases de tamaño S/M/L/XL y puertas por demo | 2026-11-06 | `docs/AUDITORIA_AGENTE.md` §1 |
| **Q14** | F5 usa el **modelo A**: el agente ve tickers, precios e indicadores, nunca cantidades ni el total. Proveedor: **Mistral**, que ya sirve `internal` y `public`. Si el informe tiene que hablar de la cartera, hace falta un LLM local (modelo B), y eso no está decidido | 2026-11-08 | `docs/propuestas/F5-trading-agents.md` |
| **C9** | Fase 0 se parte en F0a (entorno, repo, ADRs, plantillas) y F0b (un experimento por sesión) | 2026-11-06 | `docs/AUDITORIA_AGENTE.md` §1 |
| **D1** | Tres planos de datos; el portátil reconstruye en vez de migrar; detección de conflictos de Syncthing | 2026-11-06 | `docs/adr/001-tres-planos-de-datos.md` |
| **D2** | Router de IA con clasificación declarada, fallo cerrado y suite de fuga como primer artefacto de F1 | 2026-11-06 | `docs/adr/002-router-de-ia-fallo-cerrado.md` |
| **D3** | El dashboard es la espina; los módulos son enchufables y removibles | 2026-11-06 | `docs/adr/003-dashboard-como-espina.md` |
| **D4** | Testing por riesgo (dinero y privacidad con tests de tabla y propiedades) + conjunto de evaluación de recuperación | 2026-11-06 | `docs/adr/004-testing-por-riesgo-y-evaluacion.md` |
| **D5** | TradingAgents fuera del producto. Experimentos aislados con presupuesto duro de tokens y salida a informe | 2026-11-06 | `docs/AUDITORIA_AGENTE.md` §4 (P-03) |
| **D6** | Dos vaults registrados en `vaults.yaml`, no fusionados. Rutas por variable de entorno. Un vault ausente se saltea con aviso. Citas con prefijo de vault. El portátil es el origen del conocimiento; el PC es la autoridad operativa | 2026-11-06 | `docs/adr/005-registro-de-vaults.md` |
| **Q1** | Vaults identificados y sincronizados: `master` en `~/Documents/OBSIDIAN PORTATIL`, `general` en `~/Documents/OBSIDIAN CEREBRO` | 2026-11-06 | `docs/adr/005-registro-de-vaults.md` |
| **Q3** | ~~El vault del máster es `private`~~ **Sustituida por Q14 el 2026-11-06**: pasa a `internal` con `TFM/` en `private`. Fine-tuning descartado; contexto preparado por tarea en `prompts/` | 2026-11-06 | `docs/adr/006-contexto-por-tarea-y-escalado.md` |
| **Q4** | La clasificación se decide por **procesador**, no por origen del modelo. `internal` sólo por Mistral con `endpoint: eu`. DeepSeek y GLM admiten `internal` a través de Mistral en la UE; por OpenRouter quedan en `public` | 2026-11-06 | `docs/adr/002-router-de-ia-fallo-cerrado.md` (corrección) |
| **D8** | Study usa Mistral de momento, con `endpoint: eu`. El modelo local queda como alternativa a medir en el experimento M1 | 2026-11-06 | `docs/BITACORA.md` |
| **D9** | Inferencia remota en la LAN: el portátil usa la GPU del PC cuando está en la red de casa, con clave de API, lista blanca de redes y fallback al modelo local. `private` pasa a significar «no sale de los dispositivos del usuario» | 2026-11-06 | `docs/adr/007-inferencia-remota-lan.md` |
| **Q12** | Se mantiene `-c 262144`. M1b lo validó: carga en 8 s, `n_ctx_slot = 262144` real, sin errores. Margen de VRAM ~1 GiB | 2026-11-06 | `docs/experimentos/M1b-contexto-grande-y-mistral.md` |
| **Q14** | Vault del máster a `internal`; `TFM/` en `private`. La clasificación pasa a declararse por carpeta, con herencia para notas sin frontmatter y fallo cerrado en carpetas no declaradas | 2026-11-06 | `vaults.yaml`, `docs/adr/005-registro-de-vaults.md` (enmienda) |
| **Q5** | **Study y Knowledge diferidos sin fecha.** NotebookLM cubre hoy el estudio con mejor calidad de la que alcanzaríamos en semanas. Queda como implementación futura posible. El set de evaluación y las plantillas se conservan | 2026-11-06 | `docs/experimentos/S1-open-notebook.md` |
| **D10** | **F2 pasa a ser el módulo de Clima** de Espartinas (Sevilla): previsión a 7 días, lluvia y viento. Reemplaza a Study como módulo de valor diario | 2026-11-06 | `06_ROADMAP_Y_BACKLOG.md` |
| **D11** | **Reader** (TTS de artículos y noticias) y **Reader IA** (comprensión de papers con Understand-Anything) son dos cosas distintas. El primero es F6+; el segundo es el experimento U1, 0,5 d | 2026-11-06 | `06_ROADMAP_Y_BACKLOG.md` |
| **D12** | **Noticias** queda como apartado futuro, dependiente de que Reader funcione | 2026-11-06 | `06_ROADMAP_Y_BACKLOG.md` |

## Supuestos en vigor

Se avanza con estos supuestos. Si alguno resulta falso, se revisa la decisión que depende de él.

- Los ≈150 $ de créditos son opcionales; el sistema funciona sin ellos (`V1`).
- Mistral es el único procesador para datos `internal`, siempre con `endpoint: eu` (`V2`, verificado 2026-11-06).
- Qwen3.6-35B-A3B es viable en 16 GB de VRAM; si no, se baja de tamaño (`V4`).
- Los dos vaults están accesibles desde el PC vía Syncthing (`Q1`, cerrada).
