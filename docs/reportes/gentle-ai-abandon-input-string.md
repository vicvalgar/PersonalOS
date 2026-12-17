# `ABANDON` (y `RESET`/`RECOVER`/`REPAIR`) son inejecutables: la fachada exige `input` como string y el esquema acepta objeto

**Repositorio:** `Gentleman-Programming/gentle-shell`
**Componente:** fachada de revisión de `gentle-pi` sobre el CLI `gentle-ai`
**Versiones:** `gentle-pi` 4.6.0 · `gentle-shell` 4.6.0-1.5.0 · contrato `gentle-ai.review-integration/v2` · esquema de estado `v9`
**Plataforma:** Windows 11, Pi en Gentle Shell
**Severidad:** alta — bloquea la única salida limpia de un linaje de revisión atascado
**Publicado:** [#3023](https://github.com/Gentleman-Programming/gentle-shell/issues/3023) — 2026-11-08

## Qué pasa

Toda llamada a `gentle_review` con `operation: abandon` muere antes de llegar al CLI con:

```
Review controller input must be a string
```

El esquema de la herramienta declara `input` como `string | object | null`, pero la fachada
sólo acepta la forma serializada. Pasar un objeto —la forma natural, y la que el propio
esquema permite— falla siempre.

Probado también con `inputPath` (un archivo JSON en el repo):

```
Review controller abandon requires input
```

Es decir: la alternativa documentada tampoco satisface la validación de la fachada.

## Alcance

`ABANDON`, `RESET`, `RECOVER` y `REPAIR` comparten el mismo camino de entrada, así que el
defecto no es de `abandon`: es de la validación de `input` en las operaciones de
mantenimiento. Seis intentos con formas distintas (objeto, string serializado, `inputPath`)
no produjeron ni un error del CLI: todas murieron en la fachada.

## Por qué importa

Sin `ABANDON` no hay forma de liberar un linaje que quedó activo. La única salida que
encontramos fue capturarlo entero —revisar un candidato que ya no queríamos revisar— y
quemarlo con `acknowledge-approved`. Eso gasta ejecuciones de modelo y, si el candidato es
grande, puede fallar por otro motivo.

## Reproducción mínima

1. Tener un linaje en estado `reviewing` (por ejemplo tras un `START` cuyo `baseRef` cambió).
2. `gentle_review {"operation":"abandon","lineageId":"<linaje>","input":{"actor":"...","reason":"operator_disposition"}}`
3. Resultado: `Review controller input must be a string`. El CLI nunca se invoca.

## Esperado

O bien la fachada acepta el objeto que su propio esquema declara, o bien el esquema deja de
declararlo y el mensaje de error dice qué forma exacta hay que enviar (por ejemplo, el JSON
serializado con un ejemplo literal).

## Nota

El mensaje de error no dice qué forma se espera ni qué se recibió. Añadir ambas cosas
convertiría seis intentos a ciegas en uno.
