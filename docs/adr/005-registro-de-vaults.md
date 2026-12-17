# ADR 005 · Registro de vaults: el portátil es el origen del conocimiento

Fecha: 2026-11-06 · Estado: aceptado · Complementa ADR 001

## Contexto

El usuario tiene **dos vaults de Obsidian**, y los dos nacen en el portátil:

| Vault | Ruta | Estado | Contenido actual |
| --- | --- | --- | --- |
| **Máster** (`master`) | `~/Documents/OBSIDIAN PORTATIL` | Sincronizado con Syncthing | `Adjuntos/`, `Asignaturas/` (8 asignaturas), `LocalLlmHub/`, `Notas Sucias Generales/`, `Prácticas/`, `TFM/` |
| **Segundo cerebro** (`general`) | `~/Documents/OBSIDIAN CEREBRO` | Sincronizado con Syncthing (2026-11-06) | `Bienvenido.md`, `Libros.md` |

`04_VAULT_OBSIDIAN.md` §2 fija la regla correcta: **no se reestructura lo existente.** VictorIA se adapta al vault y sólo añade convenciones y una carpeta de sistema.

Esto obliga a corregir un encuadre. El ADR 001 se titulaba «PC como autoridad», lo que sugiere que el portátil es de segunda. No lo es:

- **El portátil es el origen del conocimiento.** Ahí se escribe, ahí se estudia.
- **El PC es la autoridad operativa**: cola de trabajos, logs, `tool_call_log`, base de datos, backups.

No es una contradicción: es la separación de planos del ADR 001, dicha con las palabras correctas.

## Decisión

### El vault es una fuente registrada, no una ruta hardcodeada

Un solo archivo de configuración, `vaults.yaml`, declara los vaults conocidos:

```yaml
vaults:
  - nombre: master
    ruta: "${USERPROFILE}/Documents/OBSIDIAN PORTATIL"
    perfil: knowledge-lite
    clasificacion: private
    incluir: [Asignaturas, TFM, Prácticas, Notas Sucias Generales, Adjuntos]
    excluir: [.obsidian, .stfolder, LocalLlmHub]

  - nombre: general
    ruta: "${USERPROFILE}/Documents/OBSIDIAN CEREBRO"
    perfil: full
    clasificacion: internal
    incluir: []
    excluir: [.obsidian, .stfolder]
```

Reglas:

1. **Las rutas se expanden desde variables de entorno** (`${USERPROFILE}`, `${HOME}`). Nunca rutas absolutas literales en el repositorio: tienen que funcionar igual en el PC y en el portátil.
2. **Un vault registrado que no está presente en este dispositivo se saltea con aviso**, no es un error. El portátil puede no tener el vault general sincronizado todavía, y el PC podría no tener el del máster en algún momento.
3. **Un índice unificado, con procedencia.** El indexador itera los vaults registrados y construye un solo índice, pero cada resultado sabe de qué vault viene.
4. **Las citas llevan prefijo de vault**: `master:Asignaturas/Fundamentos de Big Data/tema3.md#MapReduce`. Dos vaults pueden tener la misma ruta relativa, y una cita sin procedencia es ambigua.
5. **La clasificación se declara por vault como techo, y por carpeta como valor efectivo.** Enmienda del 2026-11-06: la clasificación sigue al contenido, no al contenedor. Reglas de precedencia, de más restrictiva a menos:
   - El **techo del vault** es el máximo permitido: ninguna carpeta ni nota puede clasificarse por encima.
   - Cada **carpeta** declara su clasificación en `clasificacion_por_carpeta`. Una carpeta sólo puede **bajar** el techo, nunca subirlo.
   - Una **carpeta no declarada no se indexa**: no puede salir a ningún proveedor. Ese es el fallo cerrado del diseño.
   - Una **nota sin frontmatter hereda** la clasificación de su carpeta.
   - Una **nota con frontmatter sólo puede bajar** la de su carpeta.

   Motivo del cambio: con el default `private` por nota, Study sobre el máster quedaba bloqueado salvo que se etiquetaran cientos de apuntes a mano. Con la herencia por carpeta, el fallo cerrado se mueve al punto que importa —la declaración explícita de carpetas— y el sistema sigue siendo usable. Estado actual: vault del máster `internal`, con `TFM/` en `private` por decisión del usuario (Q14).
6. **Añadir un vault es una entrada más en el YAML**, nunca un cambio de código. Un tercer vault (trabajo, lectura) no toca el indexador.

### Exclusiones

Del vault del máster, según `04_VAULT_OBSIDIAN.md` §3:

- `.obsidian/`, `.stfolder/` — configuración y marcador de sincronización.
- `LocalLlmHub/chats/` — historial de un plugin de IA local: ruido y posible contenido privado.
- `.sync-conflict-*` — no se indexan nunca. VictorIA se niega a indexar mientras existan y los lista como tarea a resolver (ADR 001).

### Bandeja de entrada

**No se crea una carpeta nueva.** La bandeja de entrada del vault del máster ya existe: `Notas Sucias Generales/` (`04` §3). Cada vault usa su propia bandeja declarada en `vaults.yaml`; el del máster apunta a la que ya tiene.

### Sincronización

Los dos vaults usan el mismo `.stignore` mínimo:

```
.obsidian/workspace.json
.obsidian/workspace-mobile.json
.obsidian/cache
.trash
.stfolder
```

Son la causa más frecuente de conflictos basura en Obsidian + Syncthing. Si en el futuro aparecen problemas de plugins entre dispositivos, la alternativa es excluir `.obsidian/` entero y configurar Obsidian por separado en cada máquina.

## Alternativas consideradas

- **Fusionar los dos vaults en uno.** Descartada: viola la regla de no reestructurar lo existente, y mezcla dos ciclos de vida distintos (el del máster termina con el máster; el general es permanente).
- **Rutas absolutas en el código o en la configuración.** Descartada: rompe la portabilidad entre PC y portátil, que es una regla dura de la auditoría.
- **Un solo vault con dos carpetas de primer nivel.** Descartada por la regla de no reestructurar. Además impide políticas de sincronización distintas por vault.
- **Indexar sólo el vault del máster.** Descartada: deja fuera el vault que va a crecer durante años.
- **Fallar si un vault registrado no está presente.** Descartada: convierte una situación normal (dispositivo sin sincronizar) en un error que bloquea el arranque.

## Consecuencias

**A favor**

- Añadir un vault es configuración, no código.
- Las citas son inequívocas aunque dos vaults compartan rutas relativas.
- El portátil y el PC pueden tener conjuntos distintos de vaults sin romper nada.
- Se respeta la estructura existente del usuario, que era una regla dura.

**En contra**

- El índice tiene que llevar la procedencia en cada documento. Coste bajo, una columna.
- `vaults.yaml` es configuración por dispositivo: si el portátil tiene rutas distintas, hay que ajustarlo ahí. Se mitiga con expansión de variables de entorno.
- Dos vaults implican dos `.stignore` y dos políticas de exclusión que mantener. Coste bajo y acotado.
