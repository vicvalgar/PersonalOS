# El calendario de la nube (Apps Script)

El puente de `odd/tasks/recordatorios.md` (T6, spec S7). El PC manda por POST lo
que el usuario creó por Telegram y este script lo apunta en Google Calendar. La
dirección es **sólo del PC hacia Google**: no se lee el calendario, no se borra
nada y no hay vuelta. El calendario que el usuario mira en el móvil sigue siendo
el bueno, y borrar un evento en Google **no** borra el recordatorio del PC (L10
deja abierto qué hacer con eso; lo que hay construido es esto).

## Por qué un Apps Script y no OAuth

OAuth exige un proyecto en Cloud, una pantalla de consentimiento y un
`refresh_token` que caduca o hay que rotar; CalDAV ya no acepta contraseña de
aplicación desde el 14-03-2025. El Apps Script es una URL y un token: Google
ejecuta `doPost` con la cuenta del usuario y `CalendarApp` hace el resto. Es un
token compartido, no un secreto delegado: quien tenga la URL y el token escribe
eventos, y por eso ninguno de los dos va al repositorio.

## Desplegar (a mano, una sola vez)

Lo que hace falta: la cuenta de Google donde está el calendario. Nada más —ni
Node, ni `wrangler`, ni Cloudflare—.

1. **Crear el proyecto.** Entrar en <https://script.google.com> y pulsar
   **Nuevo proyecto**. Renombrarlo a «Victoria calendario».

2. **La zona horaria del proyecto.** Menú **Proyecto → Configuración** (⚙), en
   **Zona horaria** elegir **Madrid** — «(GMT+01:00) Madrid». El PC manda
   `2026-12-12T18:00:00` sin zona; el script la interpreta como hora del
   proyecto. Si el proyecto está en otra zona, la entrega se apunta a otra hora.

3. **Pegar el código.** Abrir `Code.gs` de esta carpeta, copiar **entero** y
   reemplazar el contenido de `Código.gs` del proyecto. Guardar (💾).

4. **Las dos propiedades.** Menú **Proyecto → Configuración (⚙) → Propiedades
   del script → Agregar propiedad**:

   | Propiedad | Valor |
   | --- | --- |
   | `CALENDARIO_TOKEN` | una cadena larga que se invente el usuario y no se escriba en ningún otro sitio. Es la contraseña compartida entre el PC y el script |
   | `CALENDARIO_ID` | **opcional**. El id del calendario donde apuntar. Si falta, se usa el calendario por defecto de la cuenta |

   El `CALENDARIO_ID` se copia de Google Calendar: ⚙ **Configuración del
   calendario** → **ID del calendario** (suele acabar en
   `@group.calendar.google.com`, y el de la cuenta es directamente el correo).

5. **Publicar como aplicación web.** **Implementar → Nueva implementación** →
   tipo **Aplicación web** → rellenar:
   - **Descripción**: la que sea, por ejemplo «recordatorios».
   - **Ejecutar como**: **Yo** (la cuenta del calendario).
   - **Quién tiene acceso**: **Cualquier persona**. Sí, «cualquiera»: el POST del
     PC no lleva sesión de Google, y el token es lo que decide quién escribe.
   - Pulsar **Implementar**, autorizar los permisos que Google pida (acceso al
     calendario de esa cuenta) y copiar la **URL de la aplicación web**. Termina
     en `/exec`.

6. **El `.env` del PC.** Dos líneas, en el `.env` de la máquina (ignorado por
   git), con el token idéntico al de la propiedad:

   ```bash
   VICTORIA_GOOGLE_CALENDAR_URL=https://script.google.com/macros/s/AAAA.../exec
   VICTORIA_GOOGLE_CALENDAR_TOKEN=el-token-que-inventaste
   ```

   Sin las dos, o con una URL que no sea `https://`, el PC no intenta nada y la
   confirmación del chat no menciona Google.

7. **Comprobarlo.** Con la app del PC arrancada, `/recordar Trabajo de Historia el
   2026-12-12 a las 18:00` debe contestar terminando en ` · en Google`, y el evento
   tiene que estar en el calendario. Si contesta ` · Google: token incorrecto`, el
   token del `.env` y el de las propiedades no son la misma cadena; si contesta
   ` · Google: sin respuesta`, la URL no está publicada o no hay red.

## Lo que hay que saber

- **El token no va al repositorio.** Ni en `Code.gs`, ni en el README, ni en un
  `.env` de ejemplo. Vive en dos sitios y sólo dos: las propiedades del script y
  el `.env` del PC.
- **Abrir la URL en el navegador no prueba nada**: el script sólo tiene `doPost`,
  así que Google contesta «Script function not found: doGet». Es lo normal.
- **Cambiar `Code.gs` no cambia lo que se sirve** hasta volver a implementar:
  **Implementar → Gestionar implementaciones → ✏ → Versión: nueva versión →
  Implementar**. La URL `/exec` sigue siendo la misma.
- **La respuesta siempre es HTTP 200**, incluso cuando el token está mal: Apps
  Script no permite fijar otro código. El `403` viaja en el cuerpo
  (`{"ok": false, "codigo": 403, "motivo": "token incorrecto"}`) y el PC lo lee
  de ahí. Un `HTTP 403` de verdad viene de Google, no del script.
- **El evento dura 30 min (con `accion`) o 1 h (sin `accion`)**, salvo que
  el recordatorio sea de todo el día (`todo_el_dia: true`).
- **Avisos popup en el móvil (v2)**: en eventos con hora, `Code.gs` borra
  avisos previos que pudieran estar vacíos y añade **dos avisos popup
  explícitos**: por defecto `[0, 15]` (a la hora exacta y 15 min antes), o
  `[0, N]` / la lista pasada en `minutos_aviso`. Los eventos de todo el día
  conservan las notificaciones por defecto del calendario salvo que se pase
  `minutos_aviso`.
- **Acciones soportadas (v2)**: `crear` (por defecto si se omite `accion`),
  `listar`, `mover` y `borrar`.
- **Color por evento (v3)**: `crear` y `mover` aceptan `color` (cadena `"1"` a
  `"11"`, según la paleta `CalendarApp.EventColor` de Google Calendar), y
  `listar` devuelve `color`. Si `datos.color` se omite o no es válido, se deja
  el color por defecto del calendario. `mover` también actualiza `titulo` y
  `descripcion` si se envían.
- **Si no saltan las notificaciones en Android** aunque el evento aparezca en el
  calendario:
  1. Verifica que publicaste la **Nueva versión** de `Code.gs` en
     `script.google.com` (las respuestas de `crear` y `listar` deben incluir
     `"avisos": [0, 15]`).
  2. En la app **Google Calendar** del móvil: **Ajustes → General →
     Notificaciones** activadas y en **Ajustes → Eventos** (tu cuenta) que la
     sincronización y notificaciones estén activas.
  3. En **Ajustes de Android → Aplicaciones → Calendar → Batería**, dejar en
     *Sin restricciones* para que el sistema no retenga alertas en reposo.
- **Una dirección en `modules/agenda`, bidireccional en Hermes (`victoria-cal`)**:
  `modules/agenda/google.py` sólo crea; `victoria-cal` además lista, mueve y
  borra mediante `accion`.
