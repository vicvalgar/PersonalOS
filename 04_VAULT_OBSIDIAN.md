# VictorIA · Vault de Obsidian

Versión 1.0 · 6-nov-2026

## 1. Situación actual

El usuario tiene **dos vaults**, los dos sincronizados con Syncthing y los dos originados en el portátil:

| Vault | Ruta | Contenido actual |
| --- | --- | --- |
| **Máster** (`OBSIDIAN PORTATIL`) | `~/Documents/OBSIDIAN PORTATIL` | Desarrollado; las capturas del usuario corresponden a este |
| **Segundo cerebro** (`OBSIDIAN CEREBRO`) | `~/Documents/OBSIDIAN CEREBRO` | Sin desarrollar: `Bienvenido.md`, `Libros.md` |

*Resuelto el 2026-11-06. La configuración de vaults vive en `vaults.yaml`; ver `docs/adr/005-registro-de-vaults.md`.*

### Estructura real del vault del máster **[U]**

```
OBSIDIAN PORTATIL/
├─ .obsidian/                  (configuración de Obsidian)
├─ .stfolder/                  (marcador de Syncthing)
├─ Adjuntos/
├─ Asignaturas/
│   ├─ Arquitecturas de Computación…
│   ├─ Computación Big Data en …
│   ├─ Estudio de Casos Prácticos
│   ├─ Fundamentos de Big Data
│   ├─ Herramientas de Análisis E…
│   ├─ Métodos de Clasificación y…
│   ├─ Técnicas de Minería de Dat…
│   └─ Visualización de Datos Ma…
├─ LocalLlmHub/
│   └─ chats/                  (historial de un plugin de IA local)
├─ Notas Sucias Generales/
│   └─ Preguntar bibliografía
├─ Prácticas/
│   ├─ CV
│   └─ Ideas
└─ TFM/
    └─ Apuntes para TFM
```

Nota: los nombres de varias asignaturas aparecen cortados en la captura; el agente debe leer los nombres reales del disco. En la captura se ven **ocho** carpetas de asignatura, no siete.

## 2. Regla principal
**No se reestructura lo existente.** VictorIA se adapta al vault y solo **añade** convenciones y una carpeta de sistema.

## 3. Mapa de carpetas a módulos

| Carpeta | Rol en VictorIA | Notas |
| --- | --- | --- |
| `Asignaturas/<asig>/` | Un «cuaderno» de Study por asignatura | Fuente: apuntes, PDF, diapositivas |
| `TFM/` | Cuaderno de Study + Project Designer | |
| `Notas Sucias Generales/` | **Bandeja de entrada**: la IA propone clasificarlas, el usuario aprueba | `Preguntar bibliografía` es una nota ya existente de este tipo |
| `Prácticas/` | Proyecto «búsqueda de prácticas»: piloto del Project Designer | `Ideas` = semilla de ideas de proyectos |
| `Adjuntos/` | Binarios; indexados por hash, no por contenido de carpeta | |
| `LocalLlmHub/chats/` | **Excluir del índice y de los embeddings** | Ruido y posible contenido privado |
| `.obsidian/`, `.stfolder/` | **Excluir siempre** | Configuración y marcador de sincronización |

## 4. Adiciones propuestas (a validar por el usuario)

```
_victoria/                       (carpeta de sistema, dentro del vault)
├─ plantillas/                   (brief, C4, flujo, ER, roadmap, ADR, ficha de repo)
├─ propuestas/                   (cambios que la IA propone y esperan aprobación)
└─ informes/                     (resúmenes y salidas de agentes)
Proyectos/                       (un subdirectorio por proyecto salido del Project Designer)
Mercados/Informes/               (salidas de TradingAgents; solo en el vault privado)
```

## 5. Convenciones de notas

### Frontmatter mínimo
```yaml
---
tipo: apunte | bibliografia | idea | proyecto | decision | informe
asignatura: <nombre>        # si aplica
estado: borrador | revisado
clasificacion: private | internal | public
fuente: <ruta o URL>        # si aplica
---
```
- Sin frontmatter, la nota **hereda la clasificación de su carpeta**, declarada en `vaults.yaml`. Una nota con frontmatter sólo puede bajarla, nunca subirla. Una carpeta no declarada no se indexa y no sale a ningún proveedor (`docs/adr/005-registro-de-vaults.md`, enmienda del 2026-11-06).
- Enlaces con `[[wikilinks]]`; etiquetas con moderación.
- Una nota, una idea. Los títulos de encabezado sirven de ancla para las citas.

### Citas
Toda respuesta de IA basada en el vault cita `ruta + encabezado` (o documento + página si viene de PDF) y el fragmento literal.

## 6. Sincronización y conflictos
- Syncthing sincroniza **ficheros**, no bases de datos; `.git` no se sincroniza (auditoría 3.5).
- Los índices viven **fuera** del vault.
- Ficheros `.sync-conflict-*`: la UI los lista y ayuda a resolverlos; nunca se borran solos.
- Windows: cuidado con la escritura atómica por renombrado cuando Obsidian o Syncthing tengan el fichero abierto.

## 7. Guardarraíles
- La IA **propone** en `_victoria/propuestas/`; nunca edita notas existentes sin aprobación y comparación por hash.
- Una copia Git local del vault en el PC antes de cualquier operación masiva.
- Ninguna operación borra notas.

## 8. Primeras tareas del agente sobre el vault
1. Leer la estructura real (nombres completos) y confirmar con el usuario cuál es cada vault.
2. Proponer la plantilla de frontmatter y un script de **etiquetado inicial** como propuesta (no aplicar sin aprobación).
3. Definir las reglas de exclusión del indexador (`.obsidian/`, `.stfolder/`, `LocalLlmHub/`, `.sync-conflict-*`).
4. Medir tiempo de reconstrucción del índice (experimento E7 de la auditoría).
