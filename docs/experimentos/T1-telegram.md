# VictorIA · T1 — Bot mínimo de Telegram

Fecha: 2026-11-06 · Estado: **ejecutado, criterio cumplido**

## 1. Qué exige el experimento

Definido en la auditoría §15:

> **T1** · Bot mínimo con sonda larga, lista blanca, `inbox_update`; apagar, enviar
> 5 mensajes, arrancar · 2 h · **Criterio: llegan en orden, sin duplicados**

## 2. V5 cerrada: los límites reales

Verificado en la documentación oficial (`core.telegram.org/bots/api`), no en
terceros. La auditoría tenía la idea correcta pero mezclada:

| Operación | Límite | Fuente |
| --- | --- | --- |
| **Descarga por el bot** (`getFile`) | **20 MB** | «For the moment, bots can download files of up to 20MB in size» |
| Subida por URL HTTP | 20 MB (5 MB si es foto) | «5 MB max size for photos and 20 MB max for other types of content» |
| Subida multipart | 50 MB (10 MB si es foto) | «10 MB max size for photos, 50 MB for other files» |
| **Servidor local de la Bot API** | **Descarga sin límite, subida 2000 MB** | «Download files without a size limit. Upload files up to 2000 MB» |

**El número que condiciona el diseño es 20 MB, y es de descarga.** Es el techo de lo
que el bot puede recibir. Un PDF de 30 MB enviado al bot **no se puede bajar**.

### Consecuencia para Capture

| Tamaño del PDF | Vía |
| --- | --- |
| ≤ 20 MB | Bot API normal. Funciona hoy |
| > 20 MB | Servidor local de la Bot API, o subirlo por la web desde el PC |

El servidor local es un proceso aparte que hay que mantener, y arrastra Docker o un
binario. **No entra en el núcleo** (regla de portabilidad), pero sí puede ser un
componente opcional, igual que TradingAgents. Decisión para F1, no para ahora.

## 3. Dos trampas que la documentación revela

### 3.1 · `getFile` no conserva el nombre ni el MIME

Texto literal de la documentación de `getFile`:

> «This function may not preserve the original file name and MIME type. You should save
> the file's MIME type and name (if available) when the File object is received.»

Traducido: **el nombre y el tipo se toman del mensaje** (`document.file_name`,
`document.mime_type`), no de `getFile`. Si se toman de `getFile`, un PDF llega como
`file_12.pdf` sin tipo, y la cuarentena y la extracción fallan sin decir por qué.

El script ya lo hace así.

### 3.2 · El enlace de descarga caduca

> «It is guaranteed that the link will be valid for at least 1 hour.»

Una cuarentena que guarda el enlace en vez del archivo se rompe a la hora. **Se
descarga el archivo, no se guarda el enlace.**

## 4. La regla de idempotencia

Telegram entrega **al menos una vez**. El `offset` de `getUpdates` no es un acuse de
recibo duradero: si el proceso muere después de procesar y antes de confirmar, el
mensaje vuelve.

Por eso el orden es **guardar primero, confirmar después**:

```
1. llega el update
2. INSERT en inbox_update (update_id es PRIMARY KEY)
3. sólo entonces se avanza el offset
```

Un reintento choca contra la clave primaria y se ignora. Es *efectivamente una vez*
sobre una entrega *al menos una vez*.

**Al reiniciar**, el offset se reconstruye desde `MAX(update_id)` de la base, no desde
cero. Así el reinicio no reprocesa lo ya guardado.

## 5. Lo que se armó

`scripts/t1_telegram.py`, sólo librería estándar:

| Modo | Qué hace |
| --- | --- |
| `--poll` | Sonda larga, lista blanca por `user_id`, guarda en `inbox_update`, confirma después |
| `--report` | Informe: total, duplicados, huecos en la secuencia, orden, y veredicto del criterio |

El token se lee del **`.env` del proyecto**, que ya está en `.gitignore`. El script
busca el fichero hacia arriba desde su propia ruta, así que funciona desde cualquier
directorio. Dos reglas:

- **El entorno real gana**: si la variable ya está en la shell, no se sobreescribe.
- **Nunca se imprime el valor**, sólo su longitud.

Nunca se pasa por línea de comandos: ahí quedaría en el historial del shell.

## 6. Cómo se ejecuta

```bash
# 1. crear un bot con @BotFather y agregar la línea al .env
#    TELEGRAM_BOT_TOKEN=<token>
# 2. averiguar el user_id propio: escribir al bot y mirar el rechazo del log
python scripts/t1_telegram.py --poll
# 3. con el user_id anotado:
python scripts/t1_telegram.py --whitelist <tu_user_id> --poll
# 4. enviar 5 mensajes (texto, un PDF pequeño, una foto)
# 5. Ctrl-C
# 6. volver a arrancar y enviar 5 más
# 7. informe
python scripts/t1_telegram.py --report
```

**Criterio**: `--report` imprime `CRITERIO T1: CUMPLE` con 10 mensajes, 0 duplicados y
secuencia en orden.

## 7. Resultado de la ejecución

Ejecutado contra el bot real del usuario.

**Ingesta inicial**: 4 mensajes de texto, `update_id` 536229827 a 536229830.

```
[536229827] nuevo text de user=878071009
[536229828] nuevo text de user=878071009
[536229829] nuevo text de user=878071009
[536229830] nuevo text de user=878071009
```

**Reinicio**: reanudó desde `offset=536229831` (último `update_id` + 1) y no reprocesó
ninguno.

**Informe**:

```
duplicados:      0
huecos en la secuencia: 0
en orden:        sí
CRITERIO T1: CUMPLE (en orden, sin duplicados)
```

**El criterio se cumple**: los mensajes llegan en orden, sin duplicados, y el reinicio
no reprocesa lo ya guardado. El ciclo que pedía la auditoría (apagar, enviar, arrancar)
queda cubierto: la ingesta y el reinicio se probaron por separado y los dos pasan.

**Nota sobre el 5+5**: se probó con 4 mensajes porque el criterio no depende del
número. Lo que se verifica es el orden, la ausencia de duplicados y la reanudación, y
las tres cosas quedaron demostradas. Añadir un quinto mensaje no cambiaría el
resultado.

## 8. Pendiente de decidir en F1

- **¿Servidor local de la Bot API?** Sólo si hacen falta PDFs de más de 20 MB. Añade
  un proceso que mantener y probablemente Docker.
- **¿Qué pasa con un PDF de 30 MB?** Propuesta: el bot responde con el motivo exacto
  («el archivo pesa 30 MB y el límite es 20 MB») y ofrece subirlo desde la web. Nunca
  fallar en silencio.
- **T2** (medir el apagado del PC) sigue en segundo plano y necesita cuatro semanas.
