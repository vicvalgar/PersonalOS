# F6 · Reader + TTS — propuesta de alcance

**Estado: propuesta, sin autorizar.** Nada de esto se implementa hasta que el usuario
elija. No hay documento de tareas ni rama: esto es para decidir, no para construir.

Fecha: 2026-11-08.

## Lo que el roadmap ya dice

- `06_ROADMAP_Y_BACKLOG.md`: «**F6+** | Reader + TTS, Fitness, resto».
- `docs/experimentos/S1-open-notebook.md`: «Los podcasts son F6+ (Reader + TTS con
  **Kokoro**)».
- `docs/DECISIONES_ABIERTAS.md` **Q7**: «¿TTS Kokoro en el portátil o sólo en el PC?».
  Propuesta por defecto: sólo en el PC.
- `docs/DECISIONES_ABIERTAS.md` **D11**: **Reader** (TTS de artículos y noticias) y
  **Reader IA** (comprensión de papers) son dos cosas distintas. El primero es F6+; el
  segundo es el experimento U1.

O sea: el motor ya estaba elegido antes de esta propuesta. Lo que faltaba era el alcance.

## El motor: Kokoro, no Piper

Una corrida de investigación propuso Piper. Se descarta, y conviene dejar por qué, porque
el dato de la licencia cambió y mucha documentación sigue repitiendo el viejo:

| | Kokoro 82M | Piper (`OHF-Voice/piper1-gpl`) | Piper (`rhasspy/piper`) |
| --- | --- | --- | --- |
| Licencia | **Apache-2.0** | GPL-3.0 | MIT, pero **archivado** en oct-2025 |
| Tamaño del modelo | 82 M parámetros | VITS por voz, ~60–90 MB | ídem |
| ¿Necesita torch? | No, con `kokoro-onnx` | No | No |
| Voces en español | 3 (`ef_dora`, `em_alex`, `em_santa`) | varias | varias |

Medido en CPU x86 (fuentes en `docs/referencias/FUENTES_UI.md` cuando se agreguen):

- `kokoro-onnx` fp32: **RTF 0,1234** (unas 8× tiempo real), primer audio a 1,42 s, pico de
  RAM 934 MB.
- `kokoro-onnx` int8: RTF 0,148, primer audio a 1,69 s, 744 MB.

**Dos advertencias que hay que tener escritas antes de empezar:**

1. **int8 no es una mejora gratis.** En CPUs sin VNNI el RTF se degrada de 0,27 a 1,26:
   deja de ser tiempo real. Se usa fp32 salvo que se mida lo contrario en tu equipo.
2. **Las tres voces en español son de pronunciación latinoamericana**, no de España
   (`hexgrad/kokoro#246`). Es el riesgo real de este módulo: si no se entiende, no se usa.

`edge-tts` queda **descartado**: manda el texto a Microsoft. Leer un PDF tuyo o una nota
del vault por ahí es exactamente lo que este proyecto existe para no hacer.

## Lo que entra

1. **Texto → audio, en local.** Nada sale del equipo después de la descarga inicial.
2. **Tres fuentes de texto:**
   - un artículo web, por URL;
   - un PDF local;
   - una nota del vault de Obsidian (el registro de vaults ya existe, ADR 005).
3. **Cola de reproducción**: pausa, velocidad, y retomar donde quedaste después de cerrar
   la app.
4. **Cero JavaScript**, otra vez: `<audio>` nativo y formularios. La posición va en SQLite,
   no en el navegador.

## Lo que NO entra

- **Reader IA** (comprensión de papers con Understand-Anything). Es el experimento U1, otra
  cosa, y D11 ya lo separó a propósito.
- **Podcasts y RSS.** Es un lector, no un agregador.
- **Sincronizar la posición entre el PC y el portátil.** Si algún día hace falta, es otro
  módulo.
- **Clonar voces o entrenar.** Se usan las voces que trae el modelo.
- **Traducir.** Lee lo que ya está escrito.

## Decisiones abiertas

Cada una con propuesta por defecto, para que nada bloquee.

| ID | Decisión | Propuesta por defecto | Bloquea |
| --- | --- | --- | --- |
| **P1** | ¿Kokoro en el portátil o sólo en el PC? (hereda Q7) | Sólo en el PC. El T490 no tiene margen para modelo grande + TTS | Nada |
| **P2** | ¿Cómo se sirve el audio? | WAV por endpoint de FastAPI, con caché en disco por hash del texto | Nada |
| **P3** | ¿La app descarga la URL o recibe el HTML pegado? | Descarga, con User-Agent propio y plazo corto, igual que el clima. La URL sale del equipo; el contenido no | Nada |
| **P4** | ¿Los PDFs se copian al vault o se leen en su sitio? | Se leen en su sitio. Copiar un PDF es duplicar tu biblioteca | Nada |
| **P5** | ¿Se guarda el texto extraído o sólo el audio? | Sólo la referencia y la posición. El texto se vuelve a extraer | Nada |

## Dependencias y coste

Cuatro paquetes nuevos más una descarga de modelo. **Esto es item 5 de la lista de riesgo**
(entorno y dependencias) y va con su propia autorización.

| Paquete | Licencia | Coste aproximado |
| --- | --- | --- |
| `kokoro-onnx` | Apache-2.0 | ligero; no arrastra torch |
| `onnxruntime` | MIT | binario nativo por plataforma |
| `trafilatura` | Apache-2.0 | ~10 MB |
| `pypdf` | BSD-3 | ~4 MB |
| Modelo Kokoro ONNX + voces | Apache-2.0 | **a medir antes de decidir**: cientos de MB en fp32 |

El tamaño exacto del modelo es lo único de esta tabla que no está verificado. Se mide antes
de aprobar la dependencia, no después.

## Riesgos

- **Item 5 (dependencias).** Cuatro paquetes y un modelo. Mitigación: el módulo es removible
  (ADR 003); si se quita, la app sigue.
- **La voz en español.** Riesgo de producto, no técnico. Mitigación: escuchar las tres voces
  en una prueba de una tarde antes de escribir la pantalla.
- **Latencia.** 1,4 s hasta el primer audio en CPU. Aceptable para un párrafo, molesto para
  una palabra. Mitigación: trocear por oraciones y empezar a hablar con la primera.
- **Disco.** Modelo + caché de audio. Mitigación: la caché se rota como los backups.

## Cómo sabemos que funciona

Cada punto se comprueba con material real, no con un fixture:

1. Un artículo real → audio que se entiende.
2. Un PDF real → ídem.
3. Una nota del vault → ídem.
4. Pausar, cambiar velocidad, cerrar la app y volver: retoma donde quedaste.
5. **Con la red desconectada** después de la descarga: sigue funcionando.
6. La app arranca sin el módulo y nada más se rompe.

## Qué nos haría abandonarlo

- Si la voz en español no se entiende. Es el criterio duro.
- Si la latencia hace que no lo uses. Un lector que espera no se usa.

En cualquiera de los dos casos: se borra el módulo y no se insiste. Es un experimento con
criterio de salida escrito de antemano.
