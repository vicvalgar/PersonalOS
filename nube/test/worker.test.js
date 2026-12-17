import { test } from "node:test";
import assert from "node:assert/strict";

import { manejar, guardar, nombreDeFichero, base64 } from "../src/index.js";

/**
 * Los tests de la puerta y del guardado, sin red y sin wrangler: `manejar` recibe
 * un `fetch` de mentira, así que lo que se comprueba es la lógica de verdad —qué
 * se manda a GitHub, con qué nombre y qué se contesta a Telegram—, no la API de
 * Cloudflare.
 */

const SECRETO = "s3cr3t0";
const ENTORNO = {
  TELEGRAM_SECRETO: SECRETO,
  GITHUB_TOKEN: "ghp_prueba",
  GITHUB_REPO: "owner/personalos-inbox",
  GITHUB_RAMA: "main",
};

const UPDATE = {
  update_id: 123456789,
  message: {
    message_id: 42,
    date: 1764000000,
    chat: { id: 7, type: "private" },
    from: { id: 7, is_bot: false, first_name: "Victoria" },
    text: "hola caracola",
  },
};

/** Lo que devuelve GitHub por defecto: fichero creado. */
function gitHubResponde(status = 201) {
  return async () => new Response("{}", { status });
}

function peticion(cuerpo = UPDATE, opciones = {}) {
  const { metodo = "POST", secreto = SECRETO, texto } = opciones;
  const cabeceras = new Headers();
  if (secreto !== null) cabeceras.set("X-Telegram-Bot-Api-Secret-Token", secreto);
  return new Request("https://buzon.example.workers.dev/", {
    method: metodo,
    headers: cabeceras,
    body: metodo === "POST" ? (texto ?? JSON.stringify(cuerpo)) : undefined,
  });
}

test("un update válido se guarda como <update_id>.json en la raíz del repo", async () => {
  const llamadas = [];
  const buscar = async (url, opciones) => {
    llamadas.push({ url, opciones });
    return new Response("{}", { status: 201 });
  };

  const respuesta = await manejar(peticion(), ENTORNO, buscar);

  assert.equal(respuesta.status, 200);
  assert.deepEqual(await respuesta.json(), { ok: true, guardado: 123456789 });
  assert.equal(llamadas.length, 1);

  const { url, opciones } = llamadas[0];
  assert.equal(
    url,
    "https://api.github.com/repos/owner/personalos-inbox/contents/123456789.json",
  );
  assert.equal(opciones.method, "PUT");
  assert.equal(opciones.headers.authorization, "Bearer ghp_prueba");

  const cuerpo = JSON.parse(opciones.body);
  assert.equal(cuerpo.branch, "main");
  assert.equal(cuerpo.message, "buzón: 123456789");
  const crudo = Buffer.from(cuerpo.content, "base64").toString("utf-8");
  assert.deepEqual(JSON.parse(crudo), UPDATE);
});

test("el update se guarda entero: lo que el lector interpreta es el update crudo", async () => {
  const llamadas = [];
  const buscar = async (url, opciones) => {
    llamadas.push({ opciones });
    return new Response("{}", { status: 201 });
  };
  await manejar(peticion(), ENTORNO, buscar);

  const cuerpo = JSON.parse(llamadas[0].opciones.body);
  const guardado = JSON.parse(Buffer.from(cuerpo.content, "base64").toString("utf-8"));
  // El nombre del Worker no inventa un formato: `describir()` del PC lee
  // exactamente estas claves.
  assert.deepEqual(guardado["message"]["chat"], { id: 7, type: "private" });
  assert.equal(guardado["message"]["text"], "hola caracola");
});

test("un método que no es POST se rechaza sin llamar a GitHub", async () => {
  const buscar = async () => assert.fail("no debería salir a la red");
  const respuesta = await manejar(peticion(null, { metodo: "GET" }), ENTORNO, buscar);
  assert.equal(respuesta.status, 405);
});

test("un secreto distinto no se guarda y no sale a la red", async () => {
  const buscar = async () => assert.fail("no debería salir a la red");
  const respuesta = await manejar(peticion(UPDATE, { secreto: "otro" }), ENTORNO, buscar);
  assert.equal(respuesta.status, 401);
  assert.equal((await respuesta.json()).ok, false);
});

test("sin secreto configurado no se acepta nada", async () => {
  const buscar = async () => assert.fail("no debería salir a la red");
  const respuesta = await manejar(peticion(), { ...ENTORNO, TELEGRAM_SECRETO: "" }, buscar);
  // 500 y no 401: el fallo es de configuración, no del que llama, y así se ve.
  assert.equal(respuesta.status, 500);
});

test("un cuerpo que no es JSON se rechaza", async () => {
  const buscar = async () => assert.fail("no debería salir a la red");
  const respuesta = await manejar(peticion(null, { texto: "no soy json" }), ENTORNO, buscar);
  assert.equal(respuesta.status, 400);
});

test("sin update_id numérico no se guarda nada", async () => {
  const buscar = async () => assert.fail("no debería salir a la red");
  for (const cuerpo of [
    { message: { text: "sin id" } },
    { update_id: "123456789" },
    // `true` es lo que se cuela si se comprueba con typeof.
    { update_id: true },
    { update_id: 1.5 },
  ]) {
    const respuesta = await manejar(peticion(cuerpo), ENTORNO, buscar);
    assert.equal(respuesta.status, 400, `debería rechazar ${JSON.stringify(cuerpo)}`);
  }
});

test("si el fichero ya estaba (422/409) se contesta guardado: el reintento no duplica", async () => {
  for (const status of [422, 409]) {
    const respuesta = await manejar(peticion(), ENTORNO, gitHubResponde(status));
    assert.equal(respuesta.status, 200, `status de GitHub ${status}`);
    assert.deepEqual(await respuesta.json(), { ok: true, guardado: 123456789 });
  }
});

test("si GitHub falla no se contesta 200: Telegram tiene que reintentar", async () => {
  const respuesta = await manejar(peticion(), ENTORNO, gitHubResponde(500));
  assert.equal(respuesta.status, 502);
  assert.equal((await respuesta.json()).ok, false);
});

test("una excepción de red no se convierte en un mensaje perdido en silencio", async () => {
  const buscar = async () => {
    throw new Error("EAI_AGAIN");
  };
  const respuesta = await manejar(peticion(), ENTORNO, buscar);
  assert.equal(respuesta.status, 502);
  assert.match((await respuesta.json()).motivo, /EAI_AGAIN/);
});

test("la respuesta no repite el mensaje del usuario (S8: «guardado» y nada más)", async () => {
  const respuesta = await manejar(peticion(), ENTORNO, gitHubResponde(201));
  const texto = await respuesta.text();
  assert.doesNotMatch(texto, /hola caracola/);
  assert.doesNotMatch(texto, /ghp_prueba/);
});

test("sin GITHUB_TOKEN o sin repo el guardado no inventa una petición a medias", async () => {
  await assert.rejects(
    () => guardar(UPDATE, { GITHUB_REPO: "x/y" }, gitHubResponde()),
    /faltan GITHUB_TOKEN o GITHUB_REPO/,
  );
  await assert.rejects(
    () => guardar(UPDATE, { GITHUB_TOKEN: "t" }, gitHubResponde()),
    /faltan GITHUB_TOKEN o GITHUB_REPO/,
  );
});

test("el nombre del fichero es el update_id, sin subcarpetas", () => {
  // El lector del PC sólo mira `*.json` del primer nivel: una subcarpeta sería un
  // buzón mudo, lleno de mensajes que nadie ve.
  assert.equal(nombreDeFichero(123456789), "123456789.json");
  assert.doesNotMatch(nombreDeFichero(1), /\//);
});

test("base64 sobrevive a acentos y emojis", () => {
  const texto = "mañana: reunión 📅\n";
  const vuelta = Buffer.from(base64(texto), "base64").toString("utf-8");
  assert.equal(vuelta, texto);
});
