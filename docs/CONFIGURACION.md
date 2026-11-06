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

## Notas de seguridad

1. **Ninguna clave real en el repositorio.** `.gitignore` excluye `.env`,
   `.env.local` y `*.local.yaml`.
2. **Un proveedor sin clave queda deshabilitado**, no en error. El sistema
   arranca igual.
3. **La clasificación no se configura acá.** Se declara en el punto de origen
   del dato y se verifica contra `providers.yaml` (ADR 002).
