# Auditoría: recordatorios, agenda diaria y envío por Telegram

> **Procedencia**: el código de este documento está copiado del commit `945fb1c`, del
> 23-11-2026. Si el repositorio avanzó después, este paquete está viejo y la auditoría
> revisaría código que ya no existe: pedí regenerarlo antes de pasarlo.

Este documento es autocontenido. No necesitás acceso al repositorio: todo el código que
tenés que auditar está acá abajo, copiado tal cual está hoy en el proyecto.

## 1. Tu encargo

Sos el auditor. Revisá el módulo de recordatorios y la tarjeta de agenda de VictorIA, un
asistente personal local que corre en el PC de su único usuario. Buscá **fallos reales**:
casos en los que se pierda un aviso, se guarde una fecha equivocada, se rompa la imagen o
la API rechace el envío.

Reglas del encargo:

- **No reescribas el módulo.** No quiero otro diseño: quiero saber qué está mal en este.
- **No comentes estilo ni nombres.** El proyecto escribe en castellano a propósito.
- Cada hallazgo, con severidad (**bloqueante** si pierde datos o no avisa, **importante**
  si falla en un caso real poco frecuente, **menor** si es cosmético), la línea exacta,
  qué se rompe y **qué test lo habría atrapado**.
- Si algo te parece bien, no lo digas. Sólo lo que hay que arreglar.
- Si encontrás un fallo que exige un cambio de diseño y no un parche, decilo y explicá por
  qué el parche no alcanza.

## 2. Qué tiene que hacer (specs del usuario, textuales)

- S1. Un recordatorio se crea hablando y el asistente **confirma antes de guardarlo**.
- S2. Tiene **dos fechas**: cuándo vence y desde cuándo avisa. Avisa **cada día** hasta que
  se marque como entregado.
- S3. Se responde **reaccionando** al mensaje del aviso, sin teclear nada.
- S4. Los mensajes del asistente son **cortos, con emojis**, y sólo se explican si se pide.
- S5. «Dime todas las fechas de entrega de los trabajos» se contesta con los datos propios,
  sin leer ningún calendario.
- S6. La fecha se **valida al guardar** (el usuario creía que el 7 de diciembre de 2026 era
  sábado; es lunes) y un aviso que vence con el PC apagado se entrega al arrancar,
  agrupado y marcado como atrasado. Nunca se descarta en silencio.
- S9. La agenda del día es **una imagen**, no diez mensajes: fecha arriba, simple, legible
  en un móvil.
- S10. La hora es la de **España/Madrid**, con horario de verano.
- S11. La agenda se manda **todos los días al encender**.

## 3. Decisiones ya tomadas (no las reportes como error sin decir que lo son)

1. **Las fechas se guardan como texto `AAAA-MM-DD HH:MM`, sin `tzinfo`**, en hora de
   Madrid. Ordenar y comparar es comparar cadenas, y la zona vive en una sola constante.
2. **El multipart entra por `llamar()`**, que es la única salida a la red del bot, para
   heredar el reintento de 429 en vez de tener un segundo camino.
3. **`enviar_foto` es best-effort**: nunca lanza, devuelve `None` y lo cuenta en stderr. El
   bucle del bot no puede morir por no poder mandar una foto.
4. **La tarjeta tiene fondo oscuro** porque llega al móvil de noche.
5. **Sin emojis dibujados en la imagen**: Pillow no los rasteriza bien.
6. **El alto de la tarjeta se ajusta al contenido** y se recortan los títulos largos.

## 4. El código

### `core/recordatorios.py`

```python
"""Recordatorios: una entrega o una cita, con dos fechas.

Un recordatorio no es una nota: tiene un momento en el que vence y otro en el que
empieza a avisar. La diferencia es lo que permite decir «entregá el 12» y
«avisame el 9» sin que el aviso llegue el mismo día del vencimiento
(`odd/tasks/recordatorios.md`, S2).

La hora se guarda en **hora local del sistema**, sin zona explícita, porque el
asistente corre en la máquina del usuario y todos los avisos se comparan contra
`datetime.now()`. Guardar UTC y convertir en cada lectura agregaría una
conversión que nadie configuró y un error de dos horas que nadie vería hasta que
un aviso llegara tarde.

La fecha se valida al guardar: el usuario creía que el 7 de diciembre de 2026 era
sábado y es lunes (S6). Una fecha imposible aceptada es peor que un error en el
momento de decirla, y por eso `momento` levanta `FechaInvalida` en vez de
adivinar.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# Formato en que se guarda y se compara: hasta el minuto. Los segundos no
# aportan a un recordatorio y hacen que dos marcas del mismo minuto no
# coincidan al comparar cadenas.
FORMATO = "%Y-%m-%d %H:%M"

# Formato de la marca de creación, que sí lleva segundos porque ordena.
AHORA = "%Y-%m-%d %H:%M:%S"

DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")

ESTADOS = ("pendiente", "avisado", "entregado", "anulado")

# Cuánto margen tiene por defecto un aviso: tres días antes del vencimiento, a
# las nueve de la mañana. Es lo que el usuario pidió para una entrega de clase
# —margen para hacer el trabajo— y se puede pisar pasando `avisa_en`.
MARGEN = timedelta(days=3)
HORA_DE_AVISO = "09:00"


# La zona del usuario, fija: España/Madrid. No la del sistema, porque el sistema
# puede estar en UTC —o cambiar— y entonces el aviso de las 9 se movería dos
# horas sin que nadie lo haya pedido. `zoneinfo` aplica el horario de verano solo:
# +1 en invierno, +2 en verano, así que el aviso tampoco se corre en marzo ni en
# octubre.
ZONA = ZoneInfo("Europe/Madrid")


class FechaInvalida(ValueError):
    """La fecha escrita no existe como día, o no se entiende."""


def momento(texto) -> datetime:
    """Convierte lo que escribió el usuario en un `datetime` de hora de Madrid.

    Acepta `AAAA-MM-DD`, `AAAA-MM-DD HH:MM` y el ISO con `T`. Una fecha sin hora
    es el final de ese día (23:59): «entrego el 12» significa el 12, no la
    madrugada del 12.
    """
    limpio = (texto or "").strip().replace("T", " ")
    if not limpio:
        raise FechaInvalida("No dijiste ninguna fecha.")

    for formato, relleno in (
        (FORMATO, ""),
        ("%Y-%m-%d", " 23:59"),
    ):
        try:
            return datetime.strptime(limpio + relleno, FORMATO)
        except ValueError:
            continue

    # `strptime` ya rechaza el 30 de febrero, así que llegar acá significa que
    # el formato no se entiende, no que el día no exista.
    raise FechaInvalida(f"No entiendo la fecha «{texto}». Probalo así: 2026-12-12.")


def dia_de(texto) -> str:
    """El día de la semana, en castellano. Es lo que corrige un error de fecha."""
    return DIAS[momento(texto).weekday()]


def _reloj() -> datetime:
    return datetime.now(ZONA).replace(tzinfo=None)


def ahora() -> datetime:
    """La hora de Madrid, sin `tzinfo`: es la que se guarda y con la que se compara.

    Sin zona en el valor guardado a propósito: comparar cadenas de texto ordena
    fechas y el `WHERE avisa_en <= ?` no saca filas de más. La zona vive acá, en
    un solo sitio, para que cambiar de país sea cambiar una línea.
    """
    return _reloj()


def en_madrid(marca_utc: datetime) -> datetime:
    """Pasa un instante UTC a la hora de Madrid, con el cambio de hora aplicado.

    Sirve cuando la marca viene de fuera —de un log, de la base, de un update de
    Telegram en UTC— y no se quiere comparar peras con manzanas.
    """
    return marca_utc.replace(tzinfo=timezone.utc).astimezone(ZONA).replace(tzinfo=None)


def _texto(marca: datetime) -> str:
    return marca.strftime(FORMATO)


def crear(
    conn: sqlite3.Connection,
    titulo: str,
    categoria: str = "",
    vence_en: str = "",
    avisa_en: str | None = None,
    repite: bool = True,
    ahora: datetime | None = None,
) -> int:
    """Guarda un recordatorio y devuelve su id.

    `avisa_en` vacío no significa «sin aviso»: significa el margen por defecto.
    Un aviso que caería en el pasado se adelanta a `ahora`, porque un
    recordatorio nacido tarde tiene que avisar igual (S6).
    """
    titulo = (titulo or "").strip()
    if not titulo:
        raise ValueError("Un recordatorio necesita un título.")

    vence = momento(vence_en)
    cuando_ahora = ahora if ahora is not None else _reloj()

    if avisa_en in (None, ""):
        avisa = datetime.combine(
            vence.date() - MARGEN, datetime.strptime(HORA_DE_AVISO, "%H:%M").time()
        )
    else:
        avisa = momento(avisa_en)

    if avisa < cuando_ahora:
        avisa = cuando_ahora

    with conn:
        cursor = conn.execute(
            """
            INSERT INTO recordatorio
                (titulo, categoria, vence_en, avisa_en, repite, estado, creado_at)
            VALUES (?, ?, ?, ?, ?, 'pendiente', ?)
            """,
            (
                titulo,
                (categoria or "").strip(),
                _texto(vence),
                _texto(avisa),
                1 if repite else 0,
                cuando_ahora.strftime(AHORA),
            ),
        )
    return int(cursor.lastrowid)


def leer(conn: sqlite3.Connection, ident: int) -> dict:
    """Una fila por id. Revienta si no existe: el llamante ya la tenía."""
    fila = conn.execute("SELECT * FROM recordatorio WHERE id = ?", (ident,)).fetchone()
    if fila is None:
        raise LookupError(f"No existe el recordatorio {ident}.")
    return dict(fila)


def listar(
    conn: sqlite3.Connection,
    categoria: str | None = None,
    estado: str | None = None,
    desde: str | None = None,
    hasta: str | None = None,
) -> list[dict]:
    """Los recordatorios que cumplen los filtros, del que vence antes al después.

    Así se contesta «dime todas las fechas de entrega de los trabajos» sin leer
    ningún calendario: es una consulta a lo que el usuario ya dijo (S5).
    """
    condiciones: list[str] = []
    valores: list[object] = []

    if categoria:
        condiciones.append("categoria = ?")
        valores.append(categoria)
    if estado:
        condiciones.append("estado = ?")
        valores.append(estado)
    if desde:
        condiciones.append("vence_en >= ?")
        valores.append(_texto(momento(desde)))
    if hasta:
        condiciones.append("vence_en <= ?")
        valores.append(_texto(momento(hasta)))

    donde = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
    filas = conn.execute(
        f"SELECT * FROM recordatorio {donde} ORDER BY vence_en, id", valores
    ).fetchall()
    return [dict(fila) for fila in filas]


def marcar(conn: sqlite3.Connection, ident: int, estado: str) -> bool:
    """Cambia el estado de uno solo. Un estado inventado no se guarda."""
    if estado not in ESTADOS:
        raise ValueError(
            f"«{estado}» no es un estado. Los que hay: {', '.join(ESTADOS)}."
        )
    with conn:
        cursor = conn.execute(
            "UPDATE recordatorio SET estado = ? WHERE id = ?", (estado, ident)
        )
    return cursor.rowcount > 0


def resumen(fila: dict) -> str:
    """Una línea corta con lo que hay que confirmar antes de guardar (S1, S4).

    Dice el día de la semana a propósito: es lo que hace evidente una fecha mal
    dicha antes de que el recordatorio exista.
    """
    vence = momento(fila["vence_en"])
    partes = [f"📌 {fila['titulo']}"]
    if fila.get("categoria"):
        partes.append(f"· {fila['categoria']}")
    linea = " ".join(partes)
    return (
        f"{linea}\n"
        f"🗓 Vence el {DIAS[vence.weekday()]} {vence.day}/{vence.month} "
        f"a las {vence.strftime('%H:%M')}\n"
        f"⏰ Te aviso desde el {momento(fila['avisa_en']).strftime('%d/%m')}"
        f"{', cada día' if fila.get('repite') else ''}"
    )```

### `core/agenda.py`

```python
"""La agenda del día, en una imagen.

Diez entregas no son diez mensajes. El usuario pidió «un modelo que tenga la
fecha arriba, simple»: una tarjeta que se lee de un vistazo en el móvil y que
reemplaza a la lista (`odd/tasks/recordatorios.md`, S9).

Se dibuja sobre fondo oscuro a propósito: la imagen llega al móvil, muchas veces
de noche, y una tarjeta blanca a pantalla completa deslumbra. El texto claro sobre
oscuro se lee igual de bien y no molesta. Es reversible cambiando los dos colores
de abajo.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ANCHO = 1080
# El alto se ajusta a lo que hay: una tarjeta de tres entregas con dos tercios
# de negro se ve como un error, no como una agenda. Este es el techo.
ALTO_MAXIMO = 1350
ALTO_MINIMO = 640

FONDO = (20, 22, 26)
TEXTO = (240, 242, 245)
SUAVE = (150, 156, 168)
ACENTO = (120, 180, 255)
LINEA = (48, 52, 60)

DIAS = ("LUNES", "MARTES", "MIÉRCOLES", "JUEVES", "VIERNES", "SÁBADO", "DOMINGO")
MESES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)

MARGEN = 72
# Más de esto no entra legible: se recorta y se dice cuántas quedaron fuera.
MAXIMO_FILAS = 9

# Se prueban en orden: la primera que exista. En Windows están las tres
# primeras; en Linux, DejaVu. Si no hay ninguna, la de Pillow, que es fea pero
# dibuja: una agenda ilegible es peor que una agenda sin tipografía linda.
FUENTES = (
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def _fuente(tamano: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for ruta in FUENTES:
        if Path(ruta).exists():
            try:
                return ImageFont.truetype(ruta, tamano)
            except OSError:
                continue
    return ImageFont.load_default()


def _recortar(dibujo: ImageDraw.ImageDraw, texto: str, fuente, ancho: int) -> str:
    """Acorta el texto con puntos suspensivos hasta que entre en `ancho`.

    Sin esto, un título largo se sale de la imagen y se pierde justo la parte que
    distingue una entrega de otra.
    """
    if dibujo.textlength(texto, font=fuente) <= ancho:
        return texto
    corte = texto
    while corte and dibujo.textlength(corte + "…", font=fuente) > ancho:
        corte = corte[:-1]
    return (corte.rstrip() + "…") if corte else "…"


def _hora(marca: str) -> str:
    """La hora de vencimiento, o nada si el recordatorio es de todo el día."""
    try:
        return datetime.strptime(marca, "%Y-%m-%d %H:%M").strftime("%H:%M")
    except (TypeError, ValueError):
        return ""


def dibujar(
    destino: Path,
    dia: date,
    filas: list[dict] | None = None,
    ahora: datetime | None = None,
) -> Path:
    """Dibuja la agenda de `dia` y devuelve la ruta del PNG.

    `filas` son dicts con `titulo`, `categoria` y `vence_en`, tal como los
    devuelve `recordatorios.listar`. Si no hay nada, la tarjeta lo dice en vez de
    salir vacía: una imagen en blanco parece un error.
    """
    # Se ordena acá y no se confía en el llamante: una agenda con las horas
    # salteadas se lee mal aunque los datos estén bien.
    filas = sorted(filas or [], key=lambda fila: (fila.get("vence_en", ""), fila.get("titulo", "")))
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)

    alto = ALTO_MAXIMO
    imagen = Image.new("RGB", (ANCHO, alto), FONDO)
    dibujo = ImageDraw.Draw(imagen)

    # Cabecera: el día grande y la fecha debajo. Es lo que el usuario pidió
    # arriba y lo primero que se mira.
    grande = _fuente(92)
    mediano = _fuente(40)
    dibujo.text((MARGEN, 84), DIAS[dia.weekday()], font=grande, fill=TEXTO)
    dibujo.text(
        (MARGEN, 196),
        f"{dia.day} de {MESES[dia.month - 1]} de {dia.year}",
        font=mediano,
        fill=ACENTO,
    )
    dibujo.line((MARGEN, 272, ANCHO - MARGEN, 272), fill=LINEA, width=3)

    ancho_texto = ANCHO - 2 * MARGEN

    if not filas:
        dibujo.text(
            (MARGEN, 340),
            "Sin entregas este día.",
            font=_fuente(52),
            fill=SUAVE,
        )
        return _guardar(_recortar_alto(imagen, ALTO_MINIMO), destino)

    visibles = filas[:MAXIMO_FILAS]
    sobran = len(filas) - len(visibles)

    # El alto de cada fila se reparte en lo que queda de tarjeta: con dos
    # entregas quedan renglones cómodos, con nueve se aprietan pero entran.
    desde = 330
    alto_fila = min(150, (ALTO_MAXIMO - desde - 110) // max(len(visibles), 1))
    alto = desde + alto_fila * len(visibles) + (70 if sobran else 40)

    tamano = max(30, min(46, alto_fila // 2))
    fuente_titulo = _fuente(tamano)
    fuente_detalle = _fuente(max(24, tamano - 12))

    for indice, fila in enumerate(visibles):
        y = desde + indice * alto_fila
        hora = _hora(fila.get("vence_en", ""))
        x_texto = MARGEN

        if hora:
            dibujo.text((MARGEN, y), hora, font=fuente_titulo, fill=ACENTO)
            x_texto = MARGEN + 150

        titulo = _recortar(
            dibujo, str(fila.get("titulo", "")), fuente_titulo, ANCHO - x_texto - MARGEN
        )
        dibujo.text((x_texto, y), titulo, font=fuente_titulo, fill=TEXTO)

        detalle = str(fila.get("categoria", "") or "").strip()
        if detalle:
            dibujo.text(
                (x_texto, y + tamano + 8),
                _recortar(
                    dibujo, detalle, fuente_detalle, ANCHO - x_texto - MARGEN
                ),
                font=fuente_detalle,
                fill=SUAVE,
            )

        if indice < len(visibles) - 1:
            y_linea = y + alto_fila - 18
            dibujo.line((MARGEN, y_linea, ANCHO - MARGEN, y_linea), fill=LINEA, width=2)

    if sobran:
        dibujo.text(
            (MARGEN, alto - 62),
            f"y {sobran} más",
            font=_fuente(38),
            fill=SUAVE,
        )

    return _guardar(_recortar_alto(imagen, alto), destino)


def _recortar_alto(imagen: Image.Image, alto: int) -> Image.Image:
    """Deja la tarjeta del alto justo. Recortar nunca corta texto: solo sobra fondo."""
    if alto >= imagen.height:
        return imagen
    return imagen.crop((0, 0, imagen.width, max(alto, ALTO_MINIMO)))


def _guardar(imagen: Image.Image, destino: Path) -> Path:
    """Escribe el PNG y cierra. En Windows un fichero abierto no se puede reescribir."""
    with imagen:
        imagen.save(destino, format="PNG", optimize=True)
    return destino


def ruta_de(carpeta: Path, dia: date) -> Path:
    """Un fichero por día: la agenda de hoy pisa la de hoy, no se acumula."""
    return Path(carpeta) / f"agenda-{dia.isoformat()}.png"```

### `core/telegram.py` — sólo las piezas de este módulo

```python
API = "https://api.telegram.org/bot{token}/{metodo}"


REACCION = "👀"


ESPERA_LIMITE = 5.0


INTENTOS_LIMITE = 3


class LimiteDeTelegram(RuntimeError):
    """Telegram pidió esperar antes de volver a preguntar.

    `retry_after` son los segundos que dijo el cuerpo, o `None` si no los dijo;
    `metodo` es la llamada que se topó con el límite. El bucle espera y sigue; la
    pantalla lo pinta en vez de mostrar un 500.
    """

    def __init__(self, metodo: str, retry_after: float | None = None) -> None:
        self.metodo = metodo
        self.retry_after = retry_after
        self.segundos = ESPERA_LIMITE if retry_after is None else retry_after
        super().__init__(f"Telegram pidió esperar {_con_segundos(self.segundos)}")


def _con_segundos(valor: float) -> str:
    """«7 s» y no «7.0 s»: lo que se pinta lo lee una persona."""
    entero = int(valor)
    return f"{entero} s" if entero == valor else f"{valor} s"


def _motivo_limite(error: "LimiteDeTelegram") -> str:
    """Lo que se pinta cuando el límite no se fue solo. Nunca un 500."""
    return f"{error}: reintentá la pasada en un rato"


def _espera_del_cuerpo(carga: dict) -> float:
    """Los segundos que pide un `429` que vino en el cuerpo, no en el estado."""
    parametros = carga.get("parameters") or {}
    try:
        return float(parametros.get("retry_after", ESPERA_LIMITE))
    except (TypeError, ValueError):
        return ESPERA_LIMITE


def _espera_pedida(error: Exception) -> float | None:
    """Cuántos segundos pidió Telegram, o `None` si el error no es un límite.

    Un `429` con un cuerpo ilegible sigue siendo un límite: se espera
    `ESPERA_LIMITE` en vez de tratarlo como un fallo opaco.
    """
    if getattr(error, "code", None) != 429:
        return None
    try:
        return _espera_del_cuerpo(json.loads(error.read().decode()))
    except Exception:  # noqa: BLE001 - sin cuerpo legible sigue siendo un 429
        return ESPERA_LIMITE


def _multipart(
    campos: dict, fichero: tuple[str, bytes, str]
) -> tuple[bytes, str]:
    """Un cuerpo `multipart/form-data` a mano: `sendPhoto` no acepta otra cosa.

    Telegram no lee un fichero de una URL con parámetros, así que la foto viaja
    como POST con partes separadas por una frontera. Se arma con la biblioteca
    estándar porque una dependencia nueva para tres cabeceras no se paga (S9).

    La frontera es aleatoria para que no pueda aparecer dentro de los bytes del
    fichero: una constante elegida a mano sí podría, y el cuerpo se cortaría en
    el sitio equivocado. Devuelve también el `Content-Type` que la anuncia, que
    es el que tiene que viajar en la petición.
    """
    frontera = os.urandom(8).hex()
    partes: list[bytes] = []
    for nombre, valor in campos.items():
        partes.append(
            (
                f"--{frontera}\r\n"
                f'Content-Disposition: form-data; name="{nombre}"\r\n\r\n'
                f"{valor}\r\n"
            ).encode("utf-8")
        )
    nombre_fichero, datos, mime = fichero
    partes.append(
        (
            f"--{frontera}\r\n"
            f'Content-Disposition: form-data; name="photo"; '
            f'filename="{nombre_fichero}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode("utf-8")
        + datos
        + b"\r\n"
    )
    partes.append(f"--{frontera}--\r\n".encode("utf-8"))
    return b"".join(partes), f"multipart/form-data; boundary={frontera}"


def llamar(
    token_: str,
    metodo: str,
    *,
    _adjunto: tuple[str, bytes, str] | None = None,
    **parametros,
) -> object:
    """La única salida a la red del bot.

    Todo lo demás se prueba sin token y sin red: los tests cambian esta función
    por una de mentira y miran qué se le pidió. También la foto sale por acá:
    con `_adjunto` la misma llamada viaja como POST multipart (`_multipart`),
    porque `sendPhoto` no acepta el fichero en el querystring.

    Un `429` no es un error: se espera lo que Telegram pide en `retry_after` y se
    repite la misma llamada, con los mismos parámetros. Si el límite sigue
    después de `INTENTOS_LIMITE` intentos levanta `LimiteDeTelegram`, y quien
    llama decide —el bucle espera y vuelve, el botón lo pinta—.
    """
    url = API.format(token=token_, metodo=metodo)
    if _adjunto is not None:
        cuerpo, tipo = _multipart(parametros, _adjunto)
        peticion = urllib.request.Request(
            url, data=cuerpo, headers={"Content-Type": tipo}
        )
    else:
        if parametros:
            url += "?" + urllib.parse.urlencode(parametros)
        peticion = url
    intento = 0
    while True:
        intento += 1
        causa = None
        try:
            with urllib.request.urlopen(peticion, timeout=70) as respuesta:
                carga = json.loads(respuesta.read().decode())
        except urllib.error.HTTPError as error:
            espera = _espera_pedida(error)
            if espera is None:
                raise
            causa = error
        else:
            if carga.get("error_code") == 429:
                # Un proxy puede devolver el límite con un 200: el cuerpo manda.
                espera = _espera_del_cuerpo(carga)
            elif not carga.get("ok"):
                raise RuntimeError(f"{metodo}: {carga}")
            else:
                return carga["result"]
        if intento >= INTENTOS_LIMITE:
            raise LimiteDeTelegram(metodo, espera) from causa
        time.sleep(espera)


LIMITE_MENSAJE = 4096


def trocear(texto: str, limite: int = LIMITE_MENSAJE) -> list[str]:
    """Parte el texto en trozos que Telegram acepta, en orden y sin perder nada.

    Un texto que entra en un mensaje vuelve como una lista de uno: el caso
    normal —la respuesta corta— sigue siendo una sola llamada.
    """
    if len(texto) <= limite:
        return [texto]
    trozos: list[str] = []
    resto = texto
    while len(resto) > limite:
        corte = _corte(resto, limite)
        trozos.append(resto[:corte])
        resto = resto[corte:]
    if resto:
        trozos.append(resto)
    return trozos


def _corte(resto: str, limite: int) -> int:
    """Dónde terminar el trozo: lo más cerca del límite sin partir una palabra.

    Se prefiere el final de un párrafo, después el de una línea y después un
    espacio. Un corte que dejaría el trozo a menos de la mitad de su capacidad no
    es un corte sino un trozo diminuto —un párrafo al principio y 4090 caracteres
    de castigo—: en ese caso se baja de nivel. Si el texto es una sola palabra
    más larga que el límite no hay nada que respetar y se corta donde entra.
    """
    finales = [
        _tras(resto, "\n\n", limite),
        _tras(resto, "\n", limite),
        _tras(resto, " ", limite),
    ]
    minimo = limite // 2
    for final in finales:
        if final and final >= minimo:
            return final
    return max(finales) or limite


def _tras(resto: str, separador: str, limite: int) -> int:
    """La posición justo después del último `separador` que entra, o 0."""
    indice = resto.rfind(separador, 0, limite)
    return 0 if indice < 0 else indice + len(separador)


def responder(token_: str, chat_id, texto: str) -> None:
    """Manda la respuesta al chat, en los mensajes que hagan falta.

    Un texto que entra en un mensaje es una sola llamada, como siempre; uno más
    largo se trocea (`trocear`) y se manda en orden, porque Telegram rechaza más
    de `LIMITE_MENSAJE` caracteres y una respuesta larga no puede quedarse sin
    llegar. Un fallo de red no puede tumbar el bucle: se cuenta en la salida de
    error y se sigue con el trozo siguiente, que puede entrar igual.
    """
    trozos = trocear(texto)
    for numero, trozo in enumerate(trozos, start=1):
        try:
            llamar(token_, "sendMessage", chat_id=chat_id, text=trozo)
        except Exception as error:  # noqa: BLE001 - el bucle no muere por red
            cual = "" if len(trozos) == 1 else f" (trozo {numero} de {len(trozos)})"
            print(
                f"telegram: no se pudo responder{cual} "
                f"({type(error).__name__}: {error})",
                file=sys.stderr,
            )


def enviar_foto(token_: str, chat_id, ruta, pie: str = "") -> int | None:
    """Manda una imagen al chat y devuelve su `message_id`, o `None`.

    La agenda del día es una sola foto y no diez mensajes (S9): lo que el
    usuario pidió es abrir el móvil y ver el día entero de una vez. El pie es
    opcional, y cuando viene vacío no se manda `caption` —una clave vacía deja
    el mensaje con un pie en blanco en vez de sin pie—.

    Sin token o sin fichero no se llama a la API: no hay nada que mandar y la
    red no hace falta para saberlo. Cualquier otra cosa —red, JSON raro— se
    cuenta en la salida de error y devuelve `None`, igual que `responder`: el
    bucle del bot no puede morir por no poder mandar una foto.
    """
    if not (token_ or "").strip():
        return None
    camino = Path(ruta)
    if not camino.is_file():
        return None
    try:
        datos = camino.read_bytes()
        parametros: dict = {"chat_id": chat_id}
        if pie:
            parametros["caption"] = pie
        resultado = llamar(
            token_,
            "sendPhoto",
            _adjunto=(camino.name, datos, _mime(camino)),
            **parametros,
        )
    except Exception as error:  # noqa: BLE001 - el bucle no muere por no mandar
        print(
            f"telegram: no se pudo mandar la foto "
            f"({type(error).__name__}: {error})",
            file=sys.stderr,
        )
        return None
    try:
        return int(resultado["message_id"])
    except (KeyError, TypeError, ValueError):
        # Una respuesta sin `message_id` no es un fallo que haya que contar dos
        # veces: la foto puede haber llegado y lo único que falta es el id.
        return None


def _mime(camino: Path) -> str:
    """El tipo por extensión; lo desconocido viaja como binario.

    Telegram no deduce el tipo de un `sendPhoto`: si manda `octet-stream` lo
    trata como documento y la foto deja de verse en el chat.
    """
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
    }.get(camino.suffix.lower(), "application/octet-stream")


def reaccionar(token_: str, chat_id, message_id, emoji: str = REACCION) -> None:
    """La reacción al mensaje. Best-effort: si la API no la acepta, no pasa nada.

    `👀` al recibir y `👍` al quedar ingerido. Telegram sólo acepta su lista
    cerrada de emojis como reacción, así que una que no esté ahí no es un error
    del bot: es una reacción que se pierde, y el registro no depende de ella.
    """
    if message_id is None:
        return
    try:
        llamar(
            token_,
            "setMessageReaction",
            chat_id=chat_id,
            message_id=message_id,
            reaction=json.dumps([{"type": "emoji", "emoji": emoji}]),
        )
    except Exception:  # noqa: BLE001 - la reacción es cortesía, no información
        pass```

### `core/db.py` — el esquema que usa

```sql
ESQUEMA_RECORDATORIOS = """
CREATE TABLE IF NOT EXISTS recordatorio (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo     TEXT    NOT NULL,
    -- Asignatura o proyecto. Es por donde se consulta «las entregas de
    -- Historia», y por eso agrupa la respuesta (S5).
    categoria  TEXT    NOT NULL DEFAULT '',
    vence_en   TEXT    NOT NULL,
    avisa_en   TEXT    NOT NULL,
    repite     INTEGER NOT NULL DEFAULT 1,
    estado     TEXT    NOT NULL DEFAULT 'pendiente',
    creado_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS recordatorio_vence
    ON recordatorio (estado, vence_en);

-- Cada aviso enviado es una fila, no una columna: un recordatorio avisa todos
-- los días hasta que se entrega, y `message_id` es lo que permite reconocer la
-- reacción del usuario a *ese* mensaje (`message_reaction`) y darlo por
-- atendido sin teclear nada (S3).
CREATE TABLE IF NOT EXISTS recordatorio_aviso (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    recordatorio_id INTEGER NOT NULL REFERENCES recordatorio (id) ON DELETE CASCADE,
    message_id      INTEGER NOT NULL DEFAULT 0,
    enviado_at      TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS recordatorio_aviso_message
    ON recordatorio_aviso (message_id);
```

## 5. Los tests que ya existen

```python
# --- tests/test_recordatorios.py ---
"""Recordatorios: dos fechas, fecha validada y una consulta que se puede leer.

La fecha se valida al guardar porque el usuario creía que el 7 de diciembre de
2026 caía en sábado y cae en lunes: una fecha imposible guardada es peor que un
error en el momento de decirla (`odd/tasks/recordatorios.md`, S6).
"""

from __future__ import annotations

import pytest

from core import db, recordatorios


@pytest.fixture()
def conn(tmp_path):
    conexion = db.conectar(tmp_path / "recordatorios.db")
    db.inicializar(conexion, [], version=1)
    yield conexion
    conexion.close()


def test_la_migracion_crea_las_tablas_sin_tocar_la_bandeja(conn):
    columnas = {f["name"] for f in conn.execute("PRAGMA table_info(recordatorio)")}
    assert {"id", "titulo", "categoria", "vence_en", "avisa_en", "estado"} <= columnas
    avisos = {f["name"] for f in conn.execute("PRAGMA table_info(recordatorio_aviso)")}
    assert {"recordatorio_id", "message_id"} <= avisos


def test_una_fecha_imposible_se_rechaza_al_guardar():
    with pytest.raises(recordatorios.FechaInvalida):
        recordatorios.momento("2026-02-30 09:00")
    with pytest.raises(recordatorios.FechaInvalida):
        recordatorios.momento("2026-13-01")


def test_una_fecha_sin_hora_es_el_final_del_dia():
    assert recordatorios.momento("2026-12-12") == recordatorios.momento(
        "2026-12-12 23:59"
    )


def test_el_dia_de_la_semana_se_dice_en_el_resumen():
    """El usuario creía que el 7 de diciembre de 2026 era sábado: es lunes."""
    assert recordatorios.dia_de("2026-12-07") == "lunes"
    assert recordatorios.dia_de("2026-12-05") == "sábado"


def test_una_base_anterior_gana_las_tablas_y_conserva_sus_filas(tmp_path):
    """La base del usuario ya tiene la bandeja: migrar no puede perder nada."""
    conexion = db.conectar(tmp_path / "vieja.db")
    conexion.executescript(
        """
        CREATE TABLE telegram_update (
            update_id   INTEGER PRIMARY KEY,
            chat_id     INTEGER,
            user_id     INTEGER,
            message_id  INTEGER,
            texto       TEXT NOT NULL DEFAULT '',
            recibido_at TEXT NOT NULL,
            estado      TEXT NOT NULL DEFAULT 'pendiente',
            destino     TEXT,
            respuesta   TEXT,
            motivo      TEXT,
            clasificacion TEXT,
            revisado_at TEXT,
            clasificacion_sugerida TEXT
        );

        CREATE INDEX IF NOT EXISTS telegram_update_estado
            ON telegram_update (estado, update_id);
        """
    )
    conexion.execute(
        "INSERT INTO telegram_update (update_id, texto, recibido_at) VALUES (?, ?, ?)",
        (7, "un mensaje que ya estaba", "2026-11-22 10:00:00"),
    )

    db.inicializar(conexion, [], version=1)

    assert conexion.execute("SELECT COUNT(*) AS c FROM telegram_update").fetchone()[
        "c"
    ] == 1
    assert connexion_texto(conexion) == "un mensaje que ya estaba"
    assert {
        f["name"] for f in conexion.execute("PRAGMA table_info(recordatorio)")
    }, "la tabla nueva no se creó"
    conexion.close()


def connexion_texto(conexion):
    return conexion.execute("SELECT texto FROM telegram_update WHERE update_id = 7").fetchone()[
        "texto"
    ]


def test_la_migracion_es_idempotente(conn):
    assert db.inicializar(conn, [], version=1) in ("creada", "igual")
    assert db.inicializar(conn, [], version=1) in ("creada", "igual")
    assert recordatorios.crear(conn, "Uno", "", "2026-12-05") > 0


def test_crear_guarda_el_aviso_antes_del_vencimiento(conn):
    ident = recordatorios.crear(
        conn,
        titulo="Trabajo de Historia",
        categoria="Historia",
        vence_en="2026-12-12",
    )
    fila = recordatorios.leer(conn, ident)
    assert fila["estado"] == "pendiente"
    assert fila["vence_en"] == "2026-12-12 23:59"
    # Tres días antes, a las 9 de la mañana: margen para hacer el trabajo.
    assert fila["avisa_en"] == "2026-12-09 09:00"


def test_un_aviso_pedido_para_el_pasado_se_adelanta_a_ahora(conn):
    ident = recordatorios.crear(
        conn,
        titulo="Entrega de mañana",
        vence_en="2026-12-08",
        ahora=recordatorios.momento("2026-12-07 10:00"),
    )
    fila = recordatorios.leer(conn, ident)
    assert fila["avisa_en"] == "2026-12-07 10:00"


def test_listar_devuelve_las_entregas_ordenadas_por_fecha(conn):
    recordatorios.crear(conn, titulo="B", vence_en="2026-12-20")
    recordatorios.crear(conn, titulo="A", vence_en="2026-12-05")
    titulos = [f["titulo"] for f in recordatorios.listar(conn)]
    assert titulos == ["A", "B"]


def test_listar_filtra_por_categoria_y_por_estado(conn):
    recordatorios.crear(conn, "Uno", "Historia", "2026-12-05")
    recordatorios.crear(conn, "Dos", "Mates", "2026-12-06")
    solo_historia = recordatorios.listar(conn, categoria="Historia")
    assert [f["titulo"] for f in solo_historia] == ["Uno"]

    ident = solo_historia[0]["id"]
    recordatorios.marcar(conn, ident, "entregado")
    assert [f["titulo"] for f in recordatorios.listar(conn, estado="pendiente")] == [
        "Dos"
    ]


def test_marcar_no_toca_las_demas_filas(conn):
    uno = recordatorios.crear(conn, "Uno", "", "2026-12-05")
    dos = recordatorios.crear(conn, "Dos", "", "2026-12-06")
    recordatorios.marcar(conn, uno, "entregado")
    assert recordatorios.leer(conn, dos)["estado"] == "pendiente"


def test_un_estado_inventado_no_se_guarda(conn):
    ident = recordatorios.crear(conn, "Uno", "", "2026-12-05")
    with pytest.raises(ValueError):
        recordatorios.marcar(conn, ident, "quizas")
    assert recordatorios.leer(conn, ident)["estado"] == "pendiente"


def test_la_hora_es_la_de_madrid_y_cambia_con_el_horario_de_verano():
    """España es +1 en invierno y +2 en verano: el aviso no puede moverse."""
    from datetime import datetime

    assert recordatorios.en_madrid(datetime(2026, 1, 15, 12, 0)) == datetime(
        2026, 1, 15, 13, 0
    )
    assert recordatorios.en_madrid(datetime(2026, 7, 15, 12, 0)) == datetime(
        2026, 7, 15, 14, 0
    )


def test_ahora_es_la_hora_de_madrid_y_no_la_del_sistema():
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    esperado = datetime.now(ZoneInfo("Europe/Madrid")).replace(tzinfo=None)
    assert abs(recordatorios.ahora() - esperado) < timedelta(seconds=2)


def test_crear_sin_reloj_usa_la_hora_de_madrid(conn):
    ident = recordatorios.crear(conn, "Uno", "", "2030-01-01")
    creado = recordatorios.leer(conn, ident)["creado_at"]
    assert creado.startswith(str(recordatorios.ahora().year))
# --- tests/test_agenda.py ---
"""La agenda del día, en una sola imagen: diez entregas no son diez mensajes."""

from __future__ import annotations

from datetime import date

import pytest
from PIL import Image

from core import agenda


@pytest.fixture()
def entrega():
    return {
        "titulo": "Trabajo de Historia",
        "categoria": "Historia",
        "vence_en": "2026-12-07 18:00",
    }


def test_la_agenda_se_dibuja_como_png_del_tamano_previsto(tmp_path, entrega):
    ruta = agenda.dibujar(tmp_path / "agenda.png", date(2026, 12, 7), [entrega])
    assert ruta.exists()
    with Image.open(ruta) as imagen:
        assert imagen.format == "PNG"
        assert imagen.width == agenda.ANCHO
        assert agenda.ALTO_MINIMO <= imagen.height <= agenda.ALTO_MAXIMO


def test_la_imagen_tiene_algo_dibujado_y_no_es_un_fondo_liso(tmp_path, entrega):
    ruta = agenda.dibujar(tmp_path / "agenda.png", date(2026, 12, 7), [entrega])
    with Image.open(ruta) as imagen:
        colores = imagen.convert("RGB").getcolors(maxcolors=100000)
    assert len(colores) > 20


def test_un_dia_sin_entregas_tambien_es_una_imagen(tmp_path):
    ruta = agenda.dibujar(tmp_path / "vacia.png", date(2026, 12, 7), [])
    with Image.open(ruta) as imagen:
        assert imagen.height < agenda.ALTO_MAXIMO


def test_treinta_entregas_caben_recortadas_y_no_rompen_la_imagen(tmp_path, entrega):
    muchas = [dict(entrega, titulo=f"Entrega {n}") for n in range(30)]
    ruta = agenda.dibujar(tmp_path / "muchas.png", date(2026, 12, 7), muchas)
    with Image.open(ruta) as imagen:
        assert imagen.height <= agenda.ALTO_MAXIMO


def test_un_titulo_larguisimo_no_se_sale_de_la_imagen(tmp_path):
    ruta = agenda.dibujar(
        tmp_path / "largo.png",
        date(2026, 12, 7),
        [{"titulo": "Un trabajo " * 40, "categoria": "Cate", "vence_en": "2026-12-07 18:00"}],
    )
    assert ruta.exists()


def test_el_nombre_del_fichero_lleva_la_fecha(tmp_path, entrega):
    destino = agenda.ruta_de(tmp_path, date(2026, 12, 7))
    assert destino.name == "agenda-2026-12-07.png"
    assert agenda.dibujar(destino, date(2026, 12, 7), [entrega]).exists()
# --- tests/test_telegram_foto.py ---
"""Mandar una imagen a Telegram: multipart a mano, sin dependencias nuevas.

La tarjeta de la agenda no sirve de nada si no llega al móvil, y `llamar` sólo
sabía hacer GET con parámetros en la URL. Estas pruebas vigilan que el cuerpo
multipart sea válido y que un fallo de red no tumbe el bucle del bot.
"""

from __future__ import annotations

import io
import json

import pytest

from core import telegram


def test_el_cuerpo_multipart_lleva_los_campos_y_el_fichero():
    cuerpo, tipo = telegram._multipart(
        {"chat_id": 42, "caption": "Agenda"},
        ("agenda.png", b"\x89PNG datitos", "image/png"),
    )
    frontera = tipo.split("boundary=")[1]
    assert f"--{frontera}".encode() in cuerpo
    assert b'name="chat_id"' in cuerpo
    assert b"42" in cuerpo
    assert b'name="caption"' in cuerpo
    assert b"Agenda" in cuerpo
    assert b'filename="agenda.png"' in cuerpo
    assert b"Content-Type: image/png" in cuerpo
    assert b"\x89PNG datitos" in cuerpo
    assert cuerpo.rstrip().endswith(f"--{frontera}--".encode())


def test_el_texto_no_ascii_viaja_en_utf8():
    cuerpo, _ = telegram._multipart(
        {"caption": "Día de nieve"}, ("a.png", b"x", "image/png")
    )
    assert "Día de nieve".encode("utf-8") in cuerpo


@pytest.fixture()
def foto(tmp_path):
    ruta = tmp_path / "agenda.png"
    ruta.write_bytes(b"\x89PNG de mentira")
    return ruta


def test_enviar_foto_manda_el_fichero_y_devuelve_el_message_id(foto, monkeypatch):
    visto = {}

    def falso(token_, metodo, **parametros):
        visto["token"] = token_
        visto["metodo"] = metodo
        visto.update(parametros)
        return {"message_id": 77}

    monkeypatch.setattr(telegram, "llamar", falso)
    ident = telegram.enviar_foto("TOKEN", 42, foto, pie="Agenda de hoy")

    assert ident == 77
    assert visto["metodo"] == "sendPhoto"
    assert visto["chat_id"] == 42
    assert visto["caption"] == "Agenda de hoy"
    nombre, datos, mime = visto["_adjunto"]
    assert nombre == "agenda.png"
    assert datos == b"\x89PNG de mentira"
    assert mime == "image/png"


def test_sin_pie_no_se_manda_caption(foto, monkeypatch):
    visto = {}
    monkeypatch.setattr(
        telegram, "llamar", lambda t, m, **p: visto.update(p) or {"message_id": 1}
    )
    telegram.enviar_foto("TOKEN", 42, foto)
    assert "caption" not in visto


def test_un_fichero_que_no_existe_no_revienta(monkeypatch, tmp_path):
    monkeypatch.setattr(
        telegram, "llamar", lambda *a, **k: pytest.fail("no debió llamar a la API")
    )
    assert telegram.enviar_foto("TOKEN", 42, tmp_path / "no-existe.png") is None


def test_sin_token_no_se_llama_a_la_api(monkeypatch, foto):
    monkeypatch.setattr(
        telegram, "llamar", lambda *a, **k: pytest.fail("no debió llamar a la API")
    )
    assert telegram.enviar_foto("", 42, foto) is None


def test_un_fallo_de_red_devuelve_none_y_no_tumba_el_bucle(foto, monkeypatch):
    def revienta(*a, **k):
        raise OSError("sin red")

    monkeypatch.setattr(telegram, "llamar", revienta)
    assert telegram.enviar_foto("TOKEN", 42, foto) is None


def test_llamar_con_adjunto_hace_post_multipart(monkeypatch, foto):
    """El cuerpo tiene que ser un POST de verdad, no una URL con parámetros."""
    capturado = {}

    class Respuesta(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def falso_urlopen(peticion, timeout=None):
        capturado["url"] = peticion.full_url
        capturado["datos"] = peticion.data
        capturado["tipo"] = peticion.get_header("Content-type")
        return Respuesta(json.dumps({"ok": True, "result": {"message_id": 9}}).encode())

    monkeypatch.setattr(telegram.urllib.request, "urlopen", falso_urlopen)
    salida = telegram.llamar(
        "TOKEN",
        "sendPhoto",
        _adjunto=("agenda.png", b"PNG", "image/png"),
        chat_id=42,
    )

    assert salida == {"message_id": 9}
    assert capturado["url"].endswith("/sendPhoto")
    assert "?" not in capturado["url"]
    assert capturado["tipo"].startswith("multipart/form-data; boundary=")
    assert b"PNG" in capturado["datos"]
```

## 6. Lo que ya sé que falta (no gastes hallazgos acá)

- **No hay planificador**: nada recorre los recordatorios y manda avisos todavía. Existen
  la tabla y `recordatorio_aviso`, pero el envío es la tarea siguiente.
- **Las reacciones no se leen**: el bot manda, pero el `update` de tipo `message_reaction`
  todavía no se pide ni se procesa.
- **Crear un recordatorio hablando** no está implementado: hoy se crea llamando a
  `crear()` desde código.
- `agenda.dibujar()` y `telegram.enviar_foto()` **no están conectados** entre sí todavía.

## 7. Sospechas mías — confirmá o refutá cada una

Las dejo para que no pierdas tiempo, no porque crea que todas son ciertas:

1. **El cambio de hora.** Guardo hora local sin zona. En octubre las 02:30 existen dos
   veces y en marzo no existen. Un aviso programado en ese hueco, ¿se pierde o se duplica?
2. **`_mime()` por extensión**: un fichero `.PNG` en mayúsculas cae en
   `application/octet-stream`. ¿Telegram acepta eso como foto o lo rechaza?
3. **`filename` sin escapar** en el multipart: un nombre con comillas o con acentos,
   ¿rompe el cuerpo?
4. **`recordatorio_aviso` no tiene ningún escritor todavía**: ¿su diseño sirve para lo que
   viene, o hay que cambiarlo antes de que haya datos?
5. **El orden por texto** funciona porque el formato es fijo. ¿Hay un camino por el que
   pueda entrar una fecha con otro formato y romper el orden en silencio?
6. **La tarjeta con categorías largas**: el título se recorta, pero ¿y la categoría? ¿Y una
   fila sin hora, con hora en otra? ¿Se pisan las columnas?

## 8. Qué quiero de vuelta

1. Los hallazgos, ordenados por severidad, con línea y test que faltaría.
2. El veredicto sobre mis seis sospechas: confirmada, refutada o no concluyente.
3. Un párrafo: si tuvieras que arreglar **una sola cosa** antes de que esto se use a diario,
   cuál y por qué.
