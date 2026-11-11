"""El debate por lotes: N instrumentos en un debate, un veredicto por ticker.

Lo que se fija acá son las reglas de T4 (S4), no el camino feliz:

  - Un lote de N instrumentos cuesta **una** llamada por etapa, no N: el debate
    es el mismo de siempre y sólo cambia el cierre, que ahora tiene que devolver
    una línea por ticker.
  - Cada instrumento va en **su** bloque rotulado, con sus cuatro informes
    adentro. Un número de un ticker no puede aparecer bajo el rótulo de otro:
    ése es el cruce que T5 audita y que acá se impide antes.
  - El formato de la respuesta es fijo y se parsea en Python. Un ticker sin
    línea queda en `faltantes` y **no** se inventa: ni `mantener` por defecto, ni
    un veredicto vacío que parezca presente.
  - El vocabulario es exactamente `comprar` / `mantener` / `vender`, que son las
    palabras de S1. Ni un nivel más.
  - Una respuesta ilegible, vacía, o un router que revienta devuelven la forma
    con `error` en español y **no** lanzan.

Todos los tests usan un router inyectado: ninguno toca la red ni un proveedor.
El doble devuelve `Resultado` de verdad (`core.router`), con su `Uso` y su `ok`.
"""

from __future__ import annotations

import pytest

from core.router import Resultado, Uso
from modules.trading import debate as d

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

    Guarda cada `Peticion` para poder afirmar sobre el texto que se habría
    enviado. Si el guion se acaba, revienta: una llamada de más es un fallo del
    módulo, no algo que el doble deba tapar.
    """

    def __init__(self, guion: list) -> None:
        self.guion = list(guion)
        self.peticiones: list = []

    def enviar(self, peticion, *, escalado=None):  # noqa: ANN001, ANN201
        self.peticiones.append(peticion)
        if not self.guion:
            raise AssertionError(
                f"llamada de más al router: van {len(self.peticiones)}"
            )
        siguiente = self.guion.pop(0)
        if isinstance(siguiente, BaseException):
            raise siguiente
        return siguiente

    @property
    def textos(self) -> list[str]:
        """Todo lo que se habría enviado: pregunta y contexto de cada pedido."""
        return [f"{p.pregunta}\n\n{p.contexto}" for p in self.peticiones]


# --- El lote de prueba -------------------------------------------------------

# Cada ticker lleva cifras propias y distintas: son las que después se buscan
# dentro del bloque del vecino para probar que no se cruzaron.
LOTE = {
    "NVDA": {
        "tecnico": "RSI 14 en 62,3; cierre 186,64; máximo 243,37.",
        "fundamentales": "Activos 320.272 M USD; ingresos 391.035 M USD.",
        "noticias": "Titular: la compañía publica resultados el 2026-11-20.",
        "sentimiento": "Recuento: 12 alcistas, 4 bajistas, 3 neutrales.",
    },
    "AAPL": {
        "tecnico": "RSI 14 en 41,8; cierre 271,49; máximo 288,62.",
        "fundamentales": "Activos 364.980 M USD; ingresos 416.161 M USD.",
        "noticias": "Titular: lanza el servicio de suscripción el 2026-12-01.",
        "sentimiento": "Recuento: 7 alcistas, 9 bajistas, 1 neutral.",
    },
    "PLTR": {
        "tecnico": "RSI 14 en 55,1; cierre 71,29; máximo 84,15.",
        "fundamentales": "Activos 6.803 M USD; ingresos 2.865 M USD.",
        "noticias": "Titular: firma el contrato de defensa el 2026-11-28.",
        "sentimiento": "Recuento: 21 alcistas, 2 bajistas, 0 neutrales.",
    },
}

RESPUESTA_TRES = (
    "NVDA: vender — el margen se comprime y el precio ya lo descuenta.\n"
    "AAPL: comprar — el flujo de caja libre sostiene el múltiplo.\n"
    "PLTR: mantener — el crecimiento ya está en el precio."
)


def guion_feliz(respuesta: str = RESPUESTA_TRES) -> list:
    return [
        ok("El conjunto aguanta: el técnico de NVDA y el de AAPL no coinciden.", 100, 50),
        ok("El máximo de PLTR queda lejos y el volumen no acompaña.", 120, 60),
        ok("El riesgo está en el hueco entre el cierre y el mínimo de cada serie.", 140, 70),
        ok(respuesta, 160, 80),
    ]


def bloques(contexto: str) -> dict[str, str]:
    """El contexto partido por rótulo: ticker -> el cuerpo de su bloque.

    Es la única forma de probar el aislamiento: si los informes se escribieran
    en un solo bloque compartido, no habría nada que partir y el test fallaría
    al no encontrar el rótulo.
    """
    salida: dict[str, str] = {}
    for parte in contexto.split("=== INSTRUMENTO ")[1:]:
        ticker, _, cuerpo = parte.partition(" ===")
        salida[ticker.strip()] = cuerpo
    return salida


# --- N=1 y N=3 ---------------------------------------------------------------


def test_un_solo_instrumento_da_un_veredicto():
    """El lote de uno no es un caso raro: es el mismo camino."""
    router = RouterFalso(guion_feliz("NVDA: vender — el margen se comprime."))

    salida = d.debate_lote({"NVDA": LOTE["NVDA"]}, router=router)

    assert salida["veredictos"] == {
        "NVDA": {"veredicto": "vender", "motivo": "el margen se comprime"}
    }
    assert salida["faltantes"] == []
    assert salida["error"] == ""
    # Una llamada por etapa, como el debate de un solo instrumento.
    assert len(router.peticiones) == 4
    assert salida["uso"] == {"entrada": 520, "salida": 260, "llamadas": 4}


def test_tres_instrumentos_dan_tres_veredictos_cada_uno_bajo_su_ticker():
    router = RouterFalso(guion_feliz())

    salida = d.debate_lote(LOTE, router=router)

    assert salida["veredictos"] == {
        "NVDA": {
            "veredicto": "vender",
            "motivo": "el margen se comprime y el precio ya lo descuenta",
        },
        "AAPL": {
            "veredicto": "comprar",
            "motivo": "el flujo de caja libre sostiene el múltiplo",
        },
        "PLTR": {
            "veredicto": "mantener",
            "motivo": "el crecimiento ya está en el precio",
        },
    }
    assert salida["faltantes"] == []
    assert salida["error"] == ""
    # Tres instrumentos, cuatro llamadas: el lote no multiplica los pedidos.
    assert len(router.peticiones) == 4


def test_el_vocabulario_es_exactamente_comprar_mantener_vender():
    assert d.VEREDICTOS == ("comprar", "mantener", "vender")


def test_todos_los_pedidos_son_publicos_y_van_por_el_router():
    """S1 y S2: `public`, Mistral por el router, sin claves en el texto."""
    router = RouterFalso(guion_feliz())

    d.debate_lote(LOTE, router=router, max_tokens=900)

    for peticion in router.peticiones:
        assert peticion.clasificacion == "public"
        assert peticion.proveedor == "mistral"
        assert peticion.modelo == "grande"
        assert peticion.max_tokens == 900
        assert peticion.campos_clasificados == {}


def test_el_uso_medido_se_suma_y_las_llamadas_se_cuentan():
    router = RouterFalso([
        ok("Toro ronda 1", 10, 1),
        ok("Oso ronda 1", 20, 2),
        ok("Toro ronda 2", 30, 3),
        ok("Oso ronda 2", 40, 4),
        ok("Riesgo", 50, 5),
        ok(RESPUESTA_TRES, 60, 6),
    ])

    salida = d.debate_lote(LOTE, router=router, rondas=2)

    assert len(router.peticiones) == 6
    assert salida["uso"] == {"entrada": 210, "salida": 21, "llamadas": 6}
    assert salida["error"] == ""


# --- El aislamiento de los bloques ------------------------------------------


def test_cada_instrumento_va_en_su_bloque_rotulado_y_sin_cifras_ajenas():
    """Lo que T4 existe para impedir: un número bajo el rótulo del vecino."""
    router = RouterFalso(guion_feliz())

    d.debate_lote(LOTE, router=router)

    for peticion in router.peticiones:
        partidos = bloques(peticion.contexto)
        assert set(partidos) == set(LOTE)
        for ticker, cuerpo in partidos.items():
            for clave, texto in LOTE[ticker].items():
                assert texto in cuerpo
            for otro, informes_ajenos in LOTE.items():
                if otro == ticker:
                    continue
                for texto in informes_ajenos.values():
                    assert texto not in cuerpo


def test_los_cuatro_informes_de_cada_instrumento_llegan_verbatim():
    """Si el lote resumiera, T5 contrastaría contra un texto que no es el del
    analista."""
    router = RouterFalso(guion_feliz())

    d.debate_lote(LOTE, router=router)

    for texto in router.textos:
        for informes in LOTE.values():
            for clave in d.ANALISTAS:
                assert informes[clave] in texto


def test_un_informe_que_falta_se_dice_en_vez_de_rellenarse():
    router = RouterFalso(guion_feliz("NVDA: mantener — sin noticias nuevas."))

    d.debate_lote({"NVDA": {"tecnico": LOTE["NVDA"]["tecnico"]}}, router=router)

    contexto = router.peticiones[0].contexto
    assert "Analista de noticias" in contexto
    assert "sin datos" in contexto


# --- El ticker que no está ---------------------------------------------------


def test_un_ticker_sin_linea_queda_en_faltantes_y_no_se_inventa():
    router = RouterFalso(guion_feliz("NVDA: vender — el margen se comprime."))

    salida = d.debate_lote(LOTE, router=router)

    assert salida["veredictos"] == {
        "NVDA": {"veredicto": "vender", "motivo": "el margen se comprime"}
    }
    assert salida["faltantes"] == ["AAPL", "PLTR"]
    # Ni `mantener` por defecto ni un veredicto vacío que parezca presente.
    assert "AAPL" not in salida["veredictos"]
    assert "PLTR" not in salida["veredictos"]


def test_un_ticker_que_no_se_pidio_se_descarta():
    """El modelo no agrega instrumentos a la cartera."""
    router = RouterFalso(guion_feliz(
        "TSLA: comprar — nadie pidió este instrumento.\n"
        + RESPUESTA_TRES
    ))

    salida = d.debate_lote(LOTE, router=router)

    assert "TSLA" not in salida["veredictos"]
    assert set(salida["veredictos"]) == {"NVDA", "AAPL", "PLTR"}
    assert salida["faltantes"] == []


def test_la_ultima_linea_de_un_ticker_es_la_que_vale():
    """Igual que el `rating`: la conclusión es la última, no la primera."""
    router = RouterFalso(guion_feliz(
        "NVDA: comprar — arranca fuerte.\n"
        "NVDA: vender — pero el margen se comprime.\n"
        "AAPL: comprar — el flujo de caja libre sostiene el múltiplo.\n"
        "PLTR: mantener — el crecimiento ya está en el precio."
    ))

    salida = d.debate_lote(LOTE, router=router)

    assert salida["veredictos"]["NVDA"] == {
        "veredicto": "vender",
        "motivo": "pero el margen se comprime",
    }


def test_el_formato_admite_las_tres_formas_de_separador_y_el_markdown():
    router = RouterFalso(guion_feliz(
        "**NVDA**: vender - el margen se comprime.\n"
        "- AAPL: comprar: el flujo de caja libre sostiene el múltiplo.\n"
        "PLTR — mantener — el crecimiento ya está en el precio."
    ))

    salida = d.debate_lote(LOTE, router=router)

    assert salida["veredictos"]["NVDA"]["veredicto"] == "vender"
    assert salida["veredictos"]["AAPL"]["veredicto"] == "comprar"
    assert salida["veredictos"]["PLTR"]["veredicto"] == "mantener"
    assert salida["faltantes"] == []


def test_los_tickers_reales_de_la_cartera_se_parsean():
    """L8: la cartera tiene materias (`PL=F`), fondos (ISIN) e índices (`^`).

    Si el formato no los leyera, T6 perdería esas posiciones o las confundiría
    con el instrumento de al lado.
    """
    lote = {
        "PL=F": {"tecnico": "Cierre 1.012,40."},
        "IE00BYX5MX67": {"tecnico": "NAV 21,84."},
        "^GSPC": {"tecnico": "Cierre 6.812,55."},
    }
    router = RouterFalso(guion_feliz(
        "PL=F: vender — el platino rompe el soporte.\n"
        "IE00BYX5MX67: comprar — el NAV sube hace 20 cierres.\n"
        "^GSPC: mantener — sin tendencia clara."
    ))

    salida = d.debate_lote(lote, router=router)

    assert salida["veredictos"] == {
        "PL=F": {"veredicto": "vender", "motivo": "el platino rompe el soporte"},
        "IE00BYX5MX67": {
            "veredicto": "comprar",
            "motivo": "el NAV sube hace 20 cierres",
        },
        "^GSPC": {"veredicto": "mantener", "motivo": "sin tendencia clara"},
    }
    assert salida["faltantes"] == []
    assert salida["error"] == ""


def test_un_veredicto_que_no_es_una_de_las_tres_palabras_no_se_parsea():
    """`comprando` no es `comprar`: no se corrige por parecido."""
    router = RouterFalso(guion_feliz(
        "NVDA: comprando — casi.\n"
        "AAPL: Hold — tampoco.\n"
        "PLTR: mantener — el crecimiento ya está en el precio."
    ))

    salida = d.debate_lote(LOTE, router=router)

    assert set(salida["veredictos"]) == {"PLTR"}
    assert salida["faltantes"] == ["NVDA", "AAPL"]


def test_un_veredicto_sin_motivo_se_conserva_y_el_error_lo_dice():
    """El veredicto es lo que se pidió; el motivo que falte se dice, no se tapa."""
    router = RouterFalso(guion_feliz(
        "NVDA: vender\n"
        "AAPL: comprar — el flujo de caja libre sostiene el múltiplo.\n"
        "PLTR: mantener — el crecimiento ya está en el precio."
    ))

    salida = d.debate_lote(LOTE, router=router)

    assert salida["veredictos"]["NVDA"] == {"veredicto": "vender", "motivo": ""}
    assert "NVDA" in salida["error"]
    assert "motivo" in salida["error"]


# --- Fallos ------------------------------------------------------------------


def test_una_respuesta_ilegible_no_lanza_y_reporta_su_error():
    router = RouterFalso(guion_feliz("No puedo decidir sin más datos."))

    salida = d.debate_lote(LOTE, router=router)

    assert salida["veredictos"] == {}
    assert salida["faltantes"] == ["NVDA", "AAPL", "PLTR"]
    assert "veredicto" in salida["error"]
    assert salida["decision"] == "No puedo decidir sin más datos."


def test_una_respuesta_vacia_no_lanza_y_reporta_su_error():
    router = RouterFalso(guion_feliz(""))

    salida = d.debate_lote(LOTE, router=router)

    assert salida["veredictos"] == {}
    assert salida["faltantes"] == ["NVDA", "AAPL", "PLTR"]
    assert "vacía" in salida["error"]
    # Los tokens se gastaron igual: el uso se suma aunque no haya respuesta.
    assert salida["uso"]["llamadas"] == 4


def test_un_rechazo_del_router_da_error_y_no_lanza():
    router = RouterFalso([rechazo()])

    salida = d.debate_lote(LOTE, router=router)

    assert salida["veredictos"] == {}
    assert salida["faltantes"] == ["NVDA", "AAPL", "PLTR"]
    assert "RECHAZADO" in salida["error"]
    assert salida["uso"] == {"entrada": 0, "salida": 0, "llamadas": 1}


def test_un_fallo_en_medio_conserva_lo_que_salio_y_dice_que_fallo():
    router = RouterFalso([ok("Argumento alcista del lote.", 100, 50), rechazo()])

    salida = d.debate_lote(LOTE, router=router)

    assert salida["toro"] == "Argumento alcista del lote."
    assert salida["oso"] == ""
    assert "bajista" in salida["error"]
    assert "RECHAZADO" in salida["error"]
    # Sin las tres etapas no se pide el cierre: no hay veredicto que parsear.
    assert salida["decision"] == ""
    assert salida["veredictos"] == {}
    assert salida["uso"]["llamadas"] == 2


def test_un_router_que_revienta_no_propaga_la_excepcion():
    router = RouterFalso([RuntimeError("sin red")])

    salida = d.debate_lote(LOTE, router=router)

    assert salida["toro"] == ""
    assert salida["veredictos"] == {}
    assert "RuntimeError" in salida["error"]
    assert "sin red" in salida["error"]


# --- Lo que no se llama ------------------------------------------------------


def test_un_lote_vacio_no_llama_a_nadie():
    router = RouterFalso([])

    salida = d.debate_lote({}, router=router)

    assert router.peticiones == []
    assert salida["uso"]["llamadas"] == 0
    assert salida["veredictos"] == {}
    assert salida["faltantes"] == []
    assert "instrumento" in salida["error"]


def test_un_lote_que_no_es_un_diccionario_no_lanza():
    router = RouterFalso([])

    salida = d.debate_lote(["NVDA", "AAPL"], router=router)

    assert router.peticiones == []
    assert salida["error"]


def test_sin_ningun_informe_no_se_llama_a_nadie():
    router = RouterFalso([])

    salida = d.debate_lote(
        {ticker: {} for ticker in LOTE}, router=router
    )

    assert router.peticiones == []
    assert salida["veredictos"] == {}
    assert salida["faltantes"] == ["NVDA", "AAPL", "PLTR"]
    assert "informe" in salida["error"]


def test_un_instrumento_sin_informes_no_arrastra_al_resto_del_lote():
    """Un instrumento sin datos no se debate —no hay qué— y se dice por qué."""
    router = RouterFalso(guion_feliz(
        "NVDA: vender — el margen se comprime.\n"
        "AAPL: comprar — el flujo de caja libre sostiene el múltiplo."
    ))
    lote = {"NVDA": LOTE["NVDA"], "AAPL": LOTE["AAPL"], "PLTR": {}}

    salida = d.debate_lote(lote, router=router)

    contexto = router.peticiones[0].contexto
    assert "=== INSTRUMENTO PLTR ===" not in contexto
    assert "=== INSTRUMENTO NVDA ===" in contexto
    assert salida["faltantes"] == ["PLTR"]
    assert set(salida["veredictos"]) == {"NVDA", "AAPL"}
    assert "PLTR" in salida["error"]


def test_dos_tickers_que_se_normalizan_igual_se_rechazan_sin_llamar():
    """`nvda` y `NVDA` son el mismo instrumento: uno pisaría al otro."""
    router = RouterFalso([])

    salida = d.debate_lote(
        {"nvda": LOTE["NVDA"], "NVDA": LOTE["AAPL"]}, router=router
    )

    assert router.peticiones == []
    assert "NVDA" in salida["error"]


@pytest.mark.parametrize("rondas", [0, -1, True, 1.5, "2", None])
def test_rondas_invalidas_se_rechazan_sin_llamar(rondas):
    router = RouterFalso([])

    salida = d.debate_lote(LOTE, router=router, rondas=rondas)

    assert router.peticiones == []
    assert salida["uso"] == {"entrada": 0, "salida": 0, "llamadas": 0}
    assert "rondas" in salida["error"]
    assert salida["veredictos"] == {}


def test_ninguna_clave_de_api_aparece_en_ningun_prompt(monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", "sk-clave-que-no-debe-salir-1234")
    router = RouterFalso(guion_feliz())

    d.debate_lote(LOTE, router=router)

    for texto in router.textos:
        assert "sk-clave-que-no-debe-salir-1234" not in texto
        assert "Bearer" not in texto
        assert "Authorization" not in texto


def test_el_cierre_pide_una_linea_por_instrumento_con_el_formato_fijo():
    router = RouterFalso(guion_feliz())

    d.debate_lote(LOTE, router=router)

    pregunta = router.peticiones[-1].pregunta
    assert "español" in pregunta.lower()
    assert "Usa sólo los informes" in pregunta
    assert "comprar, mantener o vender" in pregunta
    for ticker in LOTE:
        assert ticker in pregunta
    # El ejemplo del formato es una línea con el ticker, el veredicto y el motivo.
    assert "NVDA: mantener —" in pregunta
