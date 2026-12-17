# Plan · Acceso a VictorIA desde el portátil y el móvil

*18 de noviembre de 2026 · Propuesta para decisión. Desarrolla y amplía el ADR 007, que resolvía «el portátil como cliente de inferencia en la LAN». Esto resuelve algo distinto: usar **la app entera** (interfaz, notas, cartera, bandeja) desde otros dispositivos.*

## Estado actual

- El servidor arranca con `python -m uvicorn app:app --host 127.0.0.1 --port 8000` (`iniciar.bat:34`): **sólo escucha en el propio PC**. Desde el portátil o el móvil, ni siquiera en casa, no hay nada que ver.
- No existe autenticación: quien llega a la app, es la app.
- `core/guardia.py` ya contempla servir la app fuera de loopback: añade a la lista de hosts lo que diga `VICTORIA_HOSTS` (`core/guardia.py:47-61`) y rechaza los que no estén declarados. La puerta está diseñada; falta el candado (auth) y abrirla con criterio.
- Los datos viven en el PC y el vault se replica con Syncthing; la base operativa es sólo del PC (ADR 001). Cualquier disposición remota debe respetar eso: **el PC sigue siendo la única autoridad de datos.**

## Las opciones

| | **A · LAN doméstica** | **B · Tailscale (recomendada)** | **C · Túnel Cloudflare** |
|---|---|---|---|
| Qué es | Abrir el 8000 a la red WiFi de casa | VPN de malla gratuita sobre WireGuard; el PC y los otros dispositivos forman una red privada propia, desde cualquier lugar | Túnel saliente hacia la nube de Cloudflare |
| En casa | Sí | Sí | Sí |
| Fuera de casa | **No** (muere al salir del WiFi) | Sí, igual que en casa | Sí |
| Terceros implicados | Ninguno | La VPN es de Tailscale, pero el tráfico va cifrado extremo a extremo (WireGuard); Tailscale no puede leerlo | **Todo el tráfico pasa por Cloudflare**: contradice la regla de `private` (ADR 002) si se usa para datos |
| Abrir puertos del router | No | No | No |
| Trabajo | Bajo | Bajo (instalar en 3 dispositivos, ~20 min) | Medio |
| Riesgo | Cualquiera en la WiFi (invitados, router comprometido) ve y toca todo, si no hay auth | Sólo los dispositivos de la cuenta ven el servidor | Superficie nueva en la nube; depende de un tercero |

La C queda **descartada** para este proyecto: manda los datos por una nube ajena, exactamente lo que la clasificación `private` prohíbe. La A sirve como primer paso pero no cubre el móvil fuera de casa, que es la mitad del encargo. Se recomienda **B, con los pasos de A incluidos** (Tailscale convive con la LAN).

## Prerrequisito único y no negociable: autenticación

Hoy `guardia.py` escribe en su docstring: «Un cliente que no es un navegador —curl, un script— se deja pasar». Es correcto **mientras** sólo escucha en loopback: el atacante ya está dentro de la máquina. En el momento en que la app escucha en la red, esa frase cambia de sentido: cualquier dispositivo de la red —o del tailnet— puede escribir en la base y en el vault sin contraseña.

**P0-auth**, antes de abrir nada:

1. Nueva variable en `.env`: `VICTORIA_TOKEN=<secreto largo>`.
2. Un middleware (el lugar natural es `core/guardia.py`, o otro pegado a él tras `app.py:132`): si falta cookie de sesión válida o cabecera `Authorization: Bearer <token>`, toda ruta responde 403 salvo una sola: el formulario de entrada `GET/POST /entrada` que pide el token y deja una cookie firmada.
3. Si `VICTORIA_TOKEN` está vacío y la app escucha sólo en loopback, todo sigue funcionando como hoy (los tests no cambian). Si escucha fuera de loopback y el token está vacío: **no arrancar** (falla cerrado, igual que `problema_lista_blanca()` del bot).
4. Cookie con `httponly`, `samesite=strict`, y caducidad razonable (~30 días).

Esto es una tarde bien hecha, con tests del patrón de la guardia.

## Pasos de la opción recomendada (B + A)

| Paso | Qué | Dónde |
|---|---|---|
| 1 | **P0-auth** (arriba) | Repo |
| 2 | **P1-9**: sacar `refrescar_telegram` y `anadir_nota` del bucle de eventos (`app.py:735`, `:645`); quitar `async`. En LAN móvil, un refresco largo congela todos los dispositivos a la vez | Repo |
| 3 | Instalar **Tailscale** en el PC, el portátil y el móvil; loguear los tres con la misma cuenta | 3 dispositivos |
| 4 | El PC arranca uvicorn escuchando también en el tailnet. Dos opciones: `--host 0.0.0.0` (exige tener el firewall de Windows con regla de entrada sólo para la interfaz de Tailscale) o segunda instancia `--host 100.x.y.z` (la IP Tailscale del PC). Preferible lo segundo al principio: superficie mínima | `iniciar.bat` (añadir modo LAN) o `iniciar-remoto.bat` |
| 5 | Declarar los hosts admitidos: `VICTORIA_HOSTS=victoria-pc,100.x.y.z,victoria-pc.<tailnet>.ts.net` en `.env`. Sin esto la guardia devuelve 403 en cada POST desde el portátil/móvil | `.env` (ya soportado por `guardia.py:47`) |
| 6 | En el portátil y el móvil: marcar `http://victoria-pc.<tailnet>.ts.net:8000` (el nombre MagicDNS, no la IP: es estable) | Dispositivos |
| 7 | Opcional pero barato: `tailscale serve --bg 8000` da HTTPS con certificado válido (`https://victoria-pc.<tailnet>.ts.net`) sin tocar el código. Recomendable en móvil: evita avisos de «no seguro» | PC |
| 8 | Probar con el móvil fuera del WiFi (datos móviles): debe entrar por la misma URL | Móvil |

Certificado de pruebas, tres ataques que deben seguir dando 403 con la guardia: un `curl` sin `Origin` contra un POST (pasa por diseño, pero debe chocar contra la auth), un POST con `Origin: http://otro-sitio.com`, y un `Host` falso (rebinding).

### Para el arranque cómodo

`iniciar.bat` coge una variable `HOST=127.0.0.1`; añadir arriba un `set "HOST=0.0.0.0"` comentado, o un segundo `iniciar-remoto.bat`, deja la doble forma de arrancar sin tocar el flujo actual. La comprobación del puerto que ya hace el .bat sirve igual.

## Relación con el ADR 007 (que no queda sustituido)

| | Este plan | ADR 007 |
|---|---|---|
| Qué viaja por la red | Sesión del navegador (lecturas y escrituras) | Sólo los prompts de inferencia |
| Dónde corren los datos | En el PC, siempre (igual que hoy) | En el portátil (su copia Syncthing) |
| Fuera de casa | Sí, por la VPN | Sin red: modelo local del portátil |
| Cubre | Interfaz completa | Búsqueda y chat del portátil, offline |

Son complementarios: el portátil con VictorIA abierto es el acceso a *los datos operativos* del PC; el modelo local del portátil sigue siendo el camino para trabajar sin red. La regla 3 del ADR 007 (lista de redes de confianza) aquí se resuelve automáticamente: el tailnet ya ES la lista de redes de confianza.

## Costes y límites a asumir

- **Un servidor más expuesto**: aunque sea dentro del tailnet, es superficie nueva. La auth (paso 1) y no abrir puertos en el router cubren lo esencial.
- **El PC debe estar encendido**: es ya la tónica del proyecto (es la autoridad de datos desde el ADR 001). Wake-on-LAN por Tailscale existe y queda como mejora posterior, igual que en el ADR 007 §6.
- **La UI no está pensada para móvil** (tablas densas de consejo, mosaico de cartera, densidad del lector). Funciona, pero la experiencia móvil pide un trabajo de diseño aparte: no es bloqueante para decidir el acceso, sí para que alguien *quiera* usarla desde el teléfono. Candidato a encargo de diseño propio.
- **Telegram y Syncthing no cambian**: el bucle del bot sigue corriendo en el PC, y el vault sigue replicándose igual. Nada de ese lado se toca.
