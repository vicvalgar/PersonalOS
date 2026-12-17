# Que el bot esté siempre escuchando

## Por qué `/start` no arranca nada

Telegram no empuja: alguien tiene que preguntar. Ese alguien es la aplicación, con
`getUpdates`. Si la aplicación está apagada, nadie pregunta y el `/start` se queda en la
cola hasta que Telegram lo descarta, **a las 24 horas**. Un bot apagado no puede oír la
orden de encenderse.

Corolario: todo lo que mandes con la aplicación cerrada se pierde, y **no deja rastro en la
base**. Por eso «la mayoría no me los pillaba» y la bandeja sólo tenía diez filas.

## Opción 1 · Que el PC se encienda solo (la más simple, cero nube)

En la BIOS/UEFI, buscar una de estas dos y activarla:

- **Restore on AC Power Loss** / *Power On after Power Failure*: si se corta la luz, al
  volver arranca solo.
- **RTC Alarm** / *Wake on RTC*: el equipo se enciende a una hora fija. Por ejemplo, 8:00.

Y en Windows, que la aplicación arranque al iniciar sesión (opción 2). Resultado: el equipo
se enciende a las 8:00, la aplicación arranca, el bot empieza a escuchar. Sin VPS y sin
nube.

## Opción 2 · Arrancar la aplicación al iniciar sesión

1. `Win + R` → `shell:startup` → Enter.
2. Crear un acceso directo a `scripts\victoria_siempre.bat` en esa carpeta.

O con el Programador de tareas, que es más robusto porque permite reintentos:

```
schtasks /create /tn "VictorIA" /tr "\"%CD%\scripts\victoria_siempre.bat\"" /sc onlogon /rl limited /f
```

El log queda en `data\logs\victoria.log`. Si el puerto está ocupado, ahí se ve.

**Importante:** `onlogon` arranca cuando **inicias sesión**, no cuando el equipo enciende.
Si el PC se reinicia solo y nadie inicia sesión, la aplicación no arranca. La alternativa es
un servicio de Windows (con `nssm` o `sc`), que corre sin sesión pero necesita permisos de
administrador.

## Opción 3 · Encenderlo desde el móvil (Wake-on-LAN)

Si el equipo está en la misma red, un paquete mágico lo enciende. Requiere activar WoL en la
BIOS y en la tarjeta de red, y otro dispositivo encendido en la red que lo mande. **No
funciona por internet** sin abrir un puerto o usar una VPN, y eso ya es exponer la casa.

## Opción 4 · Un buzón en la nube (GitHub u otro)

La idea de usar un repo como intermediario es viable, pero conviene saber qué cuesta:

- **Alguien tiene que escuchar igual.** Un workflow de GitHub Actions con `schedule` puede
  hacer `getUpdates` y commitear los mensajes. Pero el cron de Actions es *best effort*: se
  retrasa minutos, y en un repositorio sin actividad los workflows programados **se
  desactivan solos**. No es un buzón en tiempo real.
- **Dos consumidores se pelean por el `offset`.** Si el PC y el Action hacen `getUpdates`
  del mismo bot, uno se lleva los mensajes del otro y los pierde. Haría falta un dueño único
  con relevo explícito (por ejemplo, el Action sólo actúa si el PC lleva X horas sin latir).
- **Privacidad**: todo lo que pase por ahí sale de tu PC y queda en la nube de GitHub. Un
  repo privado lo limita; no lo hace local.
- **Contradice el principio**: lo que se gana en disponibilidad se pierde en soberanía.

Sirve como red de seguridad si el equipo puede estar días apagado. No sirve como camino
principal, y no hace falta para el uso normal: con la opción 1 y 2 el bot está vivo de día.

## El límite que no se puede negociar

Telegram descarta los updates pendientes **después de 24 horas**. Ninguna configuración
local lo evita: si el equipo está apagado más de un día, esos mensajes no existen. La única
forma de no perderlos es que algo los recoja antes — o sea, la opción 4.

## Sin BIOS y sin nube: vigilar que la aplicación esté viva

Si no querés tocar la BIOS, el caso que de verdad ocurre es otro: **el equipo encendido con
la aplicación cerrada o caída**. Eso se resuelve desde Windows, sin firmware ni nube.

```
schtasks /create /tn "VictorIA-vigilante" ^
  /tr "powershell -ExecutionPolicy Bypass -WindowStyle Hidden -File \"%CD%\scripts\vigilar_victoria.ps1\"" ^
  /sc minute /mo 5 /rl limited /f
```

Cada cinco minutos comprueba si el puerto responde; si no, arranca la aplicación y lo anota
en `data\logs\vigilante.log`. Si ya está corriendo **no hace nada**, que es lo importante:
dos instancias pelearían por el offset de Telegram y una perdería mensajes.

Con esto, mientras el equipo esté encendido, el bot está escuchando. Y como Telegram guarda
los updates **24 horas**, apagar el equipo por la noche no pierde nada: al arrancar por la
mañana, los mensajes de la madrugada están ahí.

## El límite de las 24 horas, y el rescate que ya tenés

Si el equipo pasa **más de un día apagado**, esos mensajes no existen para el bot: Telegram
los descartó. Ningún script local lo evita, y un buzón en la nube exigiría quedarse con el
canal entero (ver «Por qué un webhook no se puede sumar al polling»).

Pero el buzón que hace falta ya existe: **tu chat de Telegram**. Los mensajes siguen ahí,
en el historial. Reenviarlos al bot cuando el equipo esté encendido los procesa como
nuevos. Es manual, es gratis, no toca la BIOS y no manda nada a la nube.

## Por qué un webhook no se puede sumar al polling

La Bot API tiene dos formas de entregar: `getUpdates` (el bot pregunta) o `setWebhook`
(Telegram empuja a una URL). **Son excluyentes.** Activar el webhook apaga el polling.

Y dos procesos haciendo `getUpdates` del mismo bot tampoco conviven: el primero que llama
se lleva los updates y adelanta el `offset`. No hay lectura sin consumo.

De ahí las únicas formas de tener un buzón en la nube:

1. **Mover el canal entero a la nube.** El webhook recibe, guarda en un repo y el PC lee el
   repo. Funciona, pero la nube pasa a ser la puerta de entrada: todo sale de tu equipo.
2. **Un bot distinto para el buzón.** Técnicamente limpio y sin pelea de `offset`, pero
   tendrías que acordarte de escribirle a otro bot cuando el equipo esté apagado.
3. **Relevo por latido.** El Action sólo actúa si el PC lleva horas sin dar señales. Es el
   más frágil de los tres, y el cron de GitHub no es puntual.
