"""Rutas web y API de captura, Notas, Bandeja de Telegram y miniaturas."""

from __future__ import annotations

import hashlib
import ipaddress
import re
import socket
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Body, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from core import router as rt
from core import telegram as tg
from modules import registry
from modules.capture import service as captura_service

_shell = None


def _de_shell(nombre: str, defecto):
    return getattr(_shell, nombre, defecto) if _shell is not None else defecto


# --- El refresco de Telegram -------------------------------------------------

VOLVER_TELEGRAM = ("/modulo/finance", "/bandeja")

MOTIVO_SIN_BOT = (
    "El bot no está escuchando: arrancalo con VICTORIA_TELEGRAM_BOT=1, "
    "o refrescá a mano cuando quieras."
)
MOTIVO_SIN_TOKEN = "Falta el token del bot: no hay a quién preguntar."
MOTIVO_SIN_ARRANCAR = "El bot estaba pedido pero no llegó a arrancar. Mirá la consola."

CLASIFICACIONES_DEL_PANEL = ("leer", "ver", "obsidian", "borrar", "nota")

FORMULARIOS_DE_OTRO_MODULO = {
    "deuda": {
        "url": "/modulo/finance/personal",
        "texto": "Cargar la deuda en Finanzas",
    },
    "posicion": {
        "url": "/modulo/cartera#form",
        "texto": "Cargar la posición en Cartera",
    },
}

AVISO_RECLASIFICADO = "reclasificado como {clave}"
AVISO_SIN_UPDATE = "no está en la bandeja: {update_id}"

MESES_CORTOS = (
    "ene", "feb", "mar", "abr", "may", "jun",
    "jul", "ago", "sep", "oct", "nov", "dic",
)


def _nombre_de_clasificacion(clave: str) -> str:
    """Cómo se llama una clasificación cuando la lee una persona (S3)."""
    etiqueta = tg.ETIQUETAS.get(clave, clave).replace("_", " ")
    return etiqueta[:1].upper() + etiqueta[1:] if etiqueta else etiqueta


def _cuando(marca: str) -> str:
    """La fecha del mensaje, corta y en castellano: «7 nov · 10:00»."""
    try:
        momento = datetime.strptime((marca or "")[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return marca or ""
    return f"{momento.day} {MESES_CORTOS[momento.month - 1]} · {momento:%H:%M}"


# --- La miniatura de un enlace (S1) -------------------------------------------

CARPETA_MINIATURAS = "miniaturas"
MINIATURA_TIEMPO = 4.0
MAXIMO_PAGINA = 512 * 1024
MAXIMO_IMAGEN = 1024 * 1024
MINIATURA_TIPOS = ("image/png", "image/jpeg", "image/webp", "image/gif")
AGENTE_MINIATURA = "VictorIA/1.0 (miniatura de la bandeja)"

_CLAVE_MINIATURA = re.compile(r"^[0-9a-f]{16}$")
_META = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_ATRIBUTO = re.compile(
    r"""([A-Za-z][A-Za-z0-9-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')"""
)


def _direccion_publica(ip: str) -> bool:
    """Si una dirección es de la web pública y no de casa (L4)."""
    try:
        direccion = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if getattr(direccion, "ipv4_mapped", None) is not None:
        direccion = direccion.ipv4_mapped
    return bool(
        direccion.is_global
        and not (
            direccion.is_private
            or direccion.is_loopback
            or direccion.is_link_local
            or direccion.is_multicast
            or direccion.is_reserved
            or direccion.is_unspecified
        )
    )


def _url_publica(url: str) -> bool:
    """Si la URL se puede pedir sin que el servidor salga de su red (L4)."""
    partes = urllib.parse.urlsplit(url or "")
    if partes.scheme not in ("http", "https"):
        return False
    nombre = (partes.hostname or "").strip()
    if not nombre:
        return False
    try:
        partes.port
    except ValueError:
        return False
    try:
        direcciones = socket.getaddrinfo(nombre, None, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        return False
    if not direcciones:
        return False
    return all(_direccion_publica(direccion[4][0]) for direccion in direcciones)


class _RedireccionSoloACasa(urllib.request.HTTPRedirectHandler):
    """Una redirección se sigue sólo si el destino sigue siendo la web pública."""

    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _de_shell("_url_publica", _url_publica)(newurl):
            raise urllib.error.HTTPError(
                req.full_url, code, "redirección fuera de casa", headers, fp
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _abrir_lectura():
    """El `opener` de las descargas: el de `urllib` con la redirección de casa."""
    return urllib.request.build_opener(_de_shell("_RedireccionSoloACasa", _RedireccionSoloACasa))


def _leer(url: str, *, maximo: int, tipos: tuple[str, ...]) -> bytes | None:
    """Los bytes de una URL pública, o `None`. Nunca levanta ni espera de más."""
    if not _de_shell("_url_publica", _url_publica)(url):
        return None
    peticion = urllib.request.Request(url, headers={"User-Agent": AGENTE_MINIATURA})
    timeout = _de_shell("MINIATURA_TIEMPO", MINIATURA_TIEMPO)
    try:
        with _de_shell("_abrir_lectura", _abrir_lectura)().open(peticion, timeout=timeout) as respuesta:
            tipo = (respuesta.headers.get_content_type() or "").lower()
            if tipo not in tipos:
                return None
            datos = respuesta.read(maximo + 1)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if not datos or len(datos) > maximo:
        return None
    return datos


def _og_image(pagina: str, base: str) -> str:
    """La URL de la `og:image` que declara el artículo, resuelta contra él (S1)."""
    for etiqueta in _META.findall(pagina or ""):
        atributos = {
            nombre.lower(): doble or simple
            for nombre, doble, simple in _ATRIBUTO.findall(etiqueta)
        }
        nombre = (atributos.get("property") or atributos.get("name") or "").strip()
        if nombre.lower() != "og:image":
            continue
        contenido = (atributos.get("content") or "").strip()
        if contenido:
            return urllib.parse.urljoin(base, contenido.replace("&amp;", "&"))
    return ""


def _tipo_de_imagen(datos: bytes) -> str:
    """El `Content-Type` que corresponde a los bytes guardados, o cadena vacía."""
    if datos[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if datos[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        return "image/webp"
    if datos[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return ""


def _bajar_miniatura(url: str) -> bytes | None:
    """La `og:image` del artículo en bytes, o `None` (S1, L4). Nunca levanta."""
    if not _de_shell("_url_publica", _url_publica)(url):
        return None
    leer_fn = _de_shell("_leer", _leer)
    pagina = leer_fn(
        url, maximo=MAXIMO_PAGINA, tipos=("text/html", "application/xhtml+xml")
    )
    if pagina is None:
        return None
    imagen = _de_shell("_og_image", _og_image)(pagina.decode("utf-8", "replace"), url)
    if not imagen:
        return None
    tipos_img = _de_shell("MINIATURA_TIPOS", MINIATURA_TIPOS)
    datos = leer_fn(imagen, maximo=MAXIMO_IMAGEN, tipos=tipos_img)
    if datos is None or not _tipo_de_imagen(datos):
        return None
    return datos


def _clave_de_miniatura(url: str) -> str:
    """El nombre corto de una miniatura: el hash de su URL."""
    return hashlib.sha256((url or "").encode("utf-8")).hexdigest()[:16]


def _ruta_miniatura(clave: str) -> Path:
    """Dónde vive una miniatura cacheada, bajo `data/` como los logos."""
    cfg_obj = _de_shell("config", None)
    return cfg_obj.datos / CARPETA_MINIATURAS / f"{clave}.img"


def _guardar_cache(destino: Path, datos: bytes) -> None:
    """Deja una imagen en su sitio sin dejar media imagen a la vista."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(".tmp")
    temporal.write_bytes(datos)
    temporal.replace(destino)


MINIATURA_ESPERA = 3 * 60 * 60


def _ruta_fallo(clave: str) -> Path:
    """Dónde vive la marca de un enlace que no tiene miniatura, bajo `data/`."""
    cfg_obj = _de_shell("config", None)
    return cfg_obj.datos / CARPETA_MINIATURAS / f"{clave}.ko"


def _en_espera(clave: str) -> bool:
    """Si ese enlace falló hace tan poco que no vale la pena reintentarlo."""
    try:
        caduca = float(_ruta_fallo(clave).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    return caduca > time.time()


def _marcar_fallo(clave: str) -> None:
    """Apunta que ese enlace no tiene miniatura, por `MINIATURA_ESPERA`."""
    ruta = _ruta_fallo(clave)
    espera = _de_shell("MINIATURA_ESPERA", MINIATURA_ESPERA)
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(f"{int(time.time() + espera)}\n", encoding="utf-8")
    except OSError:
        pass


def _miniatura_de(url: str) -> str:
    """La ruta propia de la miniatura de un enlace, bajándola la primera vez (S1)."""
    if not url:
        return ""
    clave = _clave_de_miniatura(url)
    destino = _ruta_miniatura(clave)
    if destino.is_file() and destino.stat().st_size:
        return f"/miniatura/{clave}"
    if _en_espera(clave):
        return ""
    datos = _de_shell("_bajar_miniatura", _bajar_miniatura)(url)
    if datos is None:
        _marcar_fallo(clave)
        return ""
    _de_shell("_guardar_cache", _guardar_cache)(destino, datos)
    return f"/miniatura/{clave}"


CARPETA_ADJUNTOS = "adjuntos"
MAXIMO_ADJUNTO = 5 * 1024 * 1024


def _clave_de_adjunto(file_id: str) -> str:
    """El nombre corto de la miniatura de un adjunto: el hash de su `file_id`."""
    return hashlib.sha256(f"adjunto:{file_id}".encode("utf-8")).hexdigest()[:16]


def _ruta_adjunto(clave: str) -> Path:
    """Dónde vive la miniatura de un adjunto cacheada, bajo `data/`."""
    cfg_obj = _de_shell("config", None)
    carpeta = _de_shell("CARPETA_ADJUNTOS", CARPETA_ADJUNTOS)
    return cfg_obj.datos / carpeta / f"{clave}.img"


def _url_de_archivo(token_: str, ruta: str) -> str:
    """La dirección de descarga de un archivo de la Bot API."""
    return f"https://api.telegram.org/file/bot{token_}/{ruta.lstrip('/')}"


def _leer_adjunto(url: str, *, maximo: int) -> bytes | None:
    """Los bytes de un archivo de Telegram, o `None`. Nunca levanta."""
    if not url.startswith("https://api.telegram.org/file/"):
        return None
    peticion = urllib.request.Request(url, headers={"User-Agent": AGENTE_MINIATURA})
    timeout = _de_shell("MINIATURA_TIEMPO", MINIATURA_TIEMPO)
    try:
        with _de_shell("_abrir_lectura", _abrir_lectura)().open(peticion, timeout=timeout) as respuesta:
            datos = respuesta.read(maximo + 1)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if not datos or len(datos) > maximo:
        return None
    return datos


def _bajar_adjunto(token_: str, file_id: str) -> bytes | None:
    """La imagen de una foto de Telegram, o `None` (S4). Nunca levanta."""
    if not token_ or not file_id:
        return None
    try:
        info = tg.llamar(token_, "getFile", file_id=file_id)
    except Exception:  # noqa: BLE001 - sin API la fila cae al monograma
        return None
    if not isinstance(info, dict):
        return None
    ruta = str(info.get("file_path") or "").strip()
    if not ruta:
        return None
    datos = _de_shell("_leer_adjunto", _leer_adjunto)(
        _url_de_archivo(token_, ruta), maximo=MAXIMO_ADJUNTO
    )
    if datos is None or not _tipo_de_imagen(datos):
        return None
    return datos


def _miniatura_de_adjunto(fila: dict) -> str:
    """La ruta de la miniatura de una foto, o cadena vacía (S4)."""
    if (fila.get("adjunto_tipo") or "").strip() != tg.ADJUNTO_FOTO:
        return ""
    if not (fila.get("adjunto_file_id") or "").strip():
        return ""
    return f"/adjunto/{fila.get('update_id')}/miniatura"


TITULO_LARGO = 90
PREVIEW_LARGO = 180
_URL_EN_TEXTO = re.compile(r"https?://\S+", re.IGNORECASE)
_EXTENSION = re.compile(
    r"\.(?:html?|php|aspx?|jpe?g|png|gif|webp|pdf|docx?|xlsx?|pptx?|zip|mp[34]|txt|csv)$",
    re.IGNORECASE,
)


def _recortar_palabras(texto: str, largo: int) -> str:
    """Recorta a `largo` caracteres sin partir una palabra por la mitad (S2)."""
    if len(texto) <= largo:
        return texto
    return texto[:largo].rsplit(" ", 1)[0].rstrip(" ,;:.·—-")


def _preview(texto: str) -> str:
    """El texto que escribió la persona, sin la URL y acotado (S2)."""
    sin_urls = _URL_EN_TEXTO.sub(" ", texto or "")
    return _recortar_palabras(" ".join(sin_urls.split()), PREVIEW_LARGO)


def _titulo_de_texto(texto: str) -> str:
    """El título de un mensaje sin enlace: su primera línea (S3)."""
    primera = (texto or "").strip().split("\n", 1)[0]
    limpio = " ".join(primera.split())
    if not re.search(r"[^\W\d_]", limpio):
        return ""
    return _recortar_palabras(limpio, TITULO_LARGO)


def _titulo_y_dominio(url: str) -> tuple[str, str]:
    """Cómo se llama un enlace sin escribirlo (S3): su último tramo, en palabras."""
    partes = urllib.parse.urlsplit(url or "")
    dominio = (partes.netloc or "").lower()
    if dominio.startswith("www."):
        dominio = dominio[len("www."):]
    tramo = next((t for t in reversed(partes.path.split("/")) if t.strip()), "")
    palabras = urllib.parse.unquote(tramo)
    palabras = _EXTENSION.sub("", palabras)
    palabras = " ".join(re.sub(r"[-_+]+", " ", palabras).split())
    if not palabras:
        return "", dominio
    if not re.search(r"[^\W\d_]", palabras):
        return "", dominio
    return palabras[:1].upper() + palabras[1:], dominio


def _nombre_de_adjunto(tipo: str) -> str:
    """Cómo se llama un adjunto cuando lo lee una persona (S4)."""
    return {
        tg.ADJUNTO_FOTO: "Foto",
        tg.ADJUNTO_DOCUMENTO: "Documento",
    }.get((tipo or "").strip(), "")


def _fila_de_bandeja(fila: dict) -> dict:
    """Una fila del panel lista para pintarse (S1, S2, S3, S4)."""
    clave = fila.get("clasificacion") or tg.SIN_CLASIFICAR
    texto = (fila.get("texto") or "").strip()
    preview = _preview(texto)

    entrada = captura_service.parsear(texto, clase="enlace") if texto else None
    url = (entrada.url if entrada is not None else "") or ""
    escrito = ""
    if url and entrada is not None and entrada.titulo != url:
        escrito = _recortar_palabras(
            " ".join(_URL_EN_TEXTO.sub(" ", entrada.titulo).split()), TITULO_LARGO
        )
    de_la_url, dominio = _titulo_y_dominio(url) if url else ("", "")
    adjunto = _nombre_de_adjunto(fila.get("adjunto_tipo") or "")
    nombre_del_adjunto = _titulo_de_texto(fila.get("adjunto_nombre") or "")
    titulo = (
        escrito or de_la_url or dominio or _titulo_de_texto(texto)
        or nombre_del_adjunto or adjunto
    )
    partes_del_adjunto = [
        parte
        for parte in (adjunto, nombre_del_adjunto)
        if parte and parte != titulo
    ]
    aporta = bool(preview) and preview != titulo and texto.count("\n") >= 1

    inicial = (dominio or adjunto or _nombre_de_clasificacion(clave))[:1].upper()
    return {
        **fila,
        "clasificacion_etiqueta": _nombre_de_clasificacion(clave),
        "titulo": titulo or "(sin texto)",
        "preview": preview if aporta else "",
        "url": url,
        "dominio": dominio,
        "miniatura": _miniatura_de_adjunto(fila) or _miniatura_de(url),
        "detalle_adjunto": " · ".join(partes_del_adjunto),
        "motivo": "" if adjunto else (fila.get("motivo") or ""),
        "inicial": inicial or "?",
        "cuando": _cuando(fila.get("recibido_at", "")),
    }


def _datos_cuarentena_captura(conn: sqlite3.Connection) -> dict:
    """Lee pendientes y propuestas listas de `cerebro_cuarentena` para Notas."""
    from core import cerebro

    try:
        return {
            "pendientes": cerebro.listar_cuarentena(conn, estado="pendiente", limite=20),
            "propuestas": cerebro.listar_cuarentena(conn, estado="propuesta_lista", limite=20),
        }
    except sqlite3.OperationalError:
        return {"pendientes": [], "propuestas": []}


def _datos_cerebro_notas(
    conn, q: str = "", nota_sel: str = "", pregunta: str = ""
) -> dict:
    """Estadísticas, búsqueda híbrida, preguntas y conexiones del Segundo Cerebro para Notas."""
    from core import cerebro

    vacio = {
        "total_notas": 0,
        "total_enlaces": 0,
        "q": q,
        "nota_sel": nota_sel,
        "pregunta": pregunta,
        "resultados": [],
        "respuesta_cerebro": None,
        "conexiones_ocultas": [],
        "grafo": None,
        "lint": None,
    }
    try:
        total_notas = conn.execute("SELECT COUNT(*) FROM cerebro_nota").fetchone()[0]
        total_enlaces = conn.execute("SELECT COUNT(*) FROM cerebro_enlace").fetchone()[0]
        resultados = cerebro.buscar_hibrido(conn, q, limite=12) if q else []
        respuesta_cerebro = (
            cerebro.preguntar_cerebro(conn, pregunta, limite=5, router=None)
            if pregunta
            else None
        )
        conexiones_ocultas = cerebro.descubrir_conexiones_ocultas(conn, limite=5)
        grafo = cerebro.grafo_nota(conn, nota_sel) if nota_sel else None
        if grafo and not grafo.get("ok"):
            grafo = None
        return {
            "total_notas": int(total_notas),
            "total_enlaces": int(total_enlaces),
            "q": q,
            "nota_sel": nota_sel,
            "pregunta": pregunta,
            "resultados": resultados,
            "respuesta_cerebro": respuesta_cerebro,
            "conexiones_ocultas": conexiones_ocultas,
            "grafo": grafo,
            "lint": cerebro.lint_vault(conn),
        }
    except sqlite3.OperationalError:
        return vacio


def _datos_telegram(conn, clasificacion: str = "") -> dict:
    """El estado del bot y lo que espera en la bandeja (S1, S2, S4)."""
    bot = _de_shell("_bot", None)
    escuchando = bool(bot is not None and bot.escuchando)
    en_la_nube = bool(bot is not None and bot.en_la_nube)
    motivo = ""
    if not escuchando and not en_la_nube:
        if not (tg.pedido() or tg.token()):
            motivo = MOTIVO_SIN_BOT
        elif not tg.token():
            motivo = MOTIVO_SIN_TOKEN
        else:
            motivo = MOTIVO_SIN_ARRANCAR
    filtro = clasificacion if clasificacion in tg.CLASIFICACIONES else ""
    cuenta = tg.conteo_por_clasificacion(conn)
    return {
        "escuchando": escuchando,
        "en_la_nube": en_la_nube,
        "motivo": motivo,
        "pendientes": [
            _fila_de_bandeja(fila)
            for fila in (
                tg.por_clasificacion(conn, filtro) if filtro else tg.pendientes(conn)
            )
        ],
        "total": tg.contar_pendientes(conn),
        "filtro": filtro,
        "etiqueta_filtro": _nombre_de_clasificacion(filtro),
        "clasificaciones": [
            {
                "clave": clave,
                "etiqueta": _nombre_de_clasificacion(clave),
                "cuenta": cuenta[clave],
                "activa": clave == filtro,
            }
            for clave in tg.CLASIFICACIONES
        ],
        "reclasificables": [
            {"clave": clave, "etiqueta": _nombre_de_clasificacion(clave)}
            for clave in CLASIFICACIONES_DEL_PANEL
        ],
        "vuelta_de_deuda": FORMULARIOS_DE_OTRO_MODULO["deuda"]["url"],
        "vuelta_de_posicion": FORMULARIOS_DE_OTRO_MODULO["posicion"]["url"],
    }


def crear_router(shell) -> APIRouter:
    """Construye el router de captura y bandeja leyendo estado dinámico desde `shell`."""
    global _shell
    _shell = shell
    router = APIRouter()

    def _vaults_de_captura(captura) -> list[dict]:
        """Vaults activos para indexar en `cerebro` respetando overrides del módulo."""
        from core import cerebro

        salida: list[dict] = []
        for v in getattr(captura, "_vaults", ()) or ():
            if not getattr(v, "presente", True):
                continue
            salida.append({
                "nombre": getattr(v, "nombre", "general"),
                "ruta": getattr(v, "ruta"),
                "excluir": getattr(v, "excluir", ()) or tuple(cerebro.EXCLUIR_DEFECTO),
                "incluir": getattr(v, "incluir", ()),
            })
        return salida or shell._vaults_para_cerebro()

    def _ejecutar_resolucion_captura(
        captura,
        *,
        tipo_origen: str,
        clave: str,
        accion: str,
        carpeta: str,
    ) -> dict:
        """Resuelve una nota/enlace tras leerla y sincroniza `cerebro` (A19)."""
        from core import cerebro

        resultado = captura.commands()["resolver"](
            tipo_origen, clave, accion, carpeta=carpeta
        )
        if not resultado.ok:
            return {
                "ok": False,
                "error": resultado.error,
                "aviso": f"no se pudo resolver: {resultado.error}",
            }

        vaults_idx = _vaults_de_captura(captura)
        respuesta: dict = {
            "ok": True,
            "accion": resultado.accion,
            "titulo": resultado.titulo,
            "ruta_rel": resultado.ruta_rel,
        }

        if resultado.accion == "quitar":
            try:
                with shell.conexion() as conn:
                    cerebro.indexar_vaults(conn, vaults_idx)
            except Exception:
                pass
            respuesta["aviso"] = f"quitada de pendientes: {resultado.titulo}"
            return respuesta

        with shell.conexion() as conn:
            idx_res = cerebro.indexar_vaults(conn, vaults_idx)
            respuesta["indexacion"] = {
                "total_notas": idx_res.get("total_notas", 0),
                "indexadas": idx_res.get("indexadas", 0),
                "actualizadas": idx_res.get("actualizadas", 0),
            }

            if resultado.accion == "integrar":
                respuesta["aviso"] = f"integrada en Obsidian: {resultado.ruta_rel}"
                return respuesta

            texto_rag = resultado.texto_nota or resultado.titulo
            triage = cerebro.clasificar_o_encolar(
                conn,
                texto_rag,
                titulo=resultado.titulo,
                ruta=resultado.ruta_rel,
                vault="general",
                tipo="destilar_nota",
            )

        respuesta["triage"] = triage
        if triage.get("modo") == "cuarentena":
            qid = triage.get("cuarentena_id")
            respuesta["aviso"] = (
                f"indexada en FTS5 ({resultado.ruta_rel}) y encolada en cuarentena #{qid}"
            )
        else:
            prop = triage.get("propuesta") or {}
            tags = prop.get("tags") or []
            detalle_tags = f" · tags: {', '.join(tags[:4])}" if tags else ""
            respuesta["aviso"] = (
                f"procesada para conocimiento en {resultado.ruta_rel}{detalle_tags}"
            )
        return respuesta

    def _reclasificar(update_id_crudo: str, clave: str) -> str:
        """Escribe la clasificación que el usuario eligió y dice qué contar (S5)."""
        if clave not in CLASIFICACIONES_DEL_PANEL:
            otro = FORMULARIOS_DE_OTRO_MODULO.get(clave)
            if otro is not None:
                return f"{clave} se carga en su formulario ({otro['url']}), no desde la bandeja"
            return (
                f"clasificación desconocida: {clave or '(vacía)'}. "
                f"Se puede {', '.join(CLASIFICACIONES_DEL_PANEL)}"
            )

        try:
            update_id = int(update_id_crudo)
        except (TypeError, ValueError):
            update_id = None

        with shell.conexion() as conn:
            estado = tg.estado_de(conn, update_id) if update_id is not None else None
            if estado is None:
                return AVISO_SIN_UPDATE.format(update_id=update_id_crudo)
            tg.marcar(conn, update_id, estado, clasificacion=clave, revisado=True)

        return AVISO_RECLASIFICADO.format(clave=clave)

    @router.get("/modulo/captura", response_class=HTMLResponse)
    def vista_notas(request: Request):
        """Notas: lo que ya está en Obsidian y la puerta para añadir (S2)."""
        captura = next((m for m in shell.modulos if m.nombre == "captura"), None)
        if captura is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )
        q = request.query_params.get("q", "").strip()
        nota_sel = request.query_params.get("nota", "").strip()
        pregunta = request.query_params.get("pregunta", "").strip()
        with shell.conexion() as conn:
            cuarentena = _datos_cuarentena_captura(conn)
            cerebro_notas = _datos_cerebro_notas(conn, q=q, nota_sel=nota_sel, pregunta=pregunta)
        return shell.plantillas.TemplateResponse(
            request, "notas.html",
            shell._contexto(
                request,
                activo="captura",
                datos=captura.queries()["bandeja"](),
                aviso=request.query_params.get("anadida", ""),
                carpetas_destino=("Conceptos", "Proyectos", "Master", "Bandeja/notas"),
                cuarentena=cuarentena,
                cerebro_notas=cerebro_notas,
            ),
        )

    @router.post("/modulo/captura/cuarentena/procesar")
    async def procesar_cuarentena_notas():
        """Procesa la cola pendiente del Segundo Cerebro desde Notas y redirige con 303."""
        from core import cerebro

        vault_dirs = {v["nombre"]: Path(v["ruta"]) for v in shell._vaults_para_cerebro()}

        def _correr():
            with shell.conexion() as conn:
                router_ia = rt.Router.desde_config(shell.config, conn=conn)

                def _llamar_grande(prompt_sistema: str, prompt_usuario: str) -> tuple[str, str]:
                    res = router_ia.enviar(
                        rt.Peticion(
                            pregunta=prompt_usuario,
                            contexto=prompt_sistema,
                            clasificacion="internal",
                            modelo="grande",
                            max_tokens=2500,
                        )
                    )
                    if not res.ok:
                        raise RuntimeError(res.error or "router rechazó la llamada")
                    return res.respuesta, f"{res.proveedor}/{res.modelo}"

                return cerebro.procesar_cuarentena(
                    conn, _llamar_grande, limite=5, vault_dirs=vault_dirs
                )

        res = await run_in_threadpool(_correr)
        procesados = len(res.get("procesados") or [])
        fallos = res.get("fallos") or []
        if procesados:
            aviso = f"cuarentena procesada: {procesados} propuesta(s) lista(s)"
        elif fallos:
            aviso = f"cuarentena sin procesar: {fallos[0].get('error', 'error')}"
        else:
            aviso = "cuarentena: no hay elementos pendientes"
        return RedirectResponse(
            "/modulo/captura?" + urllib.parse.urlencode({"anadida": aviso}),
            status_code=303,
        )

    @router.post("/modulo/captura/cuarentena/{item_id}/resolver")
    async def resolver_cuarentena_notas(item_id: int, request: Request):
        """Aprueba o descarta una propuesta de cuarentena desde Notas y redirige con 303."""
        from core import cerebro

        campos = shell._formulario(await request.body())
        decision = (campos.get("decision") or "").strip()
        with shell.conexion() as conn:
            res = cerebro.resolver_cuarentena(conn, item_id, decision)
        if res.get("ok"):
            aviso = f"cuarentena #{item_id} marcada como {res['estado']}"
        else:
            aviso = f"cuarentena: {res.get('error', 'error al resolver')}"
        return RedirectResponse(
            "/modulo/captura?" + urllib.parse.urlencode({"anadida": aviso}),
            status_code=303,
        )

    @router.get("/bandeja", response_class=HTMLResponse)
    def vista_bandeja(request: Request, clasificacion: str = ""):
        """La bandeja de Telegram, en su propia pantalla (S2, S4)."""
        with shell.conexion() as conn:
            telegram = _datos_telegram(conn, clasificacion)
        return shell.plantillas.TemplateResponse(
            request,
            "bandeja.html",
            shell._contexto(
                request,
                activo="bandeja",
                telegram=telegram,
                aviso_telegram=request.query_params.get("telegram", ""),
            ),
        )

    @router.post("/modulo/captura/anadir")
    async def anadir_nota(request: Request):
        """Añade una nota desde la pantalla de Notas y vuelve con 303 (A7)."""
        captura = next((m for m in shell.modulos if m.nombre == "captura"), None)
        if captura is None:
            return RedirectResponse("/modulo/captura", status_code=303)

        campos = shell._formulario(await request.body())

        def _anadir_en_su_hilo():
            return captura.commands()["anadir"](
                campos.get("titulo", ""),
                campos.get("contenido", ""),
                en_vault=shell._marcado(campos, "en_vault"),
            )

        resultado = await run_in_threadpool(_anadir_en_su_hilo)

        if not resultado.ok:
            aviso = f"no se añadió: {resultado.error}"
        elif resultado.duplicado:
            titulo = resultado.entrada.titulo if resultado.entrada else ""
            aviso = f"ya estaba: {titulo}"
        else:
            titulo = resultado.entrada.titulo if resultado.entrada else ""
            en_vault = bool(resultado.entrada and resultado.entrada.en_vault)
            donde = "en el vault" if en_vault else "sólo en VictorIA"
            aviso = f"añadida {donde}: {titulo}"

        return RedirectResponse(
            "/modulo/captura?" + urllib.parse.urlencode({"anadida": aviso}),
            status_code=303,
        )

    @router.post("/modulo/captura/resolver")
    async def resolver_nota_captura(request: Request):
        """A19: decide qué hacer tras leer una nota o enlace (integrar, RAG o quitar)."""
        captura = next((m for m in shell.modulos if m.nombre == "captura"), None)
        if captura is None:
            return RedirectResponse("/modulo/captura", status_code=303)

        campos = shell._formulario(await request.body())
        res = await run_in_threadpool(
            _ejecutar_resolucion_captura,
            captura,
            tipo_origen=campos.get("tipo_origen", ""),
            clave=campos.get("clave", ""),
            accion=campos.get("accion", ""),
            carpeta=campos.get("carpeta", "Conceptos"),
        )
        return RedirectResponse(
            "/modulo/captura?" + urllib.parse.urlencode({"anadida": res["aviso"]}),
            status_code=303,
        )

    @router.post("/api/captura/resolver")
    async def api_captura_resolver(cuerpo: dict = Body(...)):
        """API JSON para resolver una entrada pendiente de Notas (A19)."""
        captura = next((m for m in shell.modulos if m.nombre == "captura"), None)
        if captura is None:
            return {"ok": False, "error": "módulo no disponible"}
        return await run_in_threadpool(
            _ejecutar_resolucion_captura,
            captura,
            tipo_origen=str(cuerpo.get("tipo_origen") or ""),
            clave=str(cuerpo.get("clave") or ""),
            accion=str(cuerpo.get("accion") or ""),
            carpeta=str(cuerpo.get("carpeta") or "Conceptos"),
        )

    @router.get("/miniatura/{clave}")
    def miniatura_de_enlace(clave: str):
        """La miniatura de un enlace, del disco (`_miniatura_de`, S1)."""
        if not _CLAVE_MINIATURA.match(clave or ""):
            return Response(status_code=404)
        ruta = _ruta_miniatura(clave)
        if not (ruta.is_file() and ruta.stat().st_size):
            return Response(status_code=404)
        datos = ruta.read_bytes()
        return Response(
            datos,
            media_type=_tipo_de_imagen(datos) or "application/octet-stream",
            headers={"Cache-Control": "public, max-age=604800"},
        )

    @router.get("/adjunto/{update_id}/miniatura")
    def miniatura_de_adjunto(update_id: int):
        """La miniatura de una foto de la bandeja, pedida por su `file_id` (S4)."""
        try:
            conn = shell.abrir_conexion()
            try:
                fila = conn.execute(
                    "SELECT adjunto_tipo, adjunto_file_id FROM telegram_update "
                    "WHERE update_id = ?",
                    (update_id,),
                ).fetchone()
            finally:
                conn.close()
        except sqlite3.Error:
            return Response(status_code=404)
        if fila is None or (fila["adjunto_tipo"] or "").strip() != tg.ADJUNTO_FOTO:
            return Response(status_code=404)
        file_id = (fila["adjunto_file_id"] or "").strip()
        if not file_id:
            return Response(status_code=404)

        ruta = _ruta_adjunto(_clave_de_adjunto(file_id))
        if ruta.is_file() and ruta.stat().st_size:
            datos = ruta.read_bytes()
        else:
            datos = _bajar_adjunto(tg.token(), file_id)
            if datos is None:
                return Response(status_code=404)
            try:
                _de_shell("_guardar_cache", _guardar_cache)(ruta, datos)
            except OSError:
                pass

        return Response(
            datos,
            media_type=_tipo_de_imagen(datos) or "application/octet-stream",
            headers={"Cache-Control": "public, max-age=604800"},
        )

    @router.post("/telegram/refrescar")
    async def refrescar_telegram(request: Request):
        """Una pasada a Telegram pedida desde la pantalla (S1)."""
        campos = shell._formulario(await request.body())
        volver = campos.get("volver", "")
        if volver not in VOLVER_TELEGRAM:
            volver = "/"

        def _pasada_en_su_hilo():
            with shell.conexion() as conn:
                return tg.pasada(
                    tg.token(),
                    registry.comandos_telegram(shell.modulos),
                    whitelist=tg.permitidos(),
                    conn=conn,
                )

        resumen = await run_in_threadpool(_pasada_en_su_hilo)

        if not resumen["ok"]:
            aviso = f"no se pudo refrescar: {resumen['motivo']}"
        else:
            recibidos = resumen["recibidos"]
            nuevos = resumen["nuevos"]
            pendientes = resumen["pendientes"]
            aviso = (
                f"{recibidos} {'mensaje' if recibidos == 1 else 'mensajes'}, "
                f"{nuevos} {'nuevo' if nuevos == 1 else 'nuevos'}, "
                f"{pendientes} {'pendiente' if pendientes == 1 else 'pendientes'}"
            )

        return RedirectResponse(
            volver + "?" + urllib.parse.urlencode({"telegram": aviso}),
            status_code=303,
        )

    @router.post("/telegram/reclasificar")
    async def reclasificar_telegram(request: Request):
        """Fija la clasificación de un update desde el panel (S5)."""
        campos = shell._formulario(await request.body())
        volver = campos.get("volver", "")
        if volver not in VOLVER_TELEGRAM:
            volver = "/"
        filtro = campos.get("filtro", "")
        if filtro not in tg.CLASIFICACIONES:
            filtro = ""

        aviso = _reclasificar(
            campos.get("update_id", ""), campos.get("clasificacion", "")
        )

        parametros = {"telegram": aviso}
        if filtro:
            parametros["clasificacion"] = filtro
        return RedirectResponse(
            volver + "?" + urllib.parse.urlencode(parametros), status_code=303
        )

    @router.get("/api/bandeja")
    def api_bandeja():
        """La bandeja en JSON, con la forma de siempre."""
        captura = next((m for m in shell.modulos if m.nombre == "captura"), None)
        if captura is None:
            return {"error": "módulo no disponible"}
        datos = captura.queries()["bandeja"]()
        return {
            **datos,
            "libros": [linea["texto"] for linea in datos.get("libros") or []],
            "enlaces": [linea["texto"] for linea in datos.get("enlaces") or []],
        }

    return router
