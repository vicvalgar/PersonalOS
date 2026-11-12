# Portada y Clima · el cielo por horas, y el clima como un bloque más

Rehace lo que quedó abierto de A1, A2 y A3 de `odd/tasks/auditoria.md`, con el
cambio de rumbo que el usuario dio al ver la minisla.

## Specs

**S1.** La minisla no lleva notch. Cita literal: «Quitamos lo del notch.»

**S2.** El bloque del tiempo de la Portada es un recuadro como los demás: misma
tarjeta, mismo sitio en la rejilla, mismo título con icono y enlace. Se va la
forma de móvil. Cita literal: «En la portada el clima su recuadro debe de estar
como el resto.»

**S3.** El fondo del módulo Clima se ve como el de la Portada: el cielo de la
página entera, con su escena dibujada, no sólo el degradado. Cita literal: «el
fonod de clima sera como el de la portada .»

**S4.** El cielo del fondo sigue la condición de **la hora actual**, no el
resumen del día. Cita literal: «Y el fondo del dia cambiará tambien conforme a
las horas no en base a un resumen del dia si dice nublado.»

**S5.** Cartera queda fuera de este trabajo. Cita literal: «Cartera no se ha
implementado nada y lo haremos despues simplemente repasando cosas.»

## Tasks

| ID | Spec | Qué | Ruta | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1 | Quitar el notch: el `<span>`, la regla `.isla-notch`, el token `--notch`, la fila de `design/system.md` y su test | inline | `b45cc0b` |
| T2 | S2 | El bloque del tiempo pasa a la rejilla como una tarjeta normal; se van `.portada-isla` y `.isla*` | worker | `b45cc0b` |
| T3 | S4 | El cielo se decide por la hora: `weather_code` horario en `Hora`, y `_cielo_portada` lo lee | worker | `b45cc0b` |
| T4 | S3 | La escena del cielo se extrae a `_cielo.html` y la usan Portada y Clima | worker | `b45cc0b` |
| T5 | S1-S4 | Verificar contra la app real y cerrar | inline | `b45cc0b` |

**Corte de rebanada**: T1-T5 caben en un commit (`b45cc0b`). La rama
`feat/auditoria-interfaz` queda con 19 commits y ~7.046 líneas por delante de
`origin/main`: antes del próximo commit hay que aplicar la estrategia de entrega
de la rama (rebanadas encadenadas) y no seguir acumulando.

## Log

**L1** (usuario, literal): «Me voy a clase. Despues seguimos trabjando. Quitamos
lo del notch. En la portada el clima su recuadro debe de estar como el resto. Por
otro lado el fonod de clima sera como el de la portada . Y el fondo del dia
cambiará tambien conforme a las horas no en base a un resumen del dia si dice
nublado. Cartera no se ha implementado nada y lo haremos despues simplemente
repasando cosas.»

**L2** (estado al abrir, del trabajo anterior sin commitear): el icono del tiempo
de la Portada ya sigue al día —la macro `escena` se extrajo a
`_clima_escena.html` y la comparten Clima y Portada— y el notch pasó a ser un
bisel oscuro con token propio. L1 pide lo contrario del notch: fuera.

**L3** (decisión de T2): «como el resto» se interpreta literal — el bloque del
tiempo usa las mismas clases que los otros bloques (`card widget`, `h2` con
`icono()` y enlace, `.cifra` para la cifra grande, `.detalle`/`.pie` para lo
secundario) y vive en la rejilla, en el orden que el usuario ya configura en
Opciones. No se le inventa un tinte propio: el cielo ya es el fondo de la
página. La escena que iba dentro de la minisla desaparece con ella; la Portada
se queda con la capa del fondo.

**L4** (decisión de T3): el `weather_code` horario no estaba en la petición a
Open-Meteo. Se añade a `hourly` y se guarda en `Hora.descripcion`. Sin dato
horario —caché vieja— se cae a la descripción del día, que es lo que había: el
cielo no se inventa. La noche sigue mandando por encima de la condición.

**L5** (T5, medido en la app real): con el día en código 3 «Nublado» y la hora
18:00 en código 1 «Mayormente despejado», la Portada y el Clima salen con
`data-cielo="sol"`. Es exactamente lo que el usuario decía ver: «yo ahora mismo
veo soleado por aquí, no nublado». Cero `isla`/`notch` en el DOM de las dos
páginas; `cielo-capa`, `id="cielo-nube"` y `cielo-fondo` una vez en cada una, con
la escena dibujada por el script. 1417 tests en verde.

**L6** (deuda que abre T2): `tests/test_opciones.py` afirmaba la lista de bloques
sin `portada-clima`; cinco expectativas eran las viejas y se actualizaron. El
comportamiento no cambió: el bloque del tiempo ahora entra en el orden
configurable, que es lo que pide S2.
