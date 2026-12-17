# VictorIA — briefing para un juicio externo

Documento autocontenido: quien lo lea no necesita el repositorio. Está escrito para que
alguien de fuera —una IA o una persona— opine con fundamento, incluida la parte incómoda.
Los números son reales, medidos el 23-11-2026.

## 1. Qué es

**VictorIA** es un asistente personal modular, privado y principalmente local: un único
usuario (su autor), en un PC de escritorio que está encendido buena parte del día, sin VPS
y sin servidores en la nube. Reúne en un solo sitio lo que hoy está repartido en cinco
aplicaciones: captura de información (enlaces, PDFs, fotos), segundo cerebro en Obsidian,
ayuda de estudio, diseño visual de proyectos, finanzas personales, mercados y trading.

Tres objetivos declarados por el autor, en su orden: **(1) aprender construyendo**,
(2) ahorrar tiempo de estudio y organización, (3) tener un lugar donde una idea se
convierta en un proyecto visible antes de escribir código.

La regla que ordena todo lo demás: **la IA es una capa opcional** sobre módulos que
funcionan sin ella. Si el modelo cae, la aplicación sigue sirviendo.

## 2. Cómo está construido

| Pieza | Qué es |
| --- | --- |
| Backend | Python 3.11, FastAPI + Uvicorn, 57 rutas |
| Vistas | Jinja2, HTML servido desde el proceso, CSS propio con tokens |
| Datos | SQLite en WAL, esquema versionado con migraciones aditivas idempotentes |
| Config | YAML (`providers.yaml`) + `.env` para claves |
| IA | Router propio con perfiles y clasificación de privacidad; cadena de respaldo a proveedores gratuitos |
| Local | `kokoro-onnx` para voz (82M, fp32), `trafilatura` para extraer texto de enlaces, `pypdf`, Pillow para imágenes |
| Canal | Telegram (bot propio, polling) como puerta de entrada desde el móvil |
| Tests | 80 ficheros, **1767 pruebas verdes** y 1 roja que es del autor |

Tamaño: **173 ficheros Python, 73.264 líneas**. Los más grandes: `app.py` (3.866),
`modules/trading/service.py` (3.381), `modules/finance/service.py` (1.934),
`core/telegram.py` (1.547).

### Módulos

`capture` · `designer` · `finance` · `markets` · `papers` · `reader` · `trading` ·
`tutor` · `weather`, sobre un `registry.py` que los declara en un solo sitio.

**No pesan lo mismo, y eso cambia el diagnóstico:**

| Módulo | Líneas | Ficheros de test | Lectura |
| --- | --- | --- | --- |
| `trading` | 7.486 | 20 | El corazón real del proyecto, y el más verificado |
| `markets` | 2.433 | **2** | Mucha superficie y poca red: es el desequilibrio más visible |
| `finance` | 2.383 | 9 | Gastos, bien cubierto |
| `papers` | 1.443 | 1 | Biblioteca de PDFs |
| `capture` | 1.162 | 1 | Captura: el camino que se usa a diario |
| `reader` | 846 | 2 | Voz y lectura |
| `weather` | 624 | 1 | Clima |
| `tutor` | 472 | 1 | Estudio |
| `designer` | 421 | 2 | Diseño de proyectos |

Los tres primeros suman **12.302 líneas (71%)**; los otros seis, 4.968. Y el reparto de
tests es desigual: `trading` tiene 20 ficheros para 7.486 líneas y `markets` tiene 2 para
2.433. Donde un error cuesta dinero está la red; donde sólo cuesta un dato raro, no.

### Core

`acceso` (auth) · `agenda` · `backup` · `config` · `db` · `guardia` · `ids` · `logos` ·
`module` · `money` · `preferencias` · `recordatorios` · `router` · `telegram`.

## 3. Qué funciona hoy, de verdad

- **Bandeja de Telegram**: los mensajes que llegan al bot se guardan antes de despachar,
  se clasifican y se ven en una pantalla propia, con miniatura real del enlace
  (`og:image`), vista previa del texto, fecha legible y sin URLs crudas. Los adjuntos
  (fotos, documentos) guardan su `file_id` para poder pedirlos después.
- **Mercados y cartera**: mapa de posiciones con logos, consejo sobre la cartera y debate
  entre modelos. El consejo de cartera está clasificado como **privado** y no sale a APIs
  gratuitas.
- **Cadena de IA gratuita**: Groq → OpenRouter → Gemini, con los identificadores de modelo
  verificados y un test que impide que entre un proveedor de pago.
- **Recordatorios**: dos fechas por recordatorio (cuándo avisa y cuándo vence), hora de
  España/Madrid con horario de verano, y una tarjeta PNG con la agenda del día para no
  mandar diez mensajes.
- **Backups** y migraciones que no pierden datos: hay tests que las prueban contra una base
  anterior con filas dentro.

Lo que **no** está: el «cerebro» que clasifica y propone de forma autónoma (Hermes Agent),
la escritura en el vault desde el asistente, la integración de calendario, WhatsApp, y el
envío de la tarjeta por Telegram (se dibuja, todavía no sale del PC).

## 4. Las decisiones que no se negocian

1. **Local primero.** Lo que se pueda hacer en el equipo, se hace en el equipo. La nube es
   una excepción justificada, nunca el camino por defecto.
2. **Un solo dueño del canal.** Un solo proceso hace `getUpdates` y un solo escritor de la
   bandeja: dos pollers del mismo bot se pelean por el `offset`. Si un agente externo lee,
   **lee lo guardado**; no compite por el canal.
3. **El vault es fuente de verdad y el agente sólo propone.** Capturar es del módulo de
   captura; el agente sugiere dónde va cada cosa.
4. **Proveedores intercambiables** detrás de un router, con clasificación de privacidad por
   dato. Lo privado no va a APIs gratuitas donde el proveedor pueda entrenar.
5. **Un fallo se dice, no se inventa.** Si el modelo local duda, la fila queda
   `sin_clasificar` y se ve; nunca se rellena con una suposición silenciosa.
6. **Nada de coste recurrente** si hay alternativa gratuita. WhatsApp quedó fuera por eso,
   aunque sea el canal que el autor usa a diario.

## 5. Deudas y grietas conocidas

- **`app.py` con 57 rutas y 3.866 líneas.** Es el fichero que más crece y el que nadie
  revisa entero.
- **Un CSS crítico sin versionar**: el bloque de la bandeja vive en `ui/static/app.css`,
  que el autor está rediseñando y no está en git. En un clon limpio esa pantalla sale sin
  estilo. Es riesgo real de pérdida, no cosmético.
- **Una rama de 63 commits y 55.855 líneas** sin entregar: hay que trocearla en rebanadas
  revisables, y eso todavía no se hizo.
- **Un test rojo** en la suite, del propio autor, que se dejó a propósito.
- **Dependencia de proveedores gratuitos** que cambian sin avisar: en dos semanas, un
  modelo pasó a 404 («no longer available to new users») y otro a 503 por demanda.
- **Nueve módulos abiertos** con un presupuesto declarado de 8–10 h/semana.
- **Sin revisión externa aplicada todavía**: hay un intento de revisión nativa que se cayó
  por un 503 del proveedor y quedó sin veredicto.

## 6. Lo que necesita juicio

No busco ánimo: busco un veredicto con razones. Estas son las preguntas que de verdad
están abiertas, ordenadas por lo que me quita el sueño:

1. **¿Tres módulos grandes y seis pequeños, o nueve iguales?** Con 8–10 horas a la
   semana, `trading`+`markets`+`finance` son el 71% del código mientras `designer`,
   `tutor`, `weather`, `reader` y `papers` suman 3.800 líneas entre todos. ¿Los seis
   pequeños son el proyecto o son aficiones que compiten por el mismo tiempo? Si tuvieras
   que congelar tres hoy, ¿cuáles y con qué criterio?
2. **¿`app.py` con 57 rutas es una deuda que hay que pagar ya, o se paga sola?** ¿Dónde
   está el punto en que un fichero así deja de ser cómodo y empieza a frenar?
3. **¿El canal debe ser Telegram para siempre?** Es gratis, no tiene riesgo de baneo y ya
   funciona. La alternativa (WhatsApp por un dispositivo vinculado) es lo que el autor usa
   a diario, pero pone su número en riesgo. ¿Vale la pena? ¿Y el «asistente» debería tener
   canal propio o vivir dentro de una app de mensajería que no controla?
4. **¿La IA opcional es una virtud o una excusa para no decidir?** Todo módulo tiene su
   camino sin modelo. Eso lo hace robusto y también lo deja a medio camino entre
   «aplicación» y «asistente».
5. **¿Qué se puede borrar sin que el autor lo note?** Un proyecto personal acumula cosas
   que nadie usa. ¿Cómo lo detectarías sin instrumentar la aplicación entera?
6. **¿Este proyecto enseña lo que dice enseñar?** El objetivo número uno es aprender
   construyendo. ¿Se aprende más escribiendo 73.000 líneas o cerrando un módulo hasta que
   sea aburrido de tan terminado?
7. **¿Qué haría un ingeniero senior en la primera semana?** Con acceso al repo y sin
   permiso para reescribir: ¿qué tres cambios, en qué orden y por qué?
8. **¿Hay un fallo de diseño de fondo que no estoy viendo** y que dentro de un año será
   caro? Nómbralo aunque duela.

## 7. Cómo leer lo que hay

- Documentos de intención: `01_DEFINICION_PROYECTO.md`, `02_ADENDA_v2.md`,
  `06_ROADMAP_Y_BACKLOG.md`.
- Auditoría previa: `auditoria/VictorIA_Auditoria_consolidada_2026-11-03.md`.
- Estructura del vault: `04_VAULT_OBSIDIAN.md`. Estilo de la interfaz: `03_UI_ESTILO_APPLE.md`.
- Trabajo en curso: `odd/tasks/*.md`, con specs numeradas y log de decisiones.

Un aviso para el lector: en esos documentos hay etiquetas de evidencia —**[V]**
verificado, **[C]** dato de terceros, **[I]** inferencia, **[P]** conocimiento previo sin
re-verificar, **[R]** recomendación, **[U]** dicho por el usuario—. Están puestas a
propósito: no todo lo que dice el repo está comprobado, y quien opine debería distinguir
lo que leyó de lo que supone.
