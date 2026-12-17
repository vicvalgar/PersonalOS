"""El debate: cuatro etapas por el router, con el uso medido y sin lanzar nunca.

Todos los tests usan un **router inyectado**: ninguno toca la red ni llama a un
LLM de verdad. El doble devuelve `Resultado` de verdad (`core.router`), no un
objeto parecido: así lo que se prueba es el contrato real, con su `Uso` y su
`ok`.

Lo que se fija acá son las reglas, no el camino feliz:

  - Los informes van al prompt **verbatim**. Si el módulo los resumiera, T6
    contrastaría las cifras del debate contra un texto que ya no es el del
    analista.
  - El `rating` se parsea de la respuesta del gestor y es uno de los cinco o
    `""`. No se adivina por parecido.
  - Un rechazo, una respuesta vacía o un router que revienta dan `error` en
    español y **no** lanzan.
  - Un fallo en medio conserva lo que salió y dice qué falló. Si falta una de
    las tres primeras etapas, la decisión no se pide: un rating sobre un debate
    incompleto es peor que ningún rating.
  - `uso` es la suma del `Resultado.uso` real, no una estimación (S3).
  - `clasificacion` es `public` en todos los pedidos (S1) y ninguna clave
    aparece en ningún prompt.
"""

from __future__ import annotations

import pytest

from core.router import Resultado, Uso
from modules.trading import debate as d
from modules.trading import respaldo

# --- Doble del router --------------------------------------------------------


def ok(texto: str, entrada: int = 10, salida: int = 20) -> Resultado:
    """Un resultado bueno, con su uso medido."""
    return Resultado(
        ok=True,
        respuesta=texto,
        uso=Uso(prompt_tokens=entrada, completion_tokens=salida),
        proveedor="mistral",
        modelo="mistral-large-latest",
        clasificacion="public",
    )


def rechazo(motivo: str = "RECHAZADO: no hay proveedor disponible") -> Resultado:
    """Un rechazo del router: `ok=False`, sin uso y con su motivo."""
    return Resultado(ok=False, error=motivo, clasificacion="public")


class RouterFalso:
    """Un router con guion: devuelve lo que se le dio, en orden, y se acuerda.

    **Una entrada del guion es una etapa, no una llamada.** Desde S8 una etapa
    puede caer hasta tres veces (Groq → OpenRouter → Gemini), así que la misma
    entrada contesta a los proveedores siguientes de la cadena: si la etapa
    rechaza, rechaza en las tres puertas, que es lo que hace el router real
    cuando a los tres les falta modelo o clave.

    Guarda cada `Peticion` para poder afirmar sobre el texto que se habría
    enviado. Si el guion se acaba, revienta: una etapa de más es un fallo del
    módulo, no algo que el doble deba tapar.
    """

    PRIMERO = respaldo.CADENA[0][0]

    def __init__(self, guion: list) -> None:
        self.guion = list(guion)
        self.peticiones: list = []
        self._etapa = None

    def enviar(self, peticion, *, escalado=None):  # noqa: ANN001, ANN201
        self.peticiones.append(peticion)
        if peticion.proveedor == self.PRIMERO or self._etapa is None:
            if not self.guion:
                raise AssertionError(
                    f"llamada de más al router: van {len(self.peticiones)}"
                )
            self._etapa = self.guion.pop(0)
        if isinstance(self._etapa, BaseException):
            excepcion, self._etapa = self._etapa, None
            raise excepcion
        return self._etapa

    @property
    def textos(self) -> list[str]:
        """Todo lo que se habría enviado: pregunta y contexto de cada pedido."""
        return [f"{p.pregunta}\n\n{p.contexto}" for p in self.peticiones]


INFORMES = {
    "tecnico": "RSI 14 en 62,3; cierre 186,64; máximo 243,37 y mínimo 181,46.",
    "fundamentales": "Activos 320.272 M USD; ingresos 391.035 M USD.",
    "noticias": "Titular: la compañía publica resultados el 2026-11-20.",
    "sentimiento": "Recuento: 12 alcistas, 4 bajistas, 3 neutrales.",
}


def guion_feliz() -> list:
    return [
        ok("El cierre aguanta por encima del mínimo de la serie.", 100, 50),
        ok("El máximo queda lejos y el volumen no acompaña.", 120, 60),
        ok("El riesgo está en el hueco entre el cierre y el mínimo.", 140, 70),
        ok("Postura moderada.\n\nRating: Mantener", 160, 80),
    ]


# --- Camino feliz ------------------------------------------------------------


def test_camino_feliz_llena_las_cinco_partes_y_suma_el_uso():
    router = RouterFalso(guion_feliz())

    salida = d.debate(INFORMES, router=router)

    assert salida["toro"] == "El cierre aguanta por encima del mínimo de la serie."
    assert salida["oso"] == "El máximo queda lejos y el volumen no acompaña."
    assert salida["riesgo"] == (
        "El riesgo está en el hueco entre el cierre y el mínimo."
    )
    assert salida["decision"] == "Postura moderada.\n\nRating: Mantener"
    assert salida["rating"] == "Mantener"
    assert salida["error"] == ""
    # Cuatro etapas, cuatro pedidos, y el uso es la suma de lo medido.
    assert len(router.peticiones) == 4
    assert salida["uso"] == {"entrada": 520, "salida": 260, "llamadas": 4}


def test_todos_los_pedidos_son_publicos_y_van_por_el_router():
    """S1 y S2: `public`, por el router y por la cadena gratuita, sin claves."""
    router = RouterFalso(guion_feliz())

    d.debate(INFORMES, router=router, max_tokens=900)

    for peticion in router.peticiones:
        assert peticion.clasificacion == "public"
        # S8: el primero de la cadena gratuita. El nombre concreto del modelo
        # vive en `providers.yaml`, no acá: el router resuelve la clave `grande`.
        assert peticion.proveedor == "groq"
        assert peticion.modelo == "grande"
        assert peticion.max_tokens == 900
        assert peticion.campos_clasificados == {}


# --- El rating ---------------------------------------------------------------


def test_rating_ausente_es_vacio_y_el_error_lo_dice():
    guion = guion_feliz()
    guion[-1] = ok("Postura moderada, sin declarar ninguna etiqueta.", 160, 80)
    router = RouterFalso(guion)

    salida = d.debate(INFORMES, router=router)

    assert salida["rating"] == ""
    assert salida["decision"] == "Postura moderada, sin declarar ninguna etiqueta."
    assert "rating" in salida["error"]
    assert salida["toro"] and salida["oso"] and salida["riesgo"]


@pytest.mark.parametrize(
    "texto, esperado",
    [
        ("Rating: Compra", "Compra"),
        ("Rating: sobreponderar", "Sobreponderar"),
        ("**Rating:** Infraponderar", "Infraponderar"),
        ("Calificación: Venta", "Venta"),
        ("Recomendación: Mantener la posición hasta el próximo informe", "Mantener"),
        ("Análisis largo.\n\nRating: Mantener\n\nY una nota final.", "Mantener"),
        # No es uno de los cinco: no se corrige por parecido.
        ("Rating: Comprar", ""),
        ("Rating: Hold", ""),
        ("Rating: Sobreponderar mucho", "Sobreponderar"),
        # Una de las cinco palabras suelta, sin la etiqueta, no es un rating.
        ("Yo no diría Venta, pero tampoco Compra.", ""),
    ],
)
def test_el_rating_se_parsea_de_la_decision(texto, esperado):
    guion = guion_feliz()
    guion[-1] = ok(texto, 160, 80)

    salida = d.debate(INFORMES, router=RouterFalso(guion))

    assert salida["rating"] == esperado


# --- Fallos ------------------------------------------------------------------


def test_un_rechazo_da_error_y_no_lanza():
    router = RouterFalso([rechazo()])

    salida = d.debate(INFORMES, router=router)

    assert salida["toro"] == ""
    assert salida["oso"] == ""
    assert salida["riesgo"] == ""
    assert salida["decision"] == ""
    assert salida["rating"] == ""
    assert "RECHAZADO" in salida["error"]
    assert salida["uso"] == {"entrada": 0, "salida": 0, "llamadas": 1}


def test_un_fallo_en_medio_conserva_lo_que_salio_y_dice_que_fallo():
    router = RouterFalso([ok("Argumento alcista.", 100, 50), rechazo()])

    salida = d.debate(INFORMES, router=router)

    assert salida["toro"] == "Argumento alcista."
    assert salida["oso"] == ""
    assert "bajista" in salida["error"]
    assert "RECHAZADO" in salida["error"]
    # Sin las tres etapas no se pide la decisión: no hay rating que parsear.
    assert salida["decision"] == ""
    assert salida["rating"] == ""
    assert salida["uso"]["llamadas"] == 2


def test_una_respuesta_vacia_es_un_fallo_de_esa_etapa():
    router = RouterFalso([ok("Argumento alcista.", 100, 50), ok("", 120, 60)])

    salida = d.debate(INFORMES, router=router)

    assert salida["toro"] == "Argumento alcista."
    assert salida["oso"] == ""
    assert "vacía" in salida["error"]
    # El uso se suma aunque la respuesta venga vacía: los tokens se gastaron.
    assert salida["uso"] == {"entrada": 220, "salida": 110, "llamadas": 2}


def test_un_router_que_revienta_no_propaga_la_excepcion():
    router = RouterFalso([RuntimeError("sin red")])

    salida = d.debate(INFORMES, router=router)

    assert salida["toro"] == ""
    assert "RuntimeError" in salida["error"]
    assert "sin red" in salida["error"]


def test_sin_informes_no_se_llama_a_nadie():
    router = RouterFalso([])

    salida = d.debate(
        {"tecnico": "", "fundamentales": "", "noticias": "", "sentimiento": ""},
        router=router,
    )

    assert router.peticiones == []
    assert salida["uso"]["llamadas"] == 0
    assert "informe" in salida["error"]


def test_informes_que_no_son_un_diccionario_no_lanzan():
    salida = d.debate(["no", "es", "un", "dict"], router=RouterFalso([]))

    assert salida["error"]
    assert salida["rating"] == ""


# --- Rondas ------------------------------------------------------------------


def test_rondas_dos_hace_dos_intercambios_y_dos_etapas_mas():
    guion = [
        ok("Toro ronda 1", 10, 1),
        ok("Oso ronda 1", 20, 2),
        ok("Toro ronda 2", 30, 3),
        ok("Oso ronda 2", 40, 4),
        ok("Riesgo", 50, 5),
        ok("Rating: Compra", 60, 6),
    ]
    router = RouterFalso(guion)

    salida = d.debate(INFORMES, router=router, rondas=2)

    assert len(router.peticiones) == 6
    assert salida["uso"] == {"entrada": 210, "salida": 21, "llamadas": 6}
    assert salida["toro"] == "Toro ronda 1\n\nToro ronda 2"
    assert salida["oso"] == "Oso ronda 1\n\nOso ronda 2"
    assert salida["rating"] == "Compra"
    assert salida["error"] == ""
    # La réplica alcista de la ronda 2 ve el argumento bajista de la ronda 1.
    assert "Oso ronda 1" in router.peticiones[2].contexto
    assert "Toro ronda 1" in router.peticiones[3].contexto


@pytest.mark.parametrize("rondas", [0, -1, -7])
def test_rondas_invalidas_se_rechazan_sin_llamar(rondas):
    router = RouterFalso([])

    salida = d.debate(INFORMES, router=router, rondas=rondas)

    assert router.peticiones == []
    assert salida["uso"] == {"entrada": 0, "salida": 0, "llamadas": 0}
    assert "rondas" in salida["error"]
    assert salida["toro"] == "" and salida["rating"] == ""


@pytest.mark.parametrize("rondas", [True, 1.5, "2", None])
def test_rondas_que_no_son_enteros_se_rechazan_sin_llamar(rondas):
    router = RouterFalso([])

    salida = d.debate(INFORMES, router=router, rondas=rondas)

    assert router.peticiones == []
    assert "rondas" in salida["error"]


# --- Los informes en el prompt ----------------------------------------------


def test_los_informes_van_verbatim_en_cada_pedido():
    router = RouterFalso(guion_feliz())

    d.debate(INFORMES, router=router)

    for texto in router.textos:
        for clave in d.ANALISTAS:
            assert INFORMES[clave] in texto


def test_un_informe_en_dict_se_renderiza_legible_y_sin_resumir():
    informes = {
        "tecnico": {"rsi_14": "62.3000", "sma_20": "181.4400"},
        "fundamentales": {"cifras": {"activos": "320272000000"}},
        "noticias": [{"titulo": "Resultados el 2026-11-20"}],
        "sentimiento": "sin datos",
    }
    router = RouterFalso(guion_feliz())

    d.debate(informes, router=router)

    contexto = router.peticiones[0].contexto
    assert "rsi_14: 62.3000" in contexto
    assert "sma_20: 181.4400" in contexto
    assert "activos: 320272000000" in contexto
    assert "Resultados el 2026-11-20" in contexto


def test_un_informe_que_falta_se_dice_en_vez_de_rellenarse():
    router = RouterFalso(guion_feliz())

    d.debate({"tecnico": INFORMES["tecnico"]}, router=router)

    contexto = router.peticiones[0].contexto
    assert "Analista de noticias" in contexto
    assert "sin datos" in contexto


def test_ninguna_clave_de_api_aparece_en_ningun_prompt(monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", "sk-clave-que-no-debe-salir-1234")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-otra-clave-5678")
    router = RouterFalso(guion_feliz())

    d.debate(INFORMES, router=router)

    for texto in router.textos:
        assert "sk-clave-que-no-debe-salir-1234" not in texto
        assert "sk-otra-clave-5678" not in texto
        assert "Bearer" not in texto
        assert "Authorization" not in texto


def test_los_prompts_piden_espanol_y_no_enumeran_categorias_prohibidas():
    """La lección de L7: nombrar lo prohibido lo prima. Un principio, una vez."""
    router = RouterFalso(guion_feliz())

    d.debate(INFORMES, router=router)

    for peticion in router.peticiones:
        assert "español" in peticion.pregunta.lower()
        assert "Usa sólo los informes" in peticion.pregunta
        # Ni una lista de categorías: eso fue justo lo que empeoró el debate.
        for categoria in ("cuota de mercado", "múltiplos", "P/E", "clientes"):
            assert categoria not in peticion.pregunta
