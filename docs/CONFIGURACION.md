# VictorIA · Configuración

Referencia de todas las variables de entorno y archivos de configuración.

## Por qué existe este documento

La plantilla `.env.example` no se puede mantener desde el agente: la política de
seguridad del entorno de trabajo bloquea la escritura de rutas de entorno
(`.env*`), porque son el lugar donde viven secretos. En lugar de sortear esa
restricción, la plantilla vive acá y se copia a mano.

**Para crear el archivo**: copiar el bloque de la sección siguiente a un archivo
llamado `.env` en la raíz del proyecto. En Notepad, el nombre va **entre
comillas** (`".env"`) para que Windows no le agregue `.txt`.

## Plantilla

```bash
# VictorIA · Variables de entorno
# Este archivo NO se versiona (regla dura 2). .gitignore ya lo excluye.

# --- Rutas ------------------------------------------------------------------
# Raíz del proyecto. Vacío = directorio actual.
VICTORIA_HOME=

# Datos operativos y derivados (SQLite, índices, logs).
# Relativa al proyecto. .gitignore ya excluye data/.
VICTORIA_DATA_DIR=./data

# Modelos locales. Artefactos descargables, nunca versionados (ADR 006).
VICTORIA_MODELS_DIR=C:\models

# --- Proveedores de IA (ADR 002) --------------------------------------------
# La configuración de modelos, procesadores y clasificación vive en
# providers.yaml. Aquí van sólo las claves. Vacío = proveedor deshabilitado.
MISTRAL_API_KEY=
GEMINI_API_KEY=
GROQ_API_KEY=
OPENROUTER_API_KEY=

# --- Captura (T1) -----------------------------------------------------------
# Token del bot de Telegram, de @BotFather. Sin él, Capture no arranca.
TELEGRAM_BOT_TOKEN=
# user_id autorizados, separados por coma. Vacío = cualquiera que encuentre
# el bot puede escribirle.
TELEGRAM_WHITELIST=

# --- Aplicación -------------------------------------------------------------
VICTORIA_ENV=dev
VICTORIA_LOG_LEVEL=INFO
```

## Variables

| Variable | Obligatoria | Default | Para qué |
| --- | --- | --- | --- |
| `VICTORIA_HOME` | No | directorio actual | Raíz del proyecto |
| `VICTORIA_DATA_DIR` | No | `./data` | SQLite operativo, índices, logs. Fuera del control de versiones |
| `VICTORIA_MODELS_DIR` | Sí | — | Modelos locales (`.gguf`). Fuera del repositorio |
| `MISTRAL_API_KEY` | Para `internal` | — | Único procesador admitido para datos `internal` |
| `GEMINI_API_KEY` | No | — | Sólo datos `public` |
| `GROQ_API_KEY` | No | — | Sólo datos `public` |
| `OPENROUTER_API_KEY` | No | — | Sólo datos `public`: la ruta decide el procesador |
| `TELEGRAM_BOT_TOKEN` | Para Capture | — | Token del bot, de @BotFather |
| `TELEGRAM_WHITELIST` | Recomendada | — | `user_id` autorizados, separados por coma |
| `VICTORIA_ENV` | No | `dev` | `dev` · `prod` |
| `VICTORIA_LOG_LEVEL` | No | `INFO` | `DEBUG` · `INFO` · `WARNING` · `ERROR` |

### Variables eliminadas

- **`VICTORIA_DB_PATH`**: redundante. La ruta de la base operativa se deriva de
  `VICTORIA_DATA_DIR`. Dos fuentes para el mismo dato es una fuente de bugs de
  configuración.

## Archivos de configuración

| Archivo | Contenido | ¿Se versiona? |
| --- | --- | --- |
| `.env` | Claves y rutas de esta máquina | **No** |
| `providers.yaml` | Proveedores, procesadores, modelos admitidos, escalado | Sí |
| `vaults.yaml` | Vaults registrados, rutas, clasificación, exclusiones | Sí |

La regla de "un solo lugar para cada cosa": las claves en `.env`, los proveedores
en `providers.yaml`, los vaults en `vaults.yaml`. Ninguna de esas tres cosas se
reparte por el código.

## Cómo leen las claves los scripts

Los scripts del proyecto cargan el `.env` de la raíz por sí mismos, con dos reglas:

1. **El entorno real gana.** Si la variable ya está definida en la shell, no se
   sobreescribe. Sirve para probar con otra clave sin editar el fichero.
2. **Nunca se imprime un valor.** Como mucho, su longitud.

No hace falta `export` en la shell. El token va en `.env` y listo.

## Backup diario

`scripts/backup_diario.bat` crea, verifica y rota la copia de `data/victoria.db`.
Lo lanza el Programador de tareas de Windows, no el servidor: una copia que
depende de que la app esté corriendo no es una copia.

Tarea registrada: **VictorIA Backup**, diaria a las 20:00, usuario interactivo.

| Ajuste | Valor | Por qué |
| --- | --- | --- |
| Iniciar si se perdió el inicio | Sí | Si el PC estaba apagado a las 20:00, corre al encenderlo. Sin esto la copia se salta en silencio y nadie se entera. |
| Iniciar con batería | Sí | El portátil trabaja con batería. |
| Detener con batería | No | Cortar una copia a mitad deja un archivo a medias, que es justo lo que la verificación existe para evitar. |

Recrear la tarea en otra máquina (PowerShell):

```powershell
$a = New-ScheduledTaskAction -Execute "<ruta>\scripts\backup_diario.bat"
$t = New-ScheduledTaskTrigger -Daily -At 20:00
$s = New-ScheduledTaskSettingsSet -StartWhenAvailable `
     -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "VictorIA Backup" -Action $a -Trigger $t -Settings $s
```

Cada corrida deja su resultado en `data/backups/backup.log`, que termina en `OK`
o en `FALLO`. Un `FALLO` significa que la copia se creó pero no pasó la
verificación: no cuenta como copia.

## Notas de seguridad

1. **Ninguna clave real en el repositorio.** `.gitignore` excluye `.env`,
   `.env.local` y `*.local.yaml`.
2. **Un proveedor sin clave queda deshabilitado**, no en error. El sistema
   arranca igual.
3. **La clasificación no se configura acá.** Se declara en el punto de origen
   del dato y se verifica contra `providers.yaml` (ADR 002).
