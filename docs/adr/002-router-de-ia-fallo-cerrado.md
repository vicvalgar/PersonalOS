# ADR 002 · Router de IA con clasificación de datos y fallo cerrado

Fecha: 2026-11-06 · Estado: aceptado

## Contexto

El router de proveedores es el componente que decide si un dato sale del PC. Eso lo convierte en un **control de seguridad**, no en una preferencia de configuración. La regla dura 1 del proyecto dice que nada clasificado como `private` sale del PC; la regla dura 8 dice que no hay servicios de pago obligatorios.

La adenda introduce tres proveedores externos (Mistral, DeepSeek, GLM) apoyándose en ≈150 $ de créditos. Esa justificación tiene dos problemas:

1. Los créditos están etiquetados `[C]` sin verificar, y pueden estar atados a entornos propietarios en vez de ser usables por API (`V1` en `docs/AUDITORIA_AGENTE.md`).
2. Los términos de datos de esos proveedores están también sin verificar (`V2`).

Sobre el argumento regulatorio: Mistral es una empresa francesa con opciones de alojamiento en la UE, y es una elección defendible. DeepSeek es una empresa china; el RGPD obliga al responsable del tratamiento —el usuario— pero la capacidad real de hacerlo cumplir contra un procesador chino es prácticamente nula. El AI Act regula usos en la UE, no cómo trata datos un proveedor extranjero.

### Corrección del 2026-11-06: el eje es el procesador, no el origen del modelo

La primera versión de este ADR clasificaba por **origen del modelo** (`region: cn` para DeepSeek y GLM), y por eso los restringía a `public`. **Ese es el eje equivocado.**

Desde agosto de 2026 Mistral sirve modelos open-weight de terceros en su propia infraestructura: `zai-glm-5-3-flash` (GA) y `deepseek-v4-1-flash-1017` (Public Preview). Con los Regional Endpoints, la inferencia ocurre en la UE.

La pregunta correcta no es «¿quién entrenó el modelo?» sino **«¿quién procesa el dato?»**. Un modelo de origen chino servido por un procesador europeo, bajo un DPA europeo, en infraestructura europea, no envía datos a China.

Consecuencia: DeepSeek y GLM **sí pueden recibir datos `internal`** a través de Mistral con endpoint europeo. Quedan restringidos a `public` sólo cuando se accede a ellos por una vía cuyo procesador no está garantizado (por ejemplo OpenRouter, donde la ruta decide quién procesa).

Advertencias que se mantienen: los modelos de terceros no son productos de Mistral y se ofrecen «as is» sin garantía (`Additional Product Terms`); DeepSeek V4.1 Flash está en Public Preview y no debe sostener una dependencia; la lista de subprocesadores puede incluir transferencias temporales fuera de la UE y hay que revisarla en el Trust Center; ZDR sólo aplica en planes de pago y llamadas stateless.

Aun así, el argumento regulatorio es secundario. **El riesgo real no es que el proveedor se porte mal: es que el clasificador se equivoque una vez.** Un campo mal etiquetado, un prompt que arrastra una nota entera como contexto, o un log que guarda el payload. Ninguna regulación protege de un bug propio.

## Decisión

### Clasificación

Tres niveles, definidos en **un solo módulo** (`core/privacy`):

- `private` — datos de Finance, posiciones de mercado, bibliografía del máster, notas personales. **Nunca salen de los dispositivos del usuario.** Precisión añadida el 2026-11-06 (ADR 007): «dispositivos del usuario» incluye el PC y el portátil comunicados por la LAN doméstica. La frontera es **ningún tercero**, no «ninguna otra máquina».
- `internal` — texto de trabajo sin datos personales. Sólo a proveedores con alojamiento en la UE.
- `public` — texto que el usuario escribe para enviar. Cualquier proveedor.

### Reglas

1. **El valor por defecto es `private`.** Un dato sin clasificar es privado. La clasificación no se infiere: se declara en el punto de origen.
2. **Fallo cerrado.** Si el clasificador no puede determinar el nivel, o si el proveedor elegido no admite ese nivel, la llamada **no se hace** y se devuelve un error explícito. Nunca se degrada a «envío igual».
3. **`internal` sólo a procesadores con inferencia en la UE.** En la práctica: Mistral con `endpoint: eu`. Los agregadores cuyo procesador depende de la ruta (OpenRouter) y los proveedores fuera de la UE quedan en `public`. El criterio es el procesador, no el origen del modelo.
4. **Vista previa obligatoria.** Antes de cualquier envío externo, el usuario ve el payload exacto y lo aprueba. La aprobación se registra.
5. **Registro en `tool_call_log`.** Cada llamada externa guarda: proveedor, modelo, nivel de clasificación, hash del payload, tokens, coste y resultado. El payload completo no se guarda por defecto.
6. **Ruta sin LLM siempre disponible.** Todo módulo responde por búsqueda, listado o formulario con el router desactivado (regla dura 7).
7. **Los créditos son opcionales.** Con el router sin proveedores externos configurados, el sistema sigue funcionando con modelos locales. Ninguna función del producto depende de un crédito de pago (regla dura 8).
8. **La configuración vive en un solo archivo** (`providers.yaml`), nunca repartida por el código.

### Verificación

La **suite de tests de fuga es el primer artefacto de la Fase 1**, antes de la UI y antes de Telegram. Como mínimo:

- Un dato `private` con cualquier proveedor externo configurado → la llamada no se produce.
- Un dato sin clasificar → se trata como `private`.
- Un proveedor no configurado para el nivel → error, no degradación.
- Un payload que contiene un campo `private` mezclado con `public` → se bloquea el envío completo.
- Con el router vacío, cada módulo sigue respondiendo.

## Alternativas consideradas

- **Un solo proveedor externo.** Descartada: pierde el enrutado por coste y capacidad que motiva la adenda.
- **Clasificación inferida por un modelo pequeño.** Descartada: convierte el guard en un componente probabilístico. La clasificación se declara, no se adivina.
- **Confiar en los términos del proveedor.** Descartada: no protege de un error propio, que es el escenario probable.
- **Sin proveedores externos en absoluto.** Viable y compatible con las reglas duras, pero renuncia a capacidad que el usuario ya tiene. Queda como modo de operación, no como obligación.

## Consecuencias

**A favor**

- El escenario de fuga requiere un bug en un módulo con tests dedicados, no una decisión de configuración.
- El registro permite reconstruir qué salió y cuándo.
- El sistema no se rompe si los créditos desaparecen o no son usables por API.

**En contra**

- Cada módulo nuevo tiene que declarar la clasificación de sus datos. Es trabajo, y es el trabajo correcto.
- La vista previa añade fricción a las llamadas externas. Aceptado: es el punto del diseño.
- DeepSeek y GLM quedan infrautilizados si la mayoría del contenido es `internal`. Aceptado.
