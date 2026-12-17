import { test } from "node:test";
import assert from "node:assert/strict";

import worker, {
  chatsDe,
  horaDeMadrid,
  manejarLatido,
  resumenMatinas,
} from "../src/index.js";

/**
 * El resumen de las 09:30 y el latido del PC, sin red y con el reloj parado:
 * `buscar` y `mock.timers` entran por parámetro, así que lo que se comprueba es
 * la lógica —quién habla, qué dice y qué se escribe en GitHub—, no Cloudflare,
 * ni Telegram, ni Open-Meteo.
 */

const ENTORNO = {
  TELEGRAM_BOT_TOKEN: "123:abc",
  LATIDO_SECRETO: "latido-secreto",
  CHATS: "7, 9 ,",
  GITHUB_TOKEN: "ghp_prueba",
  GITHUB_REPO: "owner/personalos-inbox",
  GITHUB_RAMA: "main",
};

// Los dos lados del horario de verano: 09:30 en Madrid es 08:30 UTC en enero y
// 07:30 UTC en julio.
const INVIERNO_0930 = Date.parse("2026-01-15T08:30:00Z");
const VERANO_0930 = Date.parse("2026-07-15T07:30:00Z");
const INVIERNO_1030 = Date.parse("2026-01-15T09:30:00Z");

const DIA = "2026-01-15";

function enBase64(texto) {
  return Buffer.from(texto, "utf-8").toString("base64");
}

/** Lo que da Open-Meteo para los tres días, con los códigos WMO de verdad. */
function clima(cambios = {}) {
  return {
    daily: {
      time: ["2026-01-15", "2026-01-16", "2026-01-17"],
      weather_code: [3, 61, 2],
      temperature_2m_max: [21.4, 18.2, 19.6],
      temperature_2m_min: [8.3, 9.1, 7.4],
      precipitation_probability_max: [0, 80, 10],
      wind_speed_10m_max: [14.2, 22.7, 9.4],
      ...cambios,
    },
  };
}

/**
 * Un `fetch` de mentira que apunta lo que se le pide y contesta como cada
 * servicio: GitHub (latido), Open-Meteo y Telegram.
 */
function buscarDeMentira({ latido = null, datosClima = null, respuestaClima = null } = {}) {
  const llamadas = [];
  const buscar = async (url, opciones = {}) => {
    llamadas.push({ url, opciones });

    if (url.includes("/contents/latido.json")) {
      if (opciones.method === "PUT") return new Response("{}", { status: 201 });
      if (!latido) return new Response("{}", { status: 404 });
      const guardado = JSON.stringify({ dia: latido, recibido: "2026-01-15T05:00:00.000Z" });
      return new Response(
        JSON.stringify({ sha: "sha-viejo", content: enBase64(guardado) }),
        { status: 200 },
      );
    }
    if (url.startsWith("https://api.open-meteo.com/")) {
      if (respuestaClima) return respuestaClima;
      return new Response(JSON.stringify(datosClima ?? clima()), { status: 200 });
    }
    if (url.startsWith("https://api.telegram.org/")) {
      return new Response('{"ok":true}', { status: 200 });
    }
    assert.fail(`no debería salir a ${url}`);
  };
  return { buscar, llamadas, envios: () => llamadas.filter((l) => l.url.includes("sendMessage")) };
}

test("el 09:30 de Madrid cae a las 08:30Z en invierno y a las 07:30Z en verano", () => {
  assert.deepEqual(horaDeMadrid(new Date(INVIERNO_0930)), {
    dia: "2026-01-15",
    hora: 9,
    minuto: 30,
  });
  assert.deepEqual(horaDeMadrid(new Date(VERANO_0930)), {
    dia: "2026-07-15",
    hora: 9,
    minuto: 30,
  });
});

test("a las 09:30 de Madrid en invierno el resumen sale", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: INVIERNO_0930 });
  const { buscar, envios } = buscarDeMentira();

  assert.deepEqual(await resumenMatinas(ENTORNO, buscar), {
    accion: "enviado",
    chats: 2,
    fallidos: 0,
    dia: "2026-01-15",
  });
  assert.equal(envios().length, 2);
});

test("a las 10:30 de Madrid no se manda nada: de los dos crons trabaja uno", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: INVIERNO_1030 });
  const { buscar, llamadas } = buscarDeMentira();

  assert.deepEqual(await resumenMatinas(ENTORNO, buscar), { accion: "fuera-de-hora" });
  // Ni siquiera se mira el latido ni el clima: no hay nada que decidir.
  assert.equal(llamadas.length, 0);
});

test("a las 09:30 de Madrid en verano también sale: la guarda no depende del huso", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: VERANO_0930 });
  const { buscar, envios } = buscarDeMentira();

  assert.deepEqual(await resumenMatinas(ENTORNO, buscar), {
    accion: "enviado",
    chats: 2,
    fallidos: 0,
    dia: "2026-07-15",
  });
  assert.equal(envios().length, 2);
});

test("si el latido trae el día de hoy, la nube calla (S2)", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: INVIERNO_0930 });
  const deHoy = buscarDeMentira({ latido: DIA });

  assert.deepEqual(await resumenMatinas(ENTORNO, deHoy.buscar), { accion: "la-pc-ya-mando" });
  // Sólo la lectura del latido: ni clima ni Telegram.
  assert.equal(deHoy.llamadas.length, 1);
  assert.equal(deHoy.envios().length, 0);

  // El de ayer no calla nada: es otra red de seguridad, la de hoy no existe.
  const deAyer = buscarDeMentira({ latido: "2026-01-14" });
  assert.equal((await resumenMatinas(ENTORNO, deAyer.buscar)).accion, "enviado");
});

test("sin latido, un sendMessage por chat con los tres días y sin Markdown", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: INVIERNO_0930 });
  const { buscar, envios } = buscarDeMentira();

  await resumenMatinas(ENTORNO, buscar);

  const [primero, segundo] = envios();
  assert.equal(primero.url, "https://api.telegram.org/bot123:abc/sendMessage");
  assert.equal(primero.opciones.method, "POST");

  const cuerpo = JSON.parse(primero.opciones.body);
  assert.equal(cuerpo.chat_id, "7");
  assert.equal(cuerpo.disable_web_page_preview, true);
  // El bot nunca pone `parse_mode`: unos asteriscos se leerían tal cual.
  assert.equal(cuerpo.parse_mode, undefined);
  assert.doesNotMatch(cuerpo.text, /\*/);

  assert.deepEqual(cuerpo.text.split("\n"), [
    "El tiempo a 3 días vista · Linköping",
    "",
    "⛅ Hoy (Jueves): Nublado · 21°C / 8°C · lluvia 0% · viento 14 km/h",
    "🌧️ Mañana (Viernes): Lluvia débil · 18°C / 9°C · lluvia 80% · viento 23 km/h",
    "⛅ Pasado mañana (Sábado): Parcialmente nublado · 20°C / 7°C · lluvia 10% · viento 9 km/h",
  ]);

  assert.equal(JSON.parse(segundo.opciones.body).chat_id, "9");
  assert.equal(JSON.parse(segundo.opciones.body).text, cuerpo.text);
});

test("una probabilidad que falta se escribe «lluvia sin dato», nunca un 0% (S6)", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: INVIERNO_0930 });
  const datos = clima();
  delete datos.daily.precipitation_probability_max;
  const { buscar, envios } = buscarDeMentira({ datosClima: datos });

  await resumenMatinas(ENTORNO, buscar);

  const { text } = JSON.parse(envios()[0].opciones.body);
  assert.equal(text.split("\n")[2], "⛅ Hoy (Jueves): Nublado · 21°C / 8°C · lluvia sin dato · viento 14 km/h");
  assert.doesNotMatch(text, /lluvia 0%/);
});

test("una condición que falta no inventa cielo: ni emoji, ni «Despejado»", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: INVIERNO_0930 });
  const { buscar, envios } = buscarDeMentira({
    datosClima: clima({ weather_code: [null, 61, 2] }),
  });

  await resumenMatinas(ENTORNO, buscar);

  assert.equal(
    JSON.parse(envios()[0].opciones.body).text.split("\n")[2],
    "Hoy (Jueves): sin dato · 21°C / 8°C · lluvia 0% · viento 14 km/h",
  );
});

test("si Open-Meteo falla no se manda medio resumen", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: INVIERNO_0930 });

  for (const esperado of [
    { respuestaClima: new Response("{}", { status: 503 }), motivo: "Open-Meteo dijo 503" },
    {
      respuestaClima: new Response(JSON.stringify({ daily: { time: [] } }), { status: 200 }),
      motivo: "Open-Meteo no dio días",
    },
  ]) {
    const { buscar, envios } = buscarDeMentira(esperado);
    assert.deepEqual(await resumenMatinas(ENTORNO, buscar), {
      accion: "sin-clima",
      motivo: esperado.motivo,
    });
    assert.equal(envios().length, 0);
  }

  const sinRed = buscarDeMentira();
  sinRed.buscar = async (url) => {
    if (url.startsWith("https://api.open-meteo.com/")) throw new Error("EAI_AGAIN");
    return new Response("{}", { status: 404 });
  };
  assert.deepEqual(await resumenMatinas(ENTORNO, sinRed.buscar), {
    accion: "sin-clima",
    motivo: "EAI_AGAIN",
  });
});

test("un chat que falla no impide el envío a los demás, y se dice cuántos fueron", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: INVIERNO_0930 });
  const { buscar } = buscarDeMentira();
  const conFallo = async (url, opciones = {}) => {
    if (url.includes("sendMessage")) {
      const { chat_id: chat } = JSON.parse(opciones.body);
      if (chat === "7") return new Response('{"ok":false}', { status: 400 });
    }
    return buscar(url, opciones);
  };

  assert.deepEqual(await resumenMatinas(ENTORNO, conFallo), {
    accion: "enviado",
    chats: 1,
    fallidos: 1,
    dia: "2026-01-15",
  });
});

test("sin CHATS no se inventa un destinatario", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: INVIERNO_0930 });
  const { buscar, envios } = buscarDeMentira();

  assert.deepEqual(await resumenMatinas({ ...ENTORNO, CHATS: " , " }, buscar), {
    accion: "sin-configuracion",
    motivo: "falta CHATS",
  });
  assert.equal(envios().length, 0);
});

test("los chat ids se parten por comas, sin espacios ni huecos", () => {
  assert.deepEqual(chatsDe({ CHATS: "7, 9 ," }), ["7", "9"]);
  assert.deepEqual(chatsDe({}), []);
});

function peticionLatido(opciones = {}) {
  const { secreto = "latido-secreto", cuerpo = { dia: DIA }, metodo = "POST", texto } = opciones;
  const cabeceras = new Headers();
  if (secreto !== null) cabeceras.set("X-Victoria-Latido", secreto);
  return new Request("https://buzon.example.workers.dev/latido", {
    method: metodo,
    headers: cabeceras,
    body: metodo === "POST" ? (texto ?? JSON.stringify(cuerpo)) : undefined,
  });
}

test("POST /latido con el secreto escribe latido.json en la raíz del repo", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: Date.parse("2026-01-15T05:00:00Z") });
  const { buscar, llamadas } = buscarDeMentira();

  const respuesta = await manejarLatido(peticionLatido(), ENTORNO, buscar);

  assert.equal(respuesta.status, 200);
  assert.deepEqual(await respuesta.json(), { ok: true });

  const escritura = llamadas.find((l) => l.opciones.method === "PUT");
  assert.equal(
    escritura.url,
    "https://api.github.com/repos/owner/personalos-inbox/contents/latido.json",
  );
  const cuerpo = JSON.parse(escritura.opciones.body);
  assert.equal(cuerpo.message, "latido: 2026-01-15");
  assert.equal(cuerpo.branch, "main");
  // Todavía no había fichero: sin `sha`, que GitHub rechazaría como sobrante.
  assert.equal(cuerpo.sha, undefined);
  assert.deepEqual(JSON.parse(Buffer.from(cuerpo.content, "base64").toString("utf-8")), {
    dia: "2026-01-15",
    recibido: "2026-01-15T05:00:00.000Z",
  });
});

test("el latido de mañana reescribe el de ayer: manda el sha del fichero que había", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: Date.parse("2026-01-16T05:00:00Z") });
  const { buscar, llamadas } = buscarDeMentira({ latido: "2026-01-15" });

  const respuesta = await manejarLatido(
    peticionLatido({ cuerpo: { dia: "2026-01-16" } }),
    ENTORNO,
    buscar,
  );

  assert.equal(respuesta.status, 200);
  const cuerpo = JSON.parse(llamadas.find((l) => l.opciones.method === "PUT").opciones.body);
  // Sin `sha` GitHub contesta 422 y el latido se quedaría con la fecha de ayer:
  // el resumen hablaría de más todos los días siguientes.
  assert.equal(cuerpo.sha, "sha-viejo");
});

test("un latido con el secreto equivocado no escribe nada", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: INVIERNO_0930 });
  const { buscar, llamadas } = buscarDeMentira();

  const respuesta = await manejarLatido(peticionLatido({ secreto: "otro" }), ENTORNO, buscar);

  assert.equal(respuesta.status, 401);
  assert.equal((await respuesta.json()).ok, false);
  assert.equal(llamadas.length, 0);
});

test("sin LATIDO_SECRETO configurado no se acepta ningún latido", async () => {
  const buscar = async () => assert.fail("no debería salir a la red");
  const respuesta = await manejarLatido(peticionLatido(), { ...ENTORNO, LATIDO_SECRETO: "" }, buscar);
  // 500 y no 401: el fallo es de configuración, y así se ve.
  assert.equal(respuesta.status, 500);
});

test("un día mal formado no llega a GitHub", async () => {
  const buscar = async () => assert.fail("no debería salir a la red");
  for (const dia of ["2026-1-15", "2026-02-31", "15/01/2026", "", null, 20260115]) {
    const respuesta = await manejarLatido(peticionLatido({ cuerpo: { dia } }), ENTORNO, buscar);
    assert.equal(respuesta.status, 400, `debería rechazar ${JSON.stringify(dia)}`);
  }
  const sinJson = await manejarLatido(peticionLatido({ texto: "no soy json" }), ENTORNO, buscar);
  assert.equal(sinJson.status, 400);
});

test("el Worker separa /latido del webhook de Telegram", async () => {
  // Sin `buscar` inyectado: ninguna de las dos peticiones llega a la red.
  const latido = await worker.fetch(peticionLatido({ secreto: "otro" }), ENTORNO);
  assert.equal(latido.status, 401);

  const webhook = await worker.fetch(
    new Request("https://buzon.example.workers.dev/", { method: "GET" }),
    ENTORNO,
  );
  assert.equal(webhook.status, 405);
});

test("el resumen nunca lanza: una excepción se devuelve como objeto", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: INVIERNO_0930 });
  const buscar = async () => {
    throw new Error("boom");
  };
  // El latido ilegible no rompe nada: se lee como «el PC no avisó».
  assert.deepEqual(await resumenMatinas(ENTORNO, buscar), {
    accion: "sin-clima",
    motivo: "boom",
  });
});
