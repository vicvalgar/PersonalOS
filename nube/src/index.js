/**
 * El receptor del buzón de la nube.
 *
 * Qué hace: recibe el update que Telegram empuja al webhook y lo deja en el repo
 * privado del buzón, un fichero JSON por mensaje, con el update **crudo** tal
 * como llegó (`odd/tasks/buzon-nube.md`, S3). Contesta «guardado» y nada más
 * (S8): no clasifica, no responde al usuario, no piensa. Eso es del PC.
 *
 * Colgado del mismo Worker van dos cosas más (`odd/tasks/clima-nube.md`): el
 * `POST /latido` con el que el PC avisa de que ya mandó su agenda, y el resumen
 * de las 09:30, que sólo habla cuando el PC no lo hizo (S1, S2).
 *
 * Tres reglas que no son detalles:
 *
 *   - **El fichero va en la raíz del repo.** `modules/buzon/lector.py` sólo mira
 *     `*.json` del primer nivel, a propósito: en el repo puede haber un README o
 *     subcarpetas de archivo, y ninguno de los dos es un mensaje.
 *   - **El nombre es el `update_id`.** El lector ordena por `update_id`, pero un
 *     nombre estable hace el repo legible y convierte el reintento de Telegram en
 *     la misma ruta: si el fichero ya estaba, ya está guardado.
 *   - **Si el guardado falla, la respuesta NO es 2xx.** Telegram reintenta lo que
 *     no recibe un 2xx, y es la única red de seguridad: contestar «ok» con el repo
 *     caído sería perder el mensaje en silencio.
 *
 * El token del bot y el token de GitHub viven en secretos de Cloudflare, nunca en
 * este fichero ni en la respuesta. Nada de lo que llega se escribe en un log: el
 * mensaje del usuario pasa por acá, y un log es una copia.
 */

const CABECERA_SECRETO = "X-Telegram-Bot-Api-Secret-Token";
const CABECERA_LATIDO = "X-Victoria-Latido";
const API_GITHUB = "https://api.github.com";
const API_CLIMA = "https://api.open-meteo.com/v1/forecast";
const API_TELEGRAM = "https://api.telegram.org";
const RAMA_POR_DEFECTO = "main";
const FICHERO_LATIDO = "latido.json";

// Linköping, la misma celda de rejilla gruesa que pide el servidor: la
// previsión es la misma y no se publica la ubicación exacta del usuario.
const LATITUD = 58.41;
const LONGITUD = 15.62;
const LUGAR = "Linköping";

// La hora del resumen, en Madrid. Los crons disparan en UTC y Madrid cambia de
// huso dos veces al año, así que la guarda va sobre el reloj, no sobre el cron.
const HORA_DEL_RESUMEN = 9;
const MINUTO_DEL_RESUMEN = 30;

export default {
  async fetch(peticion, entorno) {
    // Dos puertas en el mismo Worker: el latido es del PC y el resto, de
    // Telegram. Cualquier otra ruta sigue siendo el webhook.
    if (new URL(peticion.url).pathname === "/latido") {
      return manejarLatido(peticion, entorno);
    }
    return manejar(peticion, entorno);
  },

  // `evento` y `ctx` no se usan: el resumen se espera entero, porque los envíos
  // a Telegram tienen que acabar antes de que el cron se dé por terminado.
  async scheduled(evento, entorno, ctx) {
    const resultado = await resumenMatinas(entorno);
    // En `wrangler tail` esta línea es lo único que dice si el día se quedó sin
    // resumen y por qué.
    console.log("matinas:", JSON.stringify(resultado));
  },
};

/**
 * La puerta: método, secreto, JSON y `update_id` válido, en ese orden.
 *
 * El orden importa porque cada `return` es una respuesta distinta que Telegram
 * trata distinto: un 401 no se reintenta igual que un 502. `buscar` se recibe
 * por parámetro para que los tests no salgan a la red.
 */
export async function manejar(peticion, entorno, buscar = fetch) {
  if (peticion.method !== "POST") {
    return responder(405, { ok: false, motivo: "sólo POST" });
  }
  const secreto = entorno.TELEGRAM_SECRETO;
  if (!secreto) {
    // Sin secreto configurado el webhook es público: mejor no aceptar nada y que
    // el fallo se vea, que aceptar cualquiera que sepa la URL.
    return responder(500, { ok: false, motivo: "falta TELEGRAM_SECRETO" });
  }
  if (peticion.headers.get(CABECERA_SECRETO) !== secreto) {
    return responder(401, { ok: false, motivo: "secreto incorrecto" });
  }

  let update;
  try {
    update = await peticion.json();
  } catch {
    return responder(400, { ok: false, motivo: "no es JSON" });
  }

  // `Number.isInteger` rechaza `true`, que es lo que se colaría si se comprobara
  // con `typeof id === "number"`. El lector del PC hace la misma comprobación.
  if (!Number.isInteger(update?.update_id)) {
    return responder(400, { ok: false, motivo: "sin update_id numérico" });
  }

  let respuestaGitHub;
  try {
    respuestaGitHub = await guardar(update, entorno, buscar);
  } catch (error) {
    return responder(502, { ok: false, motivo: `no se pudo guardar: ${error.message}` });
  }

  // 201 = creado, 200 = actualizado, y 409/422 = el fichero ya estaba. Los tres
  // son «guardado» desde el punto de vista de Telegram: el mismo `update_id` da
  // el mismo nombre y el mismo contenido, así que un reintento no puede duplicar
  // nada ni perder el mensaje. GitHub devuelve 422 cuando el `PUT` llega sobre un
  // fichero existente sin `sha`, que es exactamente este caso.
  if (!respuestaGitHub.ok && respuestaGitHub.status !== 409 && respuestaGitHub.status !== 422) {
    return responder(502, { ok: false, motivo: `GitHub dijo ${respuestaGitHub.status}` });
  }

  return responder(200, { ok: true, guardado: update.update_id });
}

/**
 * Escribe el update en el repo con la API de contenidos de GitHub.
 *
 * Una petición, un fichero, sin base de datos que administrar (S3). El contenido
 * es el update entero y sin tocar: el PC lo interpreta con `describir()`, y
 * resumirlo acá sería inventar un segundo formato que nadie pidió.
 */
export async function guardar(update, entorno, buscar = fetch) {
  return escribirEnRepo(
    entorno,
    nombreDeFichero(update.update_id),
    JSON.stringify(update, null, 2),
    `buzón: ${update.update_id}`,
    buscar,
  );
}

/**
 * Escribe un fichero en la raíz del repo del buzón con la API de contenidos.
 *
 * Una sola forma de escribir: las cabeceras, la rama y el `user-agent` son los
 * mismos para el buzón y para el latido, y duplicarlos sería dos sitios donde
 * arreglar el mismo 403.
 */
async function escribirEnRepo(entorno, ruta, texto, mensaje, buscar, sha) {
  const { GITHUB_TOKEN, GITHUB_REPO } = entorno;
  if (!GITHUB_TOKEN || !GITHUB_REPO) {
    throw new Error("faltan GITHUB_TOKEN o GITHUB_REPO");
  }
  const cuerpo = {
    message: mensaje,
    content: base64(`${texto}\n`),
    branch: entorno.GITHUB_RAMA || RAMA_POR_DEFECTO,
  };
  // Sin `sha` GitHub contesta 422 sobre un fichero que ya existe: el `sha` de lo
  // que había es lo que convierte el `PUT` en una actualización, y el latido se
  // reescribe todos los días.
  if (sha) cuerpo.sha = sha;
  return buscar(`${API_GITHUB}/repos/${GITHUB_REPO}/contents/${ruta}`, {
    method: "PUT",
    headers: cabecerasGitHub(entorno),
    body: JSON.stringify(cuerpo),
  });
}

/** El nombre del fichero en el repo: el `update_id`, en la raíz. */
export function nombreDeFichero(updateId) {
  return `${updateId}.json`;
}

/**
 * base64 de un texto UTF-8.
 *
 * `btoa` sólo acepta latin-1, así que el texto se pasa antes a bytes con
 * `TextEncoder`: un mensaje con acentos o emojis se rompería con `btoa` a pelo, y
 * los mensajes del usuario van en español.
 */
export function base64(texto) {
  const bytes = new TextEncoder().encode(texto);
  let binario = "";
  for (const byte of bytes) {
    binario += String.fromCharCode(byte);
  }
  return btoa(binario);
}

function responder(codigo, cuerpo) {
  return new Response(JSON.stringify(cuerpo), {
    status: codigo,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

/** Las cabeceras de la API de contenidos de GitHub. */
function cabecerasGitHub(entorno) {
  return {
    authorization: `Bearer ${entorno.GITHUB_TOKEN}`,
    accept: "application/vnd.github+json",
    "content-type": "application/json",
    // GitHub rechaza peticiones sin `user-agent` con un 403 que no dice por qué.
    "user-agent": "victoria-buzon",
  };
}

/**
 * base64 de vuelta a texto UTF-8.
 *
 * GitHub devuelve el contenido partido en líneas, y lo que guardamos lleva
 * acentos: se decodifica a bytes y luego a texto, que `atob` solo no sabe de
 * UTF-8.
 */
export function deBase64(texto) {
  const binario = atob(String(texto ?? "").replace(/\s/g, ""));
  const bytes = Uint8Array.from(binario, (caracter) => caracter.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}

// --- El latido del PC (T2) --------------------------------------------------

/**
 * `POST /latido`: el PC avisa de que ya mandó la agenda de hoy.
 *
 * El día lo dice el PC, no el Worker: el que sabe qué día cubrió su agenda es
 * él. El Worker sólo lo deja escrito en `latido.json`, que es lo que lee el
 * resumen de las 09:30 para callarse (S2).
 */
export async function manejarLatido(peticion, entorno, buscar = fetch) {
  if (peticion.method !== "POST") {
    return responder(405, { ok: false, motivo: "sólo POST" });
  }
  const secreto = entorno.LATIDO_SECRETO;
  if (!secreto) {
    // Igual que en el webhook: sin secreto configurado esto está abierto, y un
    // 500 lo enseña en vez de aceptar a cualquiera que sepa la URL.
    return responder(500, { ok: false, motivo: "falta LATIDO_SECRETO" });
  }
  if (peticion.headers.get(CABECERA_LATIDO) !== secreto) {
    return responder(401, { ok: false, motivo: "secreto incorrecto" });
  }

  let cuerpo;
  try {
    cuerpo = await peticion.json();
  } catch {
    return responder(400, { ok: false, motivo: "no es JSON" });
  }
  const dia = cuerpo?.dia;
  if (!esDia(dia)) {
    return responder(400, { ok: false, motivo: "sin día YYYY-MM-DD" });
  }

  try {
    // El `sha` de lo que ya estaba: sin él, el latido de mañana no se
    // reescribiría y el fichero se quedaría con la fecha de hoy.
    const previo = await leerLatido(entorno, buscar);
    const escrito = await escribirEnRepo(
      entorno,
      FICHERO_LATIDO,
      JSON.stringify({ dia, recibido: new Date().toISOString() }, null, 2),
      `latido: ${dia}`,
      buscar,
      previo?.sha,
    );
    if (!escrito.ok) {
      return responder(502, { ok: false, motivo: `GitHub dijo ${escrito.status}` });
    }
  } catch (error) {
    return responder(502, { ok: false, motivo: `no se pudo guardar: ${error.message}` });
  }

  return responder(200, { ok: true });
}

/**
 * El latido guardado: `{dia, sha}`, o `null`.
 *
 * Un 404 (el PC todavía no ha avisado) y un fichero ilegible son lo mismo desde
 * el resumen: «el PC no avisó», y entonces el resumen sigue adelante (S1).
 */
export async function leerLatido(entorno, buscar = fetch) {
  try {
    const rama = encodeURIComponent(entorno.GITHUB_RAMA || RAMA_POR_DEFECTO);
    const respuesta = await buscar(
      `${API_GITHUB}/repos/${entorno.GITHUB_REPO}/contents/${FICHERO_LATIDO}?ref=${rama}`,
      { headers: cabecerasGitHub(entorno) },
    );
    if (!respuesta.ok) return null;
    const fichero = await respuesta.json();
    const guardado = JSON.parse(deBase64(fichero?.content));
    return { dia: guardado?.dia ?? null, sha: fichero?.sha ?? null };
  } catch {
    return null;
  }
}

/** Un día real en `YYYY-MM-DD`: el `2026-02-31` no pasa. */
function esDia(valor) {
  if (typeof valor !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(valor)) return false;
  const fecha = new Date(`${valor}T00:00:00Z`);
  return !Number.isNaN(fecha.getTime()) && fecha.toISOString().slice(0, 10) === valor;
}

// --- El resumen de las 09:30 (T1) -------------------------------------------

const RELOJ_DE_MADRID = new Intl.DateTimeFormat("es-ES", {
  timeZone: "Europe/Madrid",
  hour12: false,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
});

/**
 * La hora de Madrid para un instante dado: `{dia, hora, minuto}`.
 *
 * `getHours()` daría la hora del Worker, que es UTC, y comparar contra ella
 * adelantaría o atrasaría el resumen una hora según la época del año.
 */
export function horaDeMadrid(momento) {
  const partes = {};
  for (const { type, value } of RELOJ_DE_MADRID.formatToParts(momento)) {
    partes[type] = value;
  }
  return {
    dia: `${partes.year}-${partes.month}-${partes.day}`,
    // Algún ICU escribe «24» a medianoche cuando se pide `hour12: false`.
    hora: Number(partes.hour) % 24,
    minuto: Number(partes.minute),
  };
}

/** Los chat ids de `CHATS`, separados por comas, sin huecos. */
export function chatsDe(entorno) {
  return String(entorno.CHATS ?? "")
    .split(",")
    .map((chat) => chat.trim())
    .filter(Boolean);
}

/**
 * El resumen de las 09:30: qué pasó, en un objeto llano, y nunca lanza.
 *
 * El orden es el del encargo: reloj, latido, clima, texto y envío. Cada parada
 * devuelve su `accion` para que el log del cron diga por qué un día no hubo
 * mensaje sin tener que adivinarlo. `buscar` entra por parámetro para que los
 * tests no salgan a la red; el reloj se fija con `mock.timers`.
 */
export async function resumenMatinas(entorno, buscar = fetch) {
  try {
    const ahora = horaDeMadrid(new Date());
    // Dos crons, un resumen: el que no cae a las 09:30 de Madrid se va en
    // silencio, y así el horario de verano no hay que mirarlo (S5).
    if (ahora.hora !== HORA_DEL_RESUMEN || ahora.minuto !== MINUTO_DEL_RESUMEN) {
      return { accion: "fuera-de-hora" };
    }

    const latido = await leerLatido(entorno, buscar);
    // La agenda y su tarjeta son del PC (S2, S4): si ya avisó hoy, la nube no
    // dice nada. Sin latido, el resumen es la red de seguridad (S1).
    if (latido?.dia === ahora.dia) {
      return { accion: "la-pc-ya-mando" };
    }

    let dias;
    try {
      dias = await climaDeTresDias(buscar);
    } catch (error) {
      // Medio resumen es peor que ninguno: sin los tres días no se dice nada.
      return { accion: "sin-clima", motivo: error.message };
    }

    const chats = chatsDe(entorno);
    const token = entorno.TELEGRAM_BOT_TOKEN;
    if (!token) {
      return { accion: "sin-configuracion", motivo: "falta TELEGRAM_BOT_TOKEN" };
    }
    if (chats.length === 0) {
      return { accion: "sin-configuracion", motivo: "falta CHATS" };
    }

    const texto = textoDeMatinas(dias);
    const enviados = [];
    const fallidos = [];
    for (const chat of chats) {
      // Un chat que falla no puede llevarse por delante al siguiente.
      try {
        const respuesta = await buscar(`${API_TELEGRAM}/bot${token}/sendMessage`, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            chat_id: chat,
            text: texto,
            // Sin esto, el móvil despliega una vista previa que tapa el resumen.
            disable_web_page_preview: true,
          }),
        });
        if (respuesta.ok) enviados.push(chat);
        else fallidos.push(chat);
      } catch {
        fallidos.push(chat);
      }
    }

    return { accion: "enviado", chats: enviados.length, fallidos: fallidos.length, dia: ahora.dia };
  } catch (error) {
    // La promesa del cron: siempre resuelve, pase lo que pase.
    return { accion: "error", motivo: error.message };
  }
}

/**
 * Los tres días del resumen, ya en objetos.
 *
 * Lanza si Open-Meteo falla o no da días: quien llama decide callarse, y así el
 * «sin clima» queda en un solo sitio.
 */
async function climaDeTresDias(buscar) {
  const parametros = new URLSearchParams({
    latitude: String(LATITUD),
    longitude: String(LONGITUD),
    daily:
      "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max",
    timezone: "Europe/Madrid",
    forecast_days: "3",
  });
  const respuesta = await buscar(`${API_CLIMA}?${parametros}`);
  if (!respuesta.ok) {
    throw new Error(`Open-Meteo dijo ${respuesta.status}`);
  }
  const serie = (await respuesta.json())?.daily;
  const fechas = serie?.time;
  if (!Array.isArray(fechas) || fechas.length === 0) {
    throw new Error("Open-Meteo no dio días");
  }
  const en = (clave, i) => (Array.isArray(serie[clave]) ? serie[clave][i] : undefined);
  return fechas.slice(0, 3).map((fecha, i) => ({
    fecha,
    descripcion: descripcionDe(en("weather_code", i)),
    tMax: numeroDe(en("temperature_2m_max", i)),
    tMin: numeroDe(en("temperature_2m_min", i)),
    probLluvia: numeroDe(en("precipitation_probability_max", i)),
    viento: numeroDe(en("wind_speed_10m_max", i)),
  }));
}

// El vocabulario del PC, copiado de `modules/weather/service.py`: dos textos
// para el mismo cielo serían dos verdades para el mismo pronóstico.
const WMO = {
  0: "Despejado",
  1: "Mayormente despejado",
  2: "Parcialmente nublado",
  3: "Nublado",
  45: "Niebla",
  48: "Niebla con escarcha",
  51: "Llovizna débil",
  53: "Llovizna",
  55: "Llovizna intensa",
  56: "Llovizna helada",
  57: "Llovizna helada intensa",
  61: "Lluvia débil",
  63: "Lluvia",
  65: "Lluvia fuerte",
  66: "Lluvia helada",
  67: "Lluvia helada fuerte",
  71: "Nieve débil",
  73: "Nieve",
  75: "Nieve fuerte",
  77: "Granos de nieve",
  80: "Chubascos débiles",
  81: "Chubascos",
  82: "Chubascos fuertes",
  85: "Chubascos de nieve",
  86: "Chubascos de nieve fuertes",
  95: "Tormenta",
  96: "Tormenta con granizo",
  99: "Tormenta con granizo fuerte",
};

/** La condición en español, o `null` si el código no consta o no se entiende. */
function descripcionDe(codigo) {
  if (typeof codigo !== "number") return null;
  return WMO[codigo] ?? null;
}

/** Un número del payload, o `null`: un nulo no es un cero (S6). */
function numeroDe(valor) {
  if (typeof valor !== "number" || !Number.isFinite(valor)) return null;
  return valor;
}

/**
 * El emoji del cielo de ese día, con las mismas reglas que el PC.
 *
 * Sin condición no hay emoji: un sol diría despejado, y el dato que falta no
 * afirma nada.
 */
function emojiDe(descripcion) {
  const texto = String(descripcion ?? "").toLowerCase();
  if (texto.includes("tormenta")) return "⛈️";
  if (texto.includes("nieve") || texto.includes("nevad")) return "❄️";
  if (texto.includes("lluvia") || texto.includes("chubasco")) return "🌧️";
  if (texto.includes("nube") || texto.includes("nublado")) return "⛅";
  return texto ? "☀️" : "";
}

const NOMBRE_DEL_DIA = new Intl.DateTimeFormat("es-ES", {
  timeZone: "Europe/Madrid",
  weekday: "long",
});

/** «Jueves», o nada si la fecha no se entiende: un paréntesis vacío no dice nada. */
function nombreDelDia(fecha) {
  if (!esDia(fecha)) return "";
  // Mediodía UTC: a esa hora la fecha de Madrid sigue siendo la de Open-Meteo.
  const nombre = NOMBRE_DEL_DIA.format(new Date(`${fecha}T12:00:00Z`));
  return nombre.charAt(0).toUpperCase() + nombre.slice(1);
}

function grados(valor) {
  return valor === null ? "sin dato" : `${Math.round(valor)}°C`;
}

/** Cero por ciento afirmaría que no llueve; sin dato se dice el hueco (S6). */
function lluviaDe(probabilidad) {
  return probabilidad === null ? "lluvia sin dato" : `lluvia ${Math.round(probabilidad)}%`;
}

function vientoDe(kmh) {
  return kmh === null ? "viento sin dato" : `viento ${Math.round(kmh)} km/h`;
}

/** Una línea por día. Texto plano: el bot no pone `parse_mode` en ningún sitio. */
function lineaDelDia(etiqueta, dia) {
  const nombre = nombreDelDia(dia.fecha);
  const cuando = nombre ? `${etiqueta} (${nombre})` : etiqueta;
  const cielo = emojiDe(dia.descripcion);
  return (
    `${cielo ? `${cielo} ` : ""}${cuando}: ${dia.descripcion || "sin dato"} · ` +
    `${grados(dia.tMax)} / ${grados(dia.tMin)} · ` +
    `${lluviaDe(dia.probLluvia)} · ${vientoDe(dia.viento)}`
  );
}

/** El mensaje entero: cabecera, línea en blanco y un día por línea. */
function textoDeMatinas(dias) {
  const etiquetas = ["Hoy", "Mañana", "Pasado mañana"];
  const lineas = [`El tiempo a 3 días vista · ${LUGAR}`, ""];
  dias.slice(0, 3).forEach((dia, i) => lineas.push(lineaDelDia(etiquetas[i], dia)));
  return lineas.join("\n");
}
