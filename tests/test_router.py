"""Suite de fuga del router de IA (ADR 002, verificación obligatoria).

Estos tests no comprueban que el router «funcione»: comprueban que **no deja
salir** lo que no debe. El escenario probable no es un proveedor malicioso, es
un campo mal etiquetado una sola vez.

Ningún test toca la red ni lee `.env`: el transporte se inyecta y el entorno de
claves es un diccionario literal. Un test que necesitara una clave real no sería
un test de la suite de fuga.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
import yaml

from core import db, router

# --- Doble de transporte -----------------------------------------------------

URL_PC = "http://victoria-pc.local:8080"
URL_LAPTOP = "http://127.0.0.1:8080"  # `endpoint: local` en providers.yaml

ENTORNO = {
    "VICTORIA_PC_API_KEY": "clave-pc",
    "MISTRAL_API_KEY": "clave-mistral",
    "GROQ_API_KEY": "clave-groq",
    "OPENROUTER_API_KEY": "clave-openrouter",
}


def respuesta_local(prompt_tokens: int = 10, completion_tokens: int = 5) -> dict:
    return {
        "choices": [{"message": {"reasoning_content": "pienso", "content": "respuesta"}}],
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
    }


class TransporteFalso:
    """Registra lo que se le pide. Nunca abre un socket."""

    def __init__(self, saludables=None, respuesta=None, error=None):
        self.saludables = set(saludables or ())
        self.respuesta = respuesta if respuesta is not None else respuesta_local()
        self.error = error
        self.salud_llamadas: list[tuple[str, float, str | None]] = []
        self.peticiones: list[router.Solicitud] = []

    def salud(self, url: str, timeout: float, clave: str | None) -> bool:
        self.salud_llamadas.append((url, timeout, clave))
        return url in self.saludables

    def completar(self, solicitud: router.Solicitud) -> dict:
        self.peticiones.append(solicitud)
        if self.error is not None:
            raise self.error
        return self.respuesta


def transporte_sano(**kwargs) -> TransporteFalso:
    return TransporteFalso(saludables={f"{URL_PC}/health", f"{URL_LAPTOP}/health"}, **kwargs)


# --- Configuración de prueba -------------------------------------------------


def yaml_proveedores(
    *,
    locales: bool = True,
    externos: bool = True,
    preferencia=("local-pc", "local-laptop"),
    escalado: bool = True,
    modo: str = "solo_pregunta",
) -> dict:
    """Misma forma que providers.yaml, con rutas de modelo resolubles."""
    proveedores: list[dict] = []
    if locales:
        proveedores.append(
            {
                "nombre": "local-pc",
                "tipo": "llama_server",
                "procesador": "local_pc",
                "endpoint": URL_PC,
                "clave_env": "VICTORIA_PC_API_KEY",
                "admite": ["private", "internal", "public"],
                "modelos": {"grande": "/models/qwen.gguf", "chico": "/models/chico.gguf"},
                "coste": 0,
                "timeout_salud_ms": 500,
            }
        )
        proveedores.append(
            {
                "nombre": "local-laptop",
                "tipo": "llama_server",
                "procesador": "local_laptop",
                "endpoint": "local",
                "admite": ["private", "internal", "public"],
                "modelos": {
                    "grande": "/models/laptop.gguf",
                    "chico": "/models/laptop-chico.gguf",
                },
                "coste": 0,
            }
        )
    if externos:
        proveedores.append(
            {
                "nombre": "mistral",
                "tipo": "api_externa",
                "procesador": "mistral_ai",
                "region_procesador": "ue",
                "endpoint": "eu",
                "clave_env": "MISTRAL_API_KEY",
                "admite": ["internal", "public"],
                "modelos": ["mistral-large-latest", "zai-glm-5-3-flash"],
                "coste": 0,
            }
        )
        proveedores.append(
            {
                "nombre": "groq",
                "tipo": "api_externa",
                "procesador": "groq",
                "region_procesador": "us",
                "endpoint": "us",
                "clave_env": "GROQ_API_KEY",
                "admite": ["public"],
                "coste": 0,
            }
        )
    return {
        "clasificacion_por_defecto": "private",
        "preferencia_local": list(preferencia),
        "proveedores": proveedores,
        "escalado": {"habilitado": escalado, "modo_por_defecto": modo, "persistente": False},
    }


@pytest.fixture()
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, router.TABLAS)
    return c


def construir(conn=None, *, transporte=None, entorno=None, **kwargs) -> router.Router:
    conf = router.cargar_configuracion(yaml_proveedores(**kwargs))
    return router.Router(
        conf,
        conn=conn,
        transporte=transporte if transporte is not None else transporte_sano(),
        entorno=ENTORNO if entorno is None else entorno,
    )


def filas(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM router_tool_call_log ORDER BY id").fetchall()


# --- 1. `private` no sale nunca ---------------------------------------------


def test_private_con_externos_configurados_se_rechaza_sin_llamar(conn):
    t = TransporteFalso()
    r = construir(conn, transporte=t, locales=False)

    res = r.enviar(router.Peticion(pregunta="mi nómina", clasificacion="private"))

    assert res.ok is False
    assert res.error.startswith("RECHAZADO")
    assert "private" in res.error
    assert t.peticiones == [], "no puede salir ninguna petición HTTP"
    assert t.salud_llamadas == [], "tampoco se sondea un proveedor externo"


def test_private_no_va_a_un_procesador_no_local_aunque_lo_admita(conn):
    """`admite: [private]` en un procesador variable no autoriza nada (ADR 002)."""
    crudo = {
        "preferencia_local": [],
        "proveedores": [
            {
                "nombre": "openrouter",
                "procesador": "variable",
                "region_procesador": "variable",
                "endpoint": "variable",
                "clave_env": "OPENROUTER_API_KEY",
                "admite": ["private", "public"],
                "modelos": ["alguno"],
            }
        ],
        "escalado": {"habilitado": True},
    }
    t = TransporteFalso()
    r = router.Router(router.cargar_configuracion(crudo), conn=conn, transporte=t, entorno=ENTORNO)

    res = r.enviar(router.Peticion(pregunta="nota", clasificacion="private"))

    assert res.ok is False
    assert "no puede recibir 'private'" in res.error
    assert t.peticiones == []


def test_private_usa_local_pc_cuando_responde(conn):
    t = transporte_sano()
    res = construir(conn, transporte=t).enviar(
        router.Peticion(pregunta="hola", clasificacion="private")
    )

    assert res.ok is True
    assert res.proveedor == "local-pc"
    assert res.modelo == "/models/qwen.gguf"
    assert t.peticiones[0].url == f"{URL_PC}/v1/chat/completions"


# --- 2. Lo no declarado es privado ------------------------------------------


def test_clasificacion_ausente_se_trata_como_private(conn):
    t = TransporteFalso()
    res = construir(conn, transporte=t, locales=False).enviar(router.Peticion(pregunta="x"))

    assert res.clasificacion == "private"
    assert res.ok is False
    assert t.peticiones == []


def test_clasificacion_desconocida_se_trata_como_private(conn):
    t = TransporteFalso()
    res = construir(conn, transporte=t, locales=False).enviar(
        router.Peticion(pregunta="x", clasificacion="secreto")
    )

    assert res.clasificacion == "private"
    assert res.ok is False
    assert t.peticiones == []


def test_una_clasificacion_vacia_tambien_es_private():
    assert router.normalizar_clasificacion("") == "private"
    assert router.normalizar_clasificacion(None) == "private"
    assert router.normalizar_clasificacion(42) == "private"
    assert router.normalizar_clasificacion(" PUBLIC ") == "public"


# --- 3. `internal` sólo a la UE; nunca se degrada ---------------------------


def test_internal_va_solo_a_mistral_ue(conn):
    t = transporte_sano()
    res = construir(conn, transporte=t).enviar(
        router.Peticion(pregunta="borrador", clasificacion="internal")
    )

    assert res.ok is True
    assert res.proveedor == "mistral"
    assert res.modelo == "mistral-large-latest"
    assert res.clasificacion == "internal"
    assert t.salud_llamadas == [], "un externo no se sondea antes de enviar"


def test_internal_sin_procesador_ue_se_rechaza(conn):
    t = TransporteFalso()
    conf = router.cargar_configuracion(
        {
            "preferencia_local": [],
            "proveedores": [
                {
                    "nombre": "groq",
                    "procesador": "groq",
                    "region_procesador": "us",
                    "endpoint": "us",
                    "clave_env": "GROQ_API_KEY",
                    "admite": ["public"],
                    "modelos": ["llama-3"],
                }
            ],
            "escalado": {"habilitado": True},
        }
    )
    r = router.Router(conf, conn=conn, transporte=t, entorno=ENTORNO)

    res = r.enviar(router.Peticion(pregunta="borrador", clasificacion="internal"))

    assert res.ok is False
    assert "UE" in res.error
    assert res.clasificacion == "internal", "el nivel no se degrada a public"
    assert t.peticiones == []


def test_un_proveedor_que_no_admite_el_nivel_se_rechaza_no_se_degrada(conn):
    t = TransporteFalso()
    res = construir(conn, transporte=t).enviar(
        router.Peticion(pregunta="x", clasificacion="internal", proveedor="groq")
    )

    assert res.ok is False
    assert "no puede recibir 'internal'" in res.error
    assert "No se degrada el nivel" in res.error
    assert res.clasificacion == "internal"
    assert t.peticiones == []


# --- 4. Payload mixto --------------------------------------------------------


def test_un_campo_private_dentro_de_un_payload_public_lo_bloquea_entero(conn):
    t = transporte_sano()
    res = construir(conn, transporte=t).enviar(
        router.Peticion(
            pregunta="resume esto",
            clasificacion="public",
            campos_clasificados={"titulo": "public", "nota": "private"},
        )
    )

    assert res.ok is False
    assert "payload mixto" in res.error
    assert "'nota'" in res.error
    assert t.peticiones == [], "se bloquea el envío completo, no el campo"


def test_un_campo_no_declarado_cuenta_como_private(conn):
    t = transporte_sano()
    res = construir(conn, transporte=t).enviar(
        router.Peticion(
            pregunta="x", clasificacion="internal", campos_clasificados={"autor": None}
        )
    )

    assert res.ok is False
    assert "payload mixto" in res.error
    assert t.peticiones == []


def test_campos_menos_restrictivos_no_bloquean(conn):
    """Un campo más abierto que el pedido no es una fuga: el pedido manda."""
    t = transporte_sano()
    res = construir(conn, transporte=t).enviar(
        router.Peticion(
            pregunta="x",
            clasificacion="internal",
            campos_clasificados={"titulo": "public", "resumen": "internal"},
        )
    )

    assert res.ok is True
    assert len(t.peticiones) == 1


# --- 5. Router vacío ---------------------------------------------------------


def test_sin_proveedores_rechaza_sin_romper(conn):
    t = TransporteFalso()
    r = router.Router(
        router.cargar_configuracion({"proveedores": []}), conn=conn, transporte=t, entorno={}
    )

    res = r.enviar(router.Peticion(pregunta="x", clasificacion="public"))

    assert res.ok is False
    assert "no hay proveedores configurados" in res.error
    assert t.peticiones == []


def test_sin_conexion_no_hay_registro_y_no_falla():
    r = router.Router(
        router.cargar_configuracion(yaml_proveedores()),
        conn=None,
        transporte=transporte_sano(),
        entorno=ENTORNO,
    )
    assert r.enviar(router.Peticion(pregunta="x", clasificacion="private")).ok is True


# --- 6. Proveedor ausente o sin clave: no hay fallback ----------------------


def test_un_proveedor_explicito_no_configurado_se_rechaza(conn):
    t = transporte_sano()
    res = construir(conn, transporte=t).enviar(
        router.Peticion(pregunta="x", clasificacion="public", proveedor="openai")
    )

    assert res.ok is False
    assert "no está configurado" in res.error
    assert t.peticiones == []


def test_una_clave_ausente_rechaza_y_no_usa_otro_proveedor(conn):
    t = TransporteFalso()
    entorno = {"GROQ_API_KEY": "clave-groq"}  # falta MISTRAL_API_KEY
    res = construir(conn, transporte=t, locales=False, entorno=entorno).enviar(
        router.Peticion(pregunta="x", clasificacion="public")
    )

    assert res.ok is False
    assert "MISTRAL_API_KEY" in res.error
    assert "No se usa otro proveedor" in res.error
    assert t.peticiones == [], "groq está configurado y no debe usarse"


# --- 7. Escalado explícito ---------------------------------------------------


def test_escalado_solo_pregunta_envia_solo_la_pregunta(conn):
    t = TransporteFalso()
    r = construir(conn, transporte=t, locales=False)
    peticion = router.Peticion(
        pregunta="¿qué es el aprendizaje automático?",
        clasificacion="private",
        contexto="[FUENTE: master:x.md]\nSECRETO DEL VAULT",
    )

    res = r.enviar(peticion, escalado=router.Escalado(modo="solo_pregunta"))

    assert res.ok is True
    assert res.texto_enviado == "¿qué es el aprendizaje automático?"
    assert "SECRETO" not in res.texto_enviado
    assert len(t.peticiones) == 1
    assert t.peticiones[0].mensajes[0]["content"] == res.texto_enviado
    assert "SECRETO" not in json.dumps([dict(m) for m in t.peticiones[0].mensajes])


def test_escalado_va_a_un_externo_aunque_el_local_este_sano(conn):
    t = transporte_sano()
    res = construir(conn, transporte=t).enviar(
        router.Peticion(pregunta="x", clasificacion="private"),
        escalado=router.Escalado(modo="solo_pregunta"),
    )

    assert res.ok is True
    assert res.proveedor == "mistral", "escalar significa salir del PC"
    assert res.clasificacion == "private"
    assert res.clasificacion_anulada == "public"


def test_escalado_fragmentos_marcados_no_arrastra_el_contexto(conn):
    t = TransporteFalso()
    r = construir(conn, transporte=t, locales=False)
    peticion = router.Peticion(
        pregunta="explícame esto",
        clasificacion="private",
        contexto="TODO EL VAULT",
        fragmentos=("frag uno", "frag dos"),
    )

    res = r.enviar(peticion, escalado=router.Escalado(modo="fragmentos_marcados"))

    assert res.ok is True
    assert res.texto_enviado == "explícame esto\n\nfrag uno\n\nfrag dos"
    assert "TODO EL VAULT" not in res.texto_enviado


def test_fragmentos_marcados_sin_fragmentos_se_rechaza(conn):
    t = TransporteFalso()
    res = construir(conn, transporte=t, locales=False).enviar(
        router.Peticion(pregunta="x", clasificacion="private"),
        escalado=router.Escalado(modo="fragmentos_marcados"),
    )

    assert res.ok is False
    assert "fragmento" in res.error
    assert t.peticiones == []


def test_payload_completo_exige_una_segunda_confirmacion(conn):
    t = TransporteFalso()
    r = construir(conn, transporte=t, locales=False)
    peticion = router.Peticion(
        pregunta="x", clasificacion="private", contexto="CONTEXTO COMPLETO"
    )

    sin_confirmar = r.enviar(peticion, escalado=router.Escalado(modo="payload_completo"))
    assert sin_confirmar.ok is False
    assert "confirmación" in sin_confirmar.error
    assert t.peticiones == []

    confirmado = r.enviar(
        peticion, escalado=router.Escalado(modo="payload_completo", confirmar=True)
    )
    assert confirmado.ok is True
    assert confirmado.texto_enviado == "x\n\nCONTEXTO COMPLETO"
    assert len(t.peticiones) == 1


def test_escalado_deshabilitado_se_rechaza(conn):
    t = TransporteFalso()
    res = construir(conn, transporte=t, locales=False, escalado=False).enviar(
        router.Peticion(pregunta="x", clasificacion="private"),
        escalado=router.Escalado(modo="solo_pregunta"),
    )

    assert res.ok is False
    assert "deshabilitado" in res.error
    assert t.peticiones == []


def test_un_modo_de_escalado_desconocido_se_rechaza(conn):
    t = TransporteFalso()
    res = construir(conn, transporte=t, locales=False).enviar(
        router.Peticion(pregunta="x", clasificacion="private"),
        escalado=router.Escalado(modo="todo"),
    )

    assert res.ok is False
    assert "desconocido" in res.error
    assert t.peticiones == []


def test_la_vista_previa_es_el_texto_exacto_que_se_envia(conn):
    t = TransporteFalso()
    r = construir(conn, transporte=t, locales=False)
    peticion = router.Peticion(
        pregunta="p", clasificacion="private", contexto="CONTEXTO", fragmentos=("f",)
    )
    escalado = router.Escalado(modo="fragmentos_marcados")

    vista = r.previsualizar(peticion, escalado)
    res = r.enviar(peticion, escalado=escalado)

    assert vista.error == ""
    assert vista.texto == res.texto_enviado
    assert vista.proveedor == res.proveedor == "mistral"
    assert vista.clasificacion_anulada == "public"


# --- 8. El escalado no persiste ---------------------------------------------


def test_el_escalado_no_persiste_entre_llamadas(conn):
    t = TransporteFalso()
    r = construir(conn, transporte=t, locales=False)
    peticion = router.Peticion(pregunta="x", clasificacion="private")

    primera = r.enviar(peticion, escalado=router.Escalado(modo="solo_pregunta"))
    segunda = r.enviar(peticion)

    assert primera.ok is True
    assert segunda.ok is False, "sin la bandera, el pedido vuelve a estar bloqueado"
    assert len(t.peticiones) == 1, "la segunda llamada no puede salir"


# --- 9. Normalización de respuestas -----------------------------------------


def forma_local() -> dict:
    return {
        "choices": [
            {"message": {"reasoning_content": "pienso", "content": "respuesta"}}
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }


def forma_glm_bloques() -> dict:
    return {
        "choices": [
            {
                "message": {
                    "content": [
                        {"type": "thinking", "thinking": "pienso"},
                        {"type": "text", "text": "respuesta"},
                    ]
                }
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }


def forma_gateway() -> dict:
    return {
        "choices": [
            {
                "message": {
                    "content": "{'type': 'thinking', 'thinking': 'pienso'}\n\nrespuesta"
                }
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }


def test_las_tres_formas_normalizan_al_mismo_resultado():
    esperado = router.Respuesta(
        respuesta="respuesta", razonamiento="pienso", uso=router.Uso(10, 5)
    )
    assert router.normalizar_respuesta(forma_local()) == esperado
    assert router.normalizar_respuesta(forma_glm_bloques()) == esperado
    assert router.normalizar_respuesta(forma_gateway()) == esperado


def test_la_respuesta_normalizada_llega_al_modulo(conn):
    t = transporte_sano(respuesta=forma_glm_bloques())
    res = construir(conn, transporte=t).enviar(
        router.Peticion(pregunta="x", clasificacion="private")
    )

    assert res.respuesta == "respuesta", "un módulo que lea `respuesta` no ve el razonamiento"
    assert res.razonamiento == "pienso"
    assert res.uso == router.Uso(10, 5)


def test_una_respuesta_sin_uso_no_rompe():
    r = router.normalizar_respuesta({"choices": [{"message": {"content": "sólo texto"}}]})
    assert r.respuesta == "sólo texto"
    assert r.razonamiento == ""
    assert r.uso == router.Uso(0, 0)


# --- 10. Presupuesto de salida ----------------------------------------------


def test_un_local_con_max_tokens_bajo_lanza_en_vez_de_devolver_vacio(conn):
    t = transporte_sano()
    with pytest.raises(router.PresupuestoSalidaInsuficiente) as excinfo:
        construir(conn, transporte=t).enviar(
            router.Peticion(pregunta="x", clasificacion="private", max_tokens=1500)
        )

    assert "2500" in str(excinfo.value)
    assert t.peticiones == [], "no se envía nada: el fallo es silencioso (M1c §4.1)"


def test_un_local_con_presupuesto_suficiente_envia(conn):
    t = transporte_sano()
    res = construir(conn, transporte=t).enviar(
        router.Peticion(pregunta="x", clasificacion="private", max_tokens=2500)
    )

    assert res.ok is True
    assert t.peticiones[0].max_tokens == 2500


def test_el_presupuesto_por_defecto_es_2500():
    assert router.Peticion(pregunta="x").max_tokens == 2500
    assert router.MAX_TOKENS_POR_DEFECTO == 2500


def test_un_externo_con_presupuesto_bajo_no_lanza(conn):
    t = TransporteFalso()
    res = construir(conn, transporte=t, locales=False).enviar(
        router.Peticion(pregunta="x", clasificacion="private", max_tokens=100),
        escalado=router.Escalado(modo="solo_pregunta"),
    )

    assert res.ok is True
    assert t.peticiones[0].max_tokens == 100


# --- 11. Cadena local: se prueban los dos y se informa ----------------------


def test_la_cadena_local_prueba_pc_luego_portatil(conn):
    t = TransporteFalso(saludables=set())  # ninguno responde
    res = construir(conn, transporte=t).enviar(
        router.Peticion(pregunta="x", clasificacion="private")
    )

    assert res.ok is False
    assert [url for url, _, _ in t.salud_llamadas] == [
        f"{URL_PC}/health",
        f"{URL_LAPTOP}/health",
    ], "el orden es el de preferencia_local"
    assert "local-pc" in res.error
    assert "local-laptop" in res.error
    assert "No se degrada" in res.error
    assert t.peticiones == []


def test_si_el_pc_no_responde_se_usa_el_portatil(conn):
    t = TransporteFalso(saludables={f"{URL_LAPTOP}/health"})
    res = construir(conn, transporte=t).enviar(
        router.Peticion(pregunta="x", clasificacion="private")
    )

    assert res.ok is True
    assert res.proveedor == "local-laptop"
    assert res.modelo == "/models/laptop.gguf"


def test_el_timeout_de_salud_por_defecto_es_500_ms(conn):
    t = transporte_sano()
    construir(conn, transporte=t).enviar(
        router.Peticion(pregunta="x", clasificacion="private")
    )

    assert t.salud_llamadas[0][1] == 0.5


def test_un_proveedor_local_sin_modelo_configurado_se_rechaza(conn):
    crudo = yaml_proveedores(locales=True, externos=False)
    crudo["proveedores"][0]["modelos"]["chico"] = "${VICTORIA_MODELS_DIR}/<pendiente>.gguf"
    t = transporte_sano()
    r = router.Router(
        router.cargar_configuracion(crudo),
        conn=conn,
        transporte=t,
        entorno={"VICTORIA_PC_API_KEY": "x", "VICTORIA_MODELS_DIR": "/models"},
    )

    res = r.enviar(router.Peticion(pregunta="x", clasificacion="private", modelo="chico"))

    assert res.ok is False
    assert "modelo 'chico' no configurado" in res.error
    assert t.peticiones == []


# --- Disponibilidad: se puede preguntar sin enviar ---------------------------
#
# Una pantalla necesita decir «el modelo no está levantado» antes de que el
# usuario pida nada (S6 de `tutor-lector.md`). `disponible` es la misma selección
# que `enviar` —incluido el chequeo de salud— sin mandar el payload ni dejar fila:
# mirar el estado no es una llamada que auditar.


def test_disponible_dice_que_si_sin_enviar_ni_registrar(conn):
    t = transporte_sano()
    r = construir(conn, transporte=t)

    disponible = r.disponible(router.Peticion(pregunta="x", clasificacion="private"))

    assert disponible.ok is True
    assert disponible.proveedor == "local-pc"
    assert disponible.modelo == "/models/qwen.gguf"
    assert disponible.url == f"{URL_PC}/v1"
    assert disponible.clasificacion == "private"
    assert t.peticiones == [], "preguntar no es enviar"
    assert filas(conn) == [], "un chequeo de estado no se audita"


def test_disponible_dice_el_motivo_cuando_ningun_local_responde(conn):
    """El motivo es el del router, con la cadena probada: quien lo pinta no lo
    reinterpreta, y `private` no se degrada a un externo (ADR 002, regla 2)."""
    t = TransporteFalso(saludables=set())

    disponible = construir(conn, transporte=t).disponible(
        router.Peticion(pregunta="x", clasificacion="private")
    )

    assert disponible.ok is False
    assert "local-pc" in disponible.motivo
    assert "No se degrada" in disponible.motivo
    assert t.peticiones == []
    assert filas(conn) == []


# --- Registro -----------------------------------------------------------------


def test_el_escalado_se_registra_con_las_dos_clasificaciones(conn):
    t = TransporteFalso()
    r = construir(conn, transporte=t, locales=False)
    peticion = router.Peticion(
        pregunta="¿qué es X?", clasificacion="private", contexto="SECRETO"
    )

    r.enviar(peticion, escalado=router.Escalado(modo="solo_pregunta"))

    fila = filas(conn)[-1]
    assert fila["proveedor"] == "mistral"
    assert fila["modelo"] == "mistral-large-latest"
    assert fila["clasificacion"] == "private"
    assert fila["clasificacion_anulada"] == "public"
    assert fila["modo_escalado"] == "solo_pregunta"
    assert fila["hash_payload"] == router.hash_payload("¿qué es X?")
    assert fila["prompt_tokens"] == 10
    assert fila["completion_tokens"] == 5
    assert fila["coste"] == 0
    assert fila["resultado"] == "ok"
    assert fila["creado_en"]


def test_el_registro_nunca_guarda_el_payload(conn):
    t = TransporteFalso()
    r = construir(conn, transporte=t, locales=False)
    r.enviar(
        router.Peticion(
            pregunta="¿qué es X?", clasificacion="private", contexto="SECRETO DEL VAULT"
        ),
        escalado=router.Escalado(modo="payload_completo", confirmar=True),
    )

    fila = filas(conn)[-1]
    valores = " ".join(str(valor) for valor in tuple(fila))
    assert "SECRETO" not in valores
    assert len(fila["hash_payload"]) == 64, "sólo el SHA-256, nunca el texto"


def test_un_rechazo_se_registra_sin_hash(conn):
    t = TransporteFalso()
    construir(conn, transporte=t, locales=False).enviar(
        router.Peticion(pregunta="x", clasificacion="private")
    )

    fila = filas(conn)[-1]
    assert fila["hash_payload"] == "", "si nada salió, no hay payload que hashear"
    assert fila["resultado"].startswith("rechazado:")
    assert fila["clasificacion"] == "private"


def test_un_fallo_del_transporte_no_rompe_y_se_registra(conn):
    t = TransporteFalso(error=OSError("sin red"))
    res = construir(conn, transporte=t, locales=False).enviar(
        router.Peticion(pregunta="x", clasificacion="private"),
        escalado=router.Escalado(modo="solo_pregunta"),
    )

    assert res.ok is False
    assert "sin red" in res.error
    assert filas(conn)[-1]["resultado"].startswith("error:")


def test_la_tabla_declara_el_prefijo_router():
    assert "router_tool_call_log" in router.TABLAS[0]


# --- La configuración real del repositorio ----------------------------------


def test_la_configuracion_real_rutea_private_al_pc():
    """Lee `providers.yaml` (no es un secreto) y usa una clave inventada."""
    ruta = Path(__file__).resolve().parents[1] / "providers.yaml"
    conf = router.cargar_configuracion(yaml.safe_load(ruta.read_text(encoding="utf-8")))

    assert conf.preferencia_local == ("local-pc", "local-laptop")
    assert conf.escalado_habilitado is True
    assert conf.escalado_modo_por_defecto == "solo_pregunta"

    t = TransporteFalso(saludables={f"{URL_PC}/health"})
    r = router.Router(
        conf,
        transporte=t,
        entorno={"VICTORIA_PC_API_KEY": "inventada", "VICTORIA_MODELS_DIR": "/models"},
    )
    res = r.enviar(router.Peticion(pregunta="hola", clasificacion="private"))

    assert res.ok is True
    assert res.proveedor == "local-pc"
    assert res.modelo == "/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf"


def test_la_configuracion_real_no_usa_los_modelos_pendientes():
    """`<pendiente-M1b>` no es un modelo: es un hueco. No cuenta como configurado."""
    ruta = Path(__file__).resolve().parents[1] / "providers.yaml"
    conf = router.cargar_configuracion(yaml.safe_load(ruta.read_text(encoding="utf-8")))
    t = TransporteFalso(saludables={f"{URL_PC}/health"})
    r = router.Router(
        conf,
        transporte=t,
        entorno={"VICTORIA_PC_API_KEY": "inventada", "VICTORIA_MODELS_DIR": "/models"},
    )

    res = r.enviar(router.Peticion(pregunta="x", clasificacion="private", modelo="chico"))

    assert res.ok is False
    assert "no configurado" in res.error
    assert t.peticiones == []


def test_la_configuracion_real_rutea_public_y_escalado_a_gemini_paid_y_respaldo():
    """Con Gemini pago activo, public y escalado van a gemini-paid; Groq/OpenRouter quedan como respaldo."""
    ruta = Path(__file__).resolve().parents[1] / "providers.yaml"
    conf = router.cargar_configuracion(yaml.safe_load(ruta.read_text(encoding="utf-8")))
    t = TransporteFalso(saludables=set())
    r = router.Router(
        conf,
        transporte=t,
        entorno={"GEMINI_API_KEY_PAID": "inventada", "GROQ_API_KEY": "inventada"},
    )

    res_pub = r.enviar(router.Peticion(pregunta="hola", clasificacion="public"))
    assert res_pub.ok is True
    assert res_pub.proveedor == "gemini-paid"
    assert res_pub.modelo == "gemini-3-flash-preview"

    res_esc = r.enviar(
        router.Peticion(pregunta="hola", clasificacion="private"),
        escalado=router.Escalado(modo="solo_pregunta"),
    )
    assert res_esc.ok is True
    assert res_esc.proveedor == "gemini-paid"
    assert res_esc.modelo == "gemini-3-flash-preview"


def test_gemini_paid_admite_internal_y_gemini_free_solo_public(conn):
    """`gemini-paid` (tier pago) puede recibir `internal`; las free sólo `public`."""
    ruta = Path(__file__).resolve().parents[1] / "providers.yaml"
    conf = router.cargar_configuracion(yaml.safe_load(ruta.read_text(encoding="utf-8")))
    t = TransporteFalso(saludables=set())
    r = router.Router(
        conf,
        conn=conn,
        transporte=t,
        entorno={
            "GEMINI_API_KEY_PAID": "k-paid",
            "GEMINI_API_KEY_V1_FREE": "k-free-1",
            "GEMINI_API_KEY_V1_FREE1": "k-free-2",
        },
    )

    res_paid = r.enviar(
        router.Peticion(
            pregunta="resumir paper",
            clasificacion="internal",
            proveedor="gemini-paid",
        )
    )
    assert res_paid.ok is True
    assert res_paid.proveedor == "gemini-paid"
    assert res_paid.modelo == "gemini-3-flash-preview"

    res_free_internal = r.enviar(
        router.Peticion(
            pregunta="dato interno",
            clasificacion="internal",
            proveedor="gemini-free",
        )
    )
    assert res_free_internal.ok is False
    assert "UE" in res_free_internal.error

    res_free_pub = r.enviar(
        router.Peticion(
            pregunta="resumen articulo",
            clasificacion="public",
            proveedor="gemini-free",
        )
    )
    assert res_free_pub.ok is True
    assert res_free_pub.proveedor == "gemini-free"
    assert res_free_pub.modelo == "gemini-3-flash-preview"
