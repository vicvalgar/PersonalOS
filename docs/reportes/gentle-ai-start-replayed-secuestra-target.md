# `START` con `action: replayed` ignora el `baseRef` pedido y devuelve el linaje viejo, mientras `inspect` ofrece uno nuevo

**Repositorio:** `Gentleman-Programming/gentle-shell`
**Componente:** fachada de revisión de `gentle-pi` sobre el CLI `gentle-ai`
**Versiones:** `gentle-pi` 4.6.0 · `gentle-shell` 4.6.0-1.5.0 · contrato `gentle-ai.review-integration/v2` · esquema de estado `v9`
**Plataforma:** Windows 11, Pi en Gentle Shell
**Severidad:** alta — la fachada y su propio `inspect` se contradicen sobre el mismo repo
**Publicado:** [#3022](https://github.com/Gentleman-Programming/gentle-shell/issues/3022) — 2026-11-08

## Qué pasa

Con un linaje viejo activo en estado `reviewing`, un `START` nuevo y legítimo no arranca un
linaje nuevo: devuelve el viejo.

Secuencia exacta, en un proceso recién iniciado:

1. `gentle_review {"operation":"inspect"}` →
   `applicability: unrelated`, `action: start`, `reason_code: fresh_target_ready`,
   target `sha256:d190a949…`, y ofrece el linaje **nuevo** `review-f53fcbd4fb44d769`
   con `base-ref=b3d7737…`.
2. `gentle_review {"operation":"start","idempotencyKey":"<nueva>","input":{"mode":"ordinary","lenses":["risk","reliability"],"lensesReason":"…","baseRef":"d206d27255ff50a457d251930caa87ff6eafac2c","committedOnly":true}}` →
   `operation: answer-consent`, `action: replayed`, linaje **viejo** `review-e7f5736fe425bf87`,
   `original_changed_lines: 2629`, y `base-ref=76ee7e1a54d73a4e04db453e5070c0a90c7b517b`
   — un `baseRef` que **no es el que se envió**.

## Las dos contradicciones

1. **`inspect` dice «arrancá» y `START` dice «replay».** `inspect` declara el linaje viejo
   `unrelated` y ofrece un START fresco; `START` devuelve ese mismo linaje viejo. Dos
   operaciones de la misma fachada, sobre el mismo repositorio, en el mismo segundo.
2. **El `baseRef` enviado se ignora en silencio.** Se pidió `d206d27…` y la respuesta trae
   `76ee7e1a…`. No hay error: la respuesta es un `replayed` con otro target, así que un
   cliente que no compare SHAs cree que revisó lo que pidió.

## No es estado de sesión

Se sospechó del grant en memoria del host y se reinició Pi por completo. En el proceso nuevo
el comportamiento es idéntico. Es estado nativo persistido en disco.

## Cómo se destrabó

No por `START`. `STATUS` del linaje viejo devolvió `action: collect` con los slots reales;
capturar el grupo de revisores y ejecutar `acknowledge-approved` cerró el linaje y liberó el
camino. Es un workaround caro: obliga a revisar y quemar un candidato que ya no se quería.

## Reproducción mínima

1. Dejar un linaje activo en `reviewing`.
2. `inspect` → comprobar que ofrece un linaje nuevo con `fresh_target_ready`.
3. `start` con `idempotencyKey` nueva y un `baseRef` distinto → llega `action: replayed` con
   el linaje viejo y otro `base-ref`.

## Esperado

Una de dos, pero decidida y explícita:

- Si hay un linaje activo, `START` lo dice con un error tipado que nombre el linaje y su
  estado, y `inspect` deja de ofrecer un START fresco mientras eso sea cierto.
- O `START` con `idempotencyKey` nueva y `baseRef` distinto arranca el linaje nuevo que
  `inspect` acaba de ofrecer.

Y en ningún caso un `replayed` debe devolver un `baseRef` distinto del pedido sin avisar.

## Defecto relacionado, observado una vez

`gentle_review_capture_group` rechazó el grupo completo con
`collectBindings must be the complete distinct current reviewer group in exact provider order`
cuando un binding traía `substitutionLocation` inconsistente con `argumentTokens` (4 en vez
de 8). La captura de un solo slot lo aceptó, y un `STATUS` posterior reemitió el binding
corregido. No volvió a reproducirse, pero el mensaje culpa al llamador de un binding que
emitió el propio proveedor.
