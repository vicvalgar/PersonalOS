# El buzón de la nube (Worker)

El receptor de `odd/tasks/buzon-nube.md` (T1, specs S3 y S8): Telegram empuja cada
mensaje acá, el Worker lo escribe en el repo privado `personalos-inbox` —un fichero
JSON por mensaje— y contesta «guardado». No clasifica, no responde y no piensa: eso
es del PC.

Desde `odd/tasks/clima-nube.md` (T1 y T3) el mismo Worker hace dos cosas más: la
red de seguridad de las 09:30 y el `POST /latido` con el que el PC avisa de que ya
mandó su agenda.

## Por qué un Worker y no un cron

Un cron cada 5 minutos son 288 ejecuciones al día; GitHub Actions factura un mínimo
de un minuto por ejecución y el plan gratuito de un repo privado da 2.000 minutos al
mes. El webhook consume una petición por mensaje, no un despertador (S2).

## Qué necesita

| Secreto / variable | Qué es |
| --- | --- |
| `GITHUB_TOKEN` (secreto) | Token fine-grained con **Contents: Read and write** sobre `personalos-inbox` y nada más |
| `TELEGRAM_SECRETO` (secreto) | El `secret_token` con el que se registra el webhook; sin él el Worker no acepta nada |
| `TELEGRAM_BOT_TOKEN` (secreto) | El token de BotFather, para que el resumen de las 09:30 pueda mandar por `sendMessage` |
| `LATIDO_SECRETO` (secreto) | La cadena del header `X-Victoria-Latido`; sin ella `POST /latido` contesta 500 |
| `CHATS` (secreto) | Los chat ids que reciben el resumen, separados por comas |
| `GITHUB_REPO` (variable) | `owner/personalos-inbox`, en `wrangler.jsonc` |
| `GITHUB_RAMA` (variable) | `main` por defecto |

Ningún secreto se escribe en un fichero de este repo.

## Desplegar

```bash
cd nube
npm install                    # sólo wrangler, para desplegar; el Worker no tiene dependencias
npx wrangler login             # o `cf auth login` si se usa el CLI de Cloudflare
npx wrangler secret put TELEGRAM_SECRETO
npx wrangler secret put GITHUB_TOKEN
npx wrangler secret put TELEGRAM_BOT_TOKEN
npx wrangler secret put LATIDO_SECRETO
npx wrangler secret put CHATS             # "123456789,987654321"
npm test                       # 33 tests, sin red
npx wrangler deploy            # imprime la URL del Worker y registra los crons
```

El despliegue queda en **`https://personalos-inbox.<cuenta>.workers.dev`**. El subdominio
`workers.dev` es de la cuenta de Cloudflare, no del Worker: una cuenta sin él **no publica**
—el `deploy` sube el script y falla con el error 10007— y el Worker queda sin URL pública.

`TELEGRAM_SECRETO` no es el token de BotFather: es una cadena que se inventa uno y que sólo
admite `A-Z a-z 0-9 _ -` (Telegram rechaza el resto con `400: secret token contains illegal
characters`). Tiene que ser **idéntica** a la del `setWebhook`, o el webhook se registra igual y
cada mensaje devuelve 401 sin que nadie se entere.

El repo del buzón necesita al menos un commit en la rama: la API de contenidos no puede
escribir en una rama que no existe, así que un repo vacío contesta 404 y el Worker devuelve 502
para que Telegram reintente —para siempre—.

## Activar el webhook (T5, una sola vez y reversible)

`getUpdates` y `setWebhook` son excluyentes: mientras el PC haga polling, los
updates no llegan al Worker, y al revés (S1).

```bash
# 1. Apuntar Telegram al Worker
curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" \
  -H "content-type: application/json" \
  -d '{"url":"https://personalos-inbox.<cuenta>.workers.dev/","secret_token":"<EL_MISMO_DE_TELEGRAM_SECRETO>"}'

# 2. Comprobar
curl "https://api.telegram.org/bot<TOKEN>/getWebhookInfo"

# 3. Volver atrás (reversible): quitar el webhook y el PC recupera el polling
curl -X POST "https://api.telegram.org/bot<TOKEN>/deleteWebhook"
```

Con el webhook puesto, **el PC tiene que dejar de hacer `getUpdates`**: dos
consumidores del mismo bot se pelean por el `offset` y el que llega primero se
lleva los updates.

## El PC bebe del buzón

`buzon.yaml` en la raíz del proyecto apunta a la carpeta donde está el clon:

```yaml
ruta: "data/buzon"
# traer: "git -C data/buzon pull --ff-only"
```

`modules/buzon/lector.py` lee los `*.json` del **primer nivel** de esa carpeta y es
idempotente por `update_id`. Por eso el Worker escribe en la raíz del repo y nombra
cada fichero `<update_id>.json`: una subcarpeta sería un buzón mudo.

## El resumen de las 09:30 (T1, T3)

Si la PC está apagada, el resumen del tiempo a tres días vista tiene que llegar
igual (S1). A las **09:30 de Madrid** el Worker mira el clima en Open-Meteo para
Linköping y manda **texto plano** —sin tarjeta y sin Markdown, porque el bot no
pone `parse_mode`— con una línea por día: emoji, día de la semana, condición,
máximas y mínimas, probabilidad de lluvia y viento.

**Calla si el PC ya habló** (S2). Antes de mirar el clima lee `latido.json` del
repo del buzón; si trae el día de hoy, no manda nada: la agenda y su tarjeta son
del PC y el diseño no se parte en dos (S4). El PC deja ese latido con
`POST /latido` (header `X-Victoria-Latido`, cuerpo `{"dia":"YYYY-MM-DD"}`), que
el Worker guarda reescribiendo el fichero con el `sha` del que había.

**Sin datos no se afirma nada** (S6): una probabilidad que Open-Meteo no da se
escribe `lluvia sin dato`, nunca `0%`, y si el clima entero falla no se manda
medio resumen.

**Dos crons, un resumen** (S5): en `wrangler.jsonc` hay `30 7 * * *` y
`30 8 * * *`, porque las 09:30 de Madrid son las 08:30 UTC en invierno (UTC+1) y
las 07:30 UTC en verano (UTC+2). El handler compara la hora de Madrid con
`Intl.DateTimeFormat` y descarta el que no sea 09:30, así que hay un solo mensaje
al día, con o sin horario de verano.

## Qué se probó

`npm test` cubre la puerta (método, secreto, JSON, `update_id` entero), el contrato
con el lector (nombre y raíz), el update crudo entero en el fichero, la idempotencia
(409/422 = ya estaba) y que un fallo de GitHub **no** contesta 200, para que
Telegram reintente. La respuesta nunca repite el texto del mensaje ni el token.

`nube/test/matinas.test.js` cubre además las 09:30 a los dos lados del horario de
verano (07:30Z y 08:30Z), que a las 10:30 de Madrid no se mande nada, el silencio
cuando el latido es de hoy, un `sendMessage` por chat con los tres días y sin
asteriscos, `lluvia sin dato` cuando la probabilidad falta, el clima caído, y el
`POST /latido` (200 con su `PUT` a GitHub, 401, 500 y 400).
