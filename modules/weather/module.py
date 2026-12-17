"""Módulo Clima. Cumple el contrato del ADR 003.

Clasificación `public`: lo único que sale del equipo es una celda de rejilla de
unos 11 km y nada más. No viaja contenido del vault, ni identificadores, ni
claves. La previsión que vuelve es un dato público.

No necesita LLM. Mostrar el tiempo no requiere modelo (regla dura 7).
"""

from __future__ import annotations
from pathlib import Path

from typing import Callable

from core.module import ModuloBase

from . import service


class Clima(ModuloBase):
    """Recibe un proveedor de conexión, no una conexión.

    FastAPI ejecuta los endpoints síncronos en un pool de hilos, y una conexión
    SQLite no se puede usar desde un hilo distinto al que la creó. Abrir una por
    consulta resuelve el problema y en SQLite cuesta nada.
    """

    def __init__(self, conn_provider: Callable[[], object]) -> None:
        super().__init__(
            nombre="clima",
            titulo="Clima",
            clasificacion="public",
            necesita_llm=False,
            tablas=service.TABLAS,
            prefijo_tablas="weather",
        )
        self._conn_provider = conn_provider

    def queries(self):
        return {
            "prevision": self.prevision,
            "celda": service.celda,
        }

    def commands(self):
        # Sin escrituras propias: la caché la gestiona el servicio.
        # Un `commands` vacío es válido; uno inventado no.
        return {}

    def prevision(self, buscador=service.obtener_remoto, *, refrescar: bool = True) -> dict:
        """La previsión de siete días que consume la plantilla.

        Cada día es un `service.Dia` con los campos de siempre (`fecha`,
        `dia_semana`, `descripcion`, `llueve`, `t_max`, `t_min`, `lluvia_mm`,
        `viento_kmh`) más estos, sin una segunda API al lado:

          - `prob_lluvia`: el máximo del día en porcentaje (0–100), o `None`
            cuando Open-Meteo no lo da.
          - `amanecer` y `atardecer`: la salida y la puesta de sol tal cual
            las da Open-Meteo, fecha y hora local (`"2026-11-06T07:52"`), o
            `None` si no hay dato.
          - `uv_max`: el índice UV máximo del día, o `None`.
          - `racha_kmh`: la racha máxima del día en km/h, distinta de
            `viento_kmh` (viento sostenido), o `None`.
          - `horas`: las horas de ese día, en orden, cada una un
            `service.Hora(hora, temperatura, prob_lluvia, sensacion, humedad,
            racha_kmh, lluvia_mm, descripcion)` con `hora` de 0 a 23, la
            sensación térmica en grados, la humedad en porcentaje, la racha de
            esa hora en km/h, los milímetros que caen en esa hora y la
            condición de esa hora en español (`None` si el payload no trae el
            código). Vacío si no hay dato horario.

        Y dos cosas más, derivadas de esos mismos días y sin una segunda
        consulta, para que la pantalla no decida reglas:

          - `cielo`: `{"estado": ..., "noche": ...}` para pintar el fondo, con
            el mismo estado de cuatro cielos que usa la portada (`sol`,
            `nubes`, `lluvia`, `nieve`), decidido por la condición de la hora
            actual y con caída a la del día cuando no hay dato horario. Vacío
            si no hay previsión: un cielo inventado afirmaría un tiempo que no
            consta.
          - `resumen`: las frases de la semana —«Coge paraguas el miércoles.»,
            «Ojo con el viento el viernes.»—, la lluvia antes que el viento y
            ninguna si no hay nada que contar. Los umbrales son del servicio
            (`service.UMBRAL_LLUVIA` y `service.UMBRAL_VIENTO`), no de la
            plantilla.

        Ningún dato que falte se convierte en cero: es `None`, para que la
        pantalla distinga «no consta» de «cero UV» o «sin rachas». Una caché
        anterior a estos campos se lee igual y los deja todos en `None`.

        `refrescar=False` no sale a la red: sirve la caché aunque esté vieja y lo
        marca con `desactualizado`. La portada lo usa para no bloquearse esperando
        a Open-Meteo; la pantalla del clima refresca.

        El proveedor entrega un gestor de contexto: el módulo no cierra nada.
        """
        with self._conn_provider() as conn:
            return service.previsión(conn, buscador=buscador, refrescar=refrescar)

    def consultas_de_telegram(self):
        """Consultas que el bot puede leer de Clima para Telegram (con tarjeta visual y emojis)."""
        def emoji_de(dia) -> str:
            """El cielo de ese día, no el de hoy: mañana puede llover.

            Sin condición no hay emoji: un sol diría despejado, y el dato que
            falta no dice nada.
            """
            texto = (getattr(dia, "descripcion", "") or "").lower()
            if "tormenta" in texto:
                return "⛈️"
            if "nieve" in texto or "nevad" in texto:
                return "❄️"
            if "lluvia" in texto or "chubasco" in texto:
                return "🌧️"
            if "nube" in texto or "nublado" in texto:
                return "⛅"
            return "☀️" if texto else ""

        def linea_del_dia(etiqueta: str, dia) -> str:
            """Una línea por día. Sin `*`: el bot manda texto plano, no Markdown.

            Ni el mensaje ni el pie de la foto llevan `parse_mode`, así que unos
            asteriscos no ponen nada en negrita: se leen tal cual en el móvil.
            """
            nombre = str(getattr(dia, "dia_semana", "") or "").capitalize()
            cuando = f"{etiqueta} ({nombre})" if nombre else etiqueta
            desc = getattr(dia, "descripcion", "") or "sin dato"
            t_max = round(getattr(dia, "t_max", 0) or 0)
            t_min = round(getattr(dia, "t_min", 0) or 0)
            viento = round(getattr(dia, "viento_kmh", 0) or 0)
            lluvia = getattr(dia, "prob_lluvia", None)
            # Cero por ciento afirmaría que no llueve; sin dato se dice el hueco.
            probabilidad = "lluvia sin dato" if lluvia is None else f"lluvia {lluvia}%"
            cielo = emoji_de(dia)
            return (
                f"{cielo + ' ' if cielo else ''}{cuando}: {desc} · {t_max}°C / {t_min}°C · "
                f"{probabilidad} · viento {viento} km/h"
            )

        def consultar_clima(_texto: str = ""):
            datos = self.prevision(refrescar=False)
            dias = datos.get("dias") or []
            lugar = datos.get("lugar") or service.NOMBRE_LUGAR
            if not dias:
                return "🌦️ No hay datos de previsión disponibles en este momento."

            lineas = [f"El tiempo a 3 días vista · {lugar}", "", linea_del_dia("Hoy", dias[0])]
            if len(dias) > 1:
                lineas.append(linea_del_dia("Mañana", dias[1]))
            if len(dias) > 2:
                lineas.append(linea_del_dia("Pasado mañana", dias[2]))

            texto_resp = "\n".join(lineas)

            from core import visual_cards
            import tempfile
            ruta_foto = Path(tempfile.gettempdir()) / "victoria_clima.png"
            try:
                visual_cards.generar_tarjeta_clima(datos, ruta_foto)
                return {"texto": texto_resp, "foto": ruta_foto}
            except Exception:
                return texto_resp

        return {
            "clima": {
                "descripcion": "el tiempo actual, previsión y tarjeta visual",
                "leer": consultar_clima,
            }
        }

    def comandos_telegram(self):
        """Comando /clima explícito en Telegram."""
        from core.telegram import Comando
        consultas = self.consultas_de_telegram()
        leer_clima = consultas["clima"]["leer"]

        def manejar_clima(_texto: str, **_kw):
            return leer_clima()

        return [
            Comando(
                nombre="clima",
                descripcion="tiempo actual y previsión visual",
                manejar=manejar_clima,
                alias=("tiempo",),
            )
        ]
