# Reader + TTS (F6)

Leer en voz alta un artículo, un PDF o una nota del vault, en local. El alcance aprobado
está en `docs/propuestas/F6-reader-tts.md`; este documento es la ejecución de ese alcance.

Estado: **abierto**. T1 cerrada: la puerta pasó con Kokoro `ef_dora`.

## Specs

**S1 — Kokoro, no Piper.** El motor es Kokoro 82M vía `kokoro-onnx`, en **fp32**: int8 es una
regresión en CPUs sin VNNI (RTF 0,27 → 1,26) y deja de ser tiempo real. Voces en español:
`ef_dora`, `em_alex`, `em_santa`. `edge-tts` queda descartado: manda el texto a Microsoft.

**S2 — Tres fuentes de texto.** Un artículo web por URL, un PDF local, y una nota del vault de
Obsidian. Nada más: ni podcasts, ni RSS, ni EPUB.

**S3 — Todo local.** Después de la descarga inicial del modelo, nada sale del equipo. La
extracción y la síntesis ocurren en la máquina.

**S4 — Cola de reproducción con estado.** Pausa, velocidad y retomar donde quedaste, incluso
después de cerrar la app. El estado vive en SQLite, no en el navegador.

**S5 — Cero JavaScript.** `<audio>` nativo y formularios. La misma regla que el resto de la
app: la interacción sale de HTML y CSS.

**S6 — Criterio de abandono escrito de antemano.** Si la voz en español no se entiende, o si
la latencia hace que no lo uses, **se borra el módulo** y no se insiste.

## Tasks

| ID | Specs | Tarea | Ruta | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1, S6 | Puerta de Kokoro: instalar, sintetizar una frase en español, medir RTF y TTFA, y dejar el WAV para que el usuario lo escuche | inline | — |
| T2 | S2 | Extracción de texto: artículo (trafilatura), PDF (pypdf) y nota del vault | worker | — |
| T3 | S3 | Servicio de TTS: texto → WAV con caché en disco por hash | worker | — |
| T4 | S4 | Cola y estado en SQLite: pausa, velocidad, retomar | worker | — |
| T5 | S5 | Pantalla del Reader sin JavaScript | worker | — |
| T6 | S6 | Verificación con material real y cierre | inline | — |

## Log

**L1** (usuario, literal): «Ok sigue, Porque nos lo hablamos ayer que utilicé repositorios de
hija ideas ya restablecidas que podamos usar para nuestro proyecto Como si también quieres
usar elementos gráficos de otros proyectos o quieres que te busque página donde ya viene
código De funciones y demás Para página .»

**L2** (usuario, elección): «Primero las referencias, después decidimos» — investigación
acotada antes de escribir código.

**L3** (usuario, literal): «Ambas porfavor» — las dos propuestas de alcance, F5 y F6.

**L4** (usuario, literal): «1. Ok , 2 Vale 3. usamos mistral al menos para probarlo si es
util» — autoriza subir, autoriza las cuatro dependencias de F6, y cierra Q14 de F5 en el
modelo A con Mistral.

**L5** (decisión de T1, pendiente de la puerta): la investigación externa propuso Piper y el
roadmap del proyecto ya decía Kokoro. Se verificó el dato que sostenía la contradicción: la
licencia de Piper cambió a GPL-3.0 con el sucesor `OHF-Voice/piper1-gpl`, y el `rhasspy/piper`
original quedó archivado en octubre de 2025. Kokoro es Apache-2.0 y `kokoro-onnx` no arrastra
torch. Gana Kokoro.

**L6** (T1 cerrada): **Kokoro `ef_dora`**. Medido en este equipo: descarga 326 MB + 28 MB de
voces, carga 0,85 s, RTF 3,22 (`ef_dora`) a 5,52 (`em_santa`) en frases cortas y **4,9 en
prosa sostenida**. El usuario eligió `dora` sobre `alex` y `santa`. La forma de onda confirma
habla real en las tres: RMS 0,065–0,073, pico 0,56–0,74 sin clipping, variación de energía
0,29–0,33.

Se probaron las alternativas antes de cerrar, y **todas pierden por la misma razón: lo que
suena mejor que Kokoro pide GPU**:

- **Kyutai Pocket TTS** (`lola`, MIT, 100M): instalado y medido de verdad — RTF 7,6, más
  rápido que Kokoro, pero el usuario no lo eligió. Ojo: su log reporta una duración falsa
  (decía 6,56 s de un archivo de 16,36 s), así que no se puede confiar en su salida para
  medir. Y arrastra `torch`, que acá ya estaba pero en una máquina limpia son cientos de MB.
- **Fine-tune castellano** `inferencekey/pocket-tts-spanish-24l-castilian` (CC BY 4.0, 316M):
  su propia ficha lo descarta en CPU — 7,5 s de CPU por segundo de audio, RTF 0,13 — y tiene
  WER 0,079 contra 0,000 del base: gana prosodia y pierde inteligibilidad. Repos *gated*.
- **Piper**: peor en español, confirmado.
- **XTTS v2**: licencia CPML no comercial y Coqui cerrado.
- **Chatterbox**: retirado en agosto de 2026.
- **Orpheus** (6 GB) y **Qwen3-TTS** (3,5 GB): GPU de 8 GB obligatoria.
- **Voces comunitarias de Kokoro en español**: no existen; los repos sólo reempaquetan los
  pesos oficiales v1.0.

Queda anotado como mejora futura y **no** como pendiente: clonar una voz española de dominio
público (LibriVox) sobre el Pocket base. Es otra tarea, con su propia decisión sobre los
derechos de la muestra.

**L7** (T2 y T3 entregados): `modules/reader/service.py` con `extraer_url`, `extraer_pdf`,
`extraer_nota` y `sintetizar`, más 19 tests sin red. Los tres `extraer_*` devuelven siempre
`{titulo, parrafos, fuente, error}` y **nunca levantan**: un fallo es un `error` en español con
`parrafos` vacío, no un documento vacío presentado como éxito. El PDF escaneado se detecta por
«no hay texto extraíble» y se dice. `sintetizar` devuelve el WAV en memoria y **no descarga el
modelo**: si falta, lo dice y para. El motor se cachea una vez por proceso, no una por llamada.

Riesgos que hay que tener presentes en T5:

- `trafilatura` junta todo en un solo bloque cuando la página tiene muy poco texto. La pantalla
  no debe asumir varios párrafos.
- `![[imagen.png]]` se convierte en el texto «imagen.png»: la spec hablaba de wiki-links y no se
  inventó una regla para incrustaciones. A vigilar con notas reales del vault.
- Un PDF con capa de texto basura (una sola línea de OCR malo) pasaría como éxito con esa línea.

**L8** (revisión nativa del commit de T1): aprobada con un hallazgo informativo — `numpy` se
importa en `scripts/variantes_kokoro.py` y en `service._wav`, y no estaba declarado. Corregido
en `requirements.txt`. No reabre la revisión: es trabajo posterior, no un bloqueo.

**L9** (T4 entregado, commit `5044f6a`): tres tablas (`reader_documento`, `reader_parrafo`,
`reader_estado`), seis funciones de estado y la clase `Lector`, registrada en `registry.py`.
La velocidad es **TEXT con dos decimales validados en `Decimal`**, nunca `float`: la misma
regla que el dinero. `avanzar` recorta a `[0, total-1]`. `estado` de un documento sin fila
devuelve párrafo 0 y `"1.00"` **sin escribir nada**: leer no crea estado. `guardar` se niega a
guardar una extracción con `error` o sin párrafos. 29 tests; 583 en la suite.

Límites declarados por el worker, no tapados: `guardar` **no es idempotente** (dos envíos del
mismo formulario crean dos documentos, así que la pantalla tiene que redirigir después del
POST), `origen` es opcional porque las tres `extraer_*` no lo devuelven, y no hay columna de
pausa: la pausa es del `<audio>` nativo y lo que persiste es posición y velocidad.

**L10** (arreglo de seguridad, commit `5c00251`): `extraer_url` pasaba la URL del usuario
directo a `urllib.request.urlopen`, que **acepta `file://`**. `extraer_url("file:///C:/...")`
habría leído un archivo local y lo habría devuelto como artículo. Ahora el esquema se valida en
la entrada, antes de llamar al transporte, y sólo se aceptan `http` y `https`.

Lo encontré leyendo el código, no la revisión: la lente `risk` del commit anterior lo aprobó
**sin hallazgos**. Vale decirlo: la revisión es una mirada de afuera, no una garantía.
