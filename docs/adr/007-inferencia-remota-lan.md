# ADR 007 · Inferencia remota en la LAN: el portátil como cliente del PC

Fecha: 2026-11-06 · Estado: aceptado · Desarrolla ADR 002 y ADR 001

## Contexto

El hardware está repartido de forma desigual y eso define el diseño:

| Dispositivo | Rol | Capacidad de cómputo |
| --- | --- | --- |
| **PC** | Autoridad operativa. En casa | RTX 5060 Ti 16 GB, 32 GB RAM |
| **Portátil** (ThinkPad T490) | Origen del conocimiento. Fuera de casa | Sin GPU dedicada |

El portátil es el dispositivo donde el usuario realmente trabaja: escribe apuntes, estudia, consulta. Pero no puede correr el modelo grande. El PC sí, y está encendido buena parte del día.

Hoy, si el usuario ejecuta VictorIA desde el portátil estando en casa, el modelo local del portátil es el único disponible. Eso desperdicia la GPU del PC, que está a un metro de distancia y en la misma red.

El router de proveedores ya abstrae el acceso al modelo detrás de un endpoint HTTP (`tipo: llama_server`). Extenderlo a la red local no requiere arquitectura nueva: requiere un proveedor más.

## Decisión

### 1 · El PC expone inferencia en la LAN

El PC corre `llama-server` (llama.cpp) escuchando **sólo en la interfaz de red local**, con clave de API. El portátil lo consume como un proveedor más.

```yaml
- nombre: local-pc
  tipo: llama_server
  procesador: local_pc
  endpoint: "http://victoria-pc.local:8080"
  clave_env: VICTORIA_PC_API_KEY
  admite: [private, internal, public]
```

### 2 · `private` significa «no sale de tus dispositivos»

Esto obliga a precisar la definición del ADR 002. `private` no significa «no sale de esta máquina», sino **«no sale de los dispositivos del usuario»**. El PC y el portátil son del usuario; la LAN doméstica es suya. Enviar datos `private` del portátil al PC no es una fuga: es usar su propio hardware.

La frontera sigue siendo la misma de siempre: **ningún tercero**. Un proveedor externo, un agregador o un servicio en la nube nunca reciben `private`.

### 3 · Cadena de preferencia con degradación

El router elige proveedor local en este orden, y cada paso es un fallback real:

1. **`local-pc`** si responde el chequeo de salud.
2. **`local-laptop`** si el PC no está disponible (fuera de casa, apagado, suspendido).
3. **Escalado explícito** a proveedor externo, siempre con aprobación del usuario (ADR 006).
4. **Fallo cerrado**: error explícito, nunca degradación silenciosa a un proveedor externo.

**El chequeo de salud tiene timeout corto** (500 ms). Sin eso, el portátil se cuelga esperando a un PC que no está, y la experiencia es peor que no tener la función.

### 4 · Seguridad de la exposición

Exponer un servidor de inferencia en la red tiene riesgos concretos. Cuatro reglas:

1. **Clave de API obligatoria.** `llama-server` con `--api-key`; si la versión en uso no lo soporta, un proxy inverso mínimo delante. Sin clave, cualquiera en la misma red puede usar la GPU del usuario y, peor, leer los prompts.
2. **Escuchar sólo en la IP de la LAN**, nunca en `0.0.0.0` si hay interfaces públicas. Y **nunca** abrir un puerto en el router.
3. **Lista blanca de redes de confianza.** El proveedor `local-pc` sólo se intenta cuando la red actual está en la lista (la del domicilio). En una red compartida —universidad, coworking, hotel— el tráfico de prompts es visible para la red, y ahí no se usa.
4. **Sin TLS en la LAN doméstica** es aceptable: el WiFi con WPA2/3 cifra el enlace. Si en el futuro se usa fuera de casa, hace falta TLS con certificado propio.

### 5 · Contención de VRAM

El PC atiende su propio trabajo y el del portátil. Un solo modelo cargado por vez, y **la cola de trabajos serializa el uso del modelo**. Si el PC está ocupado, el portátil espera o cae al modelo local; nunca se cargan dos modelos grandes en 16 GB.

### 6 · Despertar el PC (opcional, no en F1)

Si el PC está suspendido, el chequeo de salud falla y el portátil usa su modelo. Wake-on-LAN queda como mejora posterior: útil, pero no necesario para que la función sirva.

## Alternativas consideradas

- **El portátil llama a la API completa del PC** (no sólo inferencia). Descartada: acopla todo el funcionamiento a la red y rompe el requisito de que el portátil funcione offline (ADR 001). El conocimiento se queda local; sólo la inferencia viaja.
- **Sincronizar los modelos al portátil.** Descartada: el T490 no tiene GPU para correrlos. Es el problema que la función resuelve.
- **Servicio en la nube para el mismo propósito.** Descartada: es exactamente lo que la clasificación `private` prohíbe, y no hace falta.
- **Túnel VPN para usarlo fuera de casa.** Descartada por ahora: añade superficie de ataque y complejidad para un caso de uso secundario. Fuera de casa, el portátil usa su modelo o escala explícitamente.
- **Descubrimiento automático por broadcast UDP.** Descartada: mDNS o un nombre fijo en configuración alcanza, y el chequeo de salud ya cubre el caso de host inalcanzable.

## Consecuencias

**A favor**

- El portátil en casa usa la 5060 Ti sin configuración manual ni pasos extra.
- Fuera de casa sigue funcionando con su modelo local, sin depender de la red.
- No hay arquitectura nueva: es un proveedor más en el router existente.
- El usuario aprovecha el hardware que ya pagó.

**En contra**

- Hay un servidor de inferencia escuchando en la LAN: una superficie que antes no existía y que hay que asegurar y mantener actualizada.
- El chequeo de salud añade latencia al arranque de cada consulta. Se mitiga con timeout corto y caché del último estado.
- Una dependencia más del PC encendido. Si está apagado, la experiencia degrada al modelo del portátil.
- La contención de VRAM obliga a que la cola de trabajos sea correcta desde F1, no después.
