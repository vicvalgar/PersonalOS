# Portada · el dashboard que se abre todos los días

Hito F2 del roadmap: «el dashboard abre con el tiempo de hoy y la semana».
Hoy la raíz redirige al módulo de Notas.

## Specs

**S1.** El usuario abre la app todos los días y quiere leer ahí lo que le interesa.
Cita literal: «lo abriré todos los dias y leere cosas que me interesan y mis resumenes de
posiciones y climea etcc».

**S2.** La portada muestra el clima de hoy y los días siguientes, con la probabilidad de
lluvia. Cita literal: «climea».

**S3.** La portada muestra un resumen de las posiciones de la cartera. Cita literal:
«mis resumenes de posiciones».

**S4.** La portada es la raíz de la app: quien entra a `http://127.0.0.1:8000/` ve esto,
no un módulo. Cita literal: «de ahi que sea landing page sabes».

**S5.** La portada es un todo: da acceso a las partes de VictorIA. Cita literal: «para mi
victorIA tiene varias partes, es un todo».

**S6.** El diseño se apoya en referencias de GitHub con más de 100 estrellas. Cita
literal: «De github mira repos que tengan más de 100 estrellas».

## Tasks

| ID | Spec | Qué | Ruta | Commit |
| --- | --- | --- | --- | --- |
| T1 | S6 | Investigar referencias con >100 estrellas y extraer patrones | inline | — |
| T2 | S1-S6 | Tres direcciones de diseño en `design/dashboard/` | worker | — |
| T3 | S1-S5 | Elegir dirección con el usuario en el canvas | canvas | — |
| T4 | S1-S5 | Implementar la portada y el enrutado de la raíz | worker | — |
| T5 | S1-S5 | Verificar contra la app real y cerrar | inline | — |

## Log

**L1** (usuario, literal): «Sigue con las implementaciones de victoria (mi landing page)
consulta github si lo ves necesario apra coger ideas o partes»

**L2** (usuario, literal): «Osea para mi victorIA tiene varias partes, es un todo como te
has dado cuenta, una de ellas es que lo abriré todos los dias y leere cosas que me
interesan y mis resumenes de posiciones y climea etcc , de ahi que sea landing page sabes.
De github mira repos que tengan más de 100 estrellas»

**L3** (decisión de T1): referencias consultadas, todas por encima de 100 estrellas —
`glanceapp/glance` (38.041), `gethomepage/homepage`, `lissy93/dashy`, `Thysrael/Horizon`
(12.944). Patrones tomados: columnas de tamaño variable con bloques autocontenidos, datos
pedidos al cargar y cacheados sin sondeo en segundo plano, y su propia regla de «no
introducir colores nuevos». No se copia código ni estilo visual.

**L4** (T2 entregado): `design/dashboard/` con tres artboards estructuralmente distintos —
`01-columna-diaria.html` (columnas de 300 px y ancha), `02-rejilla-de-tarjetas.html`
(rejilla 3×2 de tarjetas iguales) y `03-briefing-del-dia.html` (flujo de lectura único de
760 px). Los tres usan sólo tokens del sistema, cero referencias externas y HTML
balanceado. La elección queda pendiente del usuario en el canvas; los otros dos son
alternativas.

**L8** (T4 entregado): la portada es la raíz; cuatro bloques leen las queries existentes; la
variación del día es la resta entre las dos últimas valoraciones guardadas y se etiqueta
«hoy» sólo si son días consecutivos, si no «desde el <fecha>»; la bandeja no guarda fechas,
así que las notas van sin «cuándo». Con una sola valoración el elemento se omite: no se
inventa una variación. Verificado en vivo: 2.135,79 EUR, 32 posiciones, tres pesos al
12,5 / 10,5 / 9,6 %, cero `None` en el HTML. Se agregó el enlace «Portada» al nav de
`base.html`: sin él no había vuelta a la raíz desde ningún módulo.

**L7** (T4 abierta): handoff de `design/dashboard/01-columna-diaria.html` para implementar.
La portada pasa a ser la raíz de la app: hoy `/` redirige al módulo de Notas. Los cuatro
bloques leen de las queries que los módulos ya exponen; si un dato no existe —la variación
del día, por ejemplo— se omite en vez de inventarse.

**L6** (usuario, literal): «Columna diaria pero con más coloretes que está soso»

Decisión de T3: dirección **01 · Columna diaria**, con una pasada de color. El sistema no
admite colores nuevos, así que el color entra por dos tintes construidos con `color-mix`
sobre tokens existentes (`--tinte-acento`, `--tinte-aviso`) más la paleta del cielo en la
escena y el verde/rojo semántico en la variación del día. El bloque de notas queda neutro:
si se tiñe todo, la página se vuelve una feria y ningún bloque destaca.

**L5** (hallazgo del diseño, corregido): `--cielo-lluvia` se estaba usando como **texto**
en `.cara-prob` y `.completo-lluvia` de la pantalla del clima, con 4,38:1 sobre blanco y
2,54:1 en tema oscuro: falla AA, y contradice la regla del propio sistema («el cielo es
trazo, nunca texto»). El texto pasó a `--text-secondary`; el azul se queda en las gotas y
las barras.

**L9** (deuda declarada en L8, cerrada con autorización del usuario: «sigue con lo que
propones»): la portada ya no sale a la red. `GET /` llamaba a `tipos_ecb()` y a
`prevision()` sin transporte, así que con la red colgada podía esperar hasta ~20 s antes de
degradar. Ahora los tipos del BCE se guardan en `markets_tipo_cambio` (TTL 24 h) y las dos
queries aceptan `refrescar=False`: la portada lee lo guardado y no consulta. Medido con la
red colgada y la caché vacía: **7 ms**. Lo que se sirve viejo se dice —«Previsión del 6
nov» en vez de «Hoy», «Tipos del BCE del 1 ene» junto al total— en vez de presentarlo como
de hoy. Los plazos de red bajan a 4 s (eran 10 s y 20 s). Las pantallas de módulo conservan
su contrato: refrescan, y una caché vieja sin red sigue siendo estado vacío con motivo.
533 tests en verde (10 nuevos); comprobado contra el servidor real.
