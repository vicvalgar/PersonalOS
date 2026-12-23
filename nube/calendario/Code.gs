/**
 * Puente de VictorIA con Google Calendar (v2: crear, listar, mover y borrar).
 *
 * El PC o Hermes mandan un POST con token compartido y `accion` (`crear`,
 * `listar`, `mover`, `borrar`; si se omite `accion`, se asume `crear` por
 * retrocompatibilidad).
 *
 * Propiedades del script (Configuración del proyecto -> Propiedades del script):
 *   CALENDARIO_TOKEN  contraseña compartida entre VictorIA/Hermes y este script
 *   CALENDARIO_ID     opcional; si falta, se usa el calendario por defecto
 */

var PROPIEDAD_TOKEN = 'CALENDARIO_TOKEN';
var PROPIEDAD_CALENDARIO = 'CALENDARIO_ID';
var AVISOS_DEFECTO = [0, 15];
var MAX_MINUTOS_AVISO = 40320; // Tope de Google Calendar (4 semanas)
var COLORES_VALIDOS = {
  '1': true, '2': true, '3': true, '4': true, '5': true, '6': true,
  '7': true, '8': true, '9': true, '10': true, '11': true
};

/**
 * Punto de entrada HTTP POST. Siempre contesta JSON para que el cliente reciba
 * un motivo claro en lugar de un error HTML sin contexto.
 */
function doPost(e) {
  try {
    var datos = leerCuerpo_(e);
    if (datos === null) {
      return respuesta_({ ok: false, codigo: 400, motivo: 'el cuerpo no es JSON' });
    }

    if (!tokenCorrecto_(datos.token)) {
      return respuesta_({ ok: false, codigo: 403, motivo: 'token incorrecto' });
    }

    var calendario = calendario_();
    if (calendario === null) {
      return respuesta_({ ok: false, codigo: 400, motivo: 'no encuentro el calendario' });
    }

    var accion = texto_(datos.accion).toLowerCase() || 'crear';
    if (accion === 'crear') {
      return accionCrear_(calendario, datos);
    }
    if (accion === 'listar') {
      return accionListar_(calendario, datos);
    }
    if (accion === 'mover') {
      return accionMover_(calendario, datos);
    }
    if (accion === 'borrar') {
      return accionBorrar_(calendario, datos);
    }
    return respuesta_({ ok: false, codigo: 400, motivo: 'accion no soportada: ' + accion });
  } catch (error) {
    return respuesta_({
      ok: false,
      codigo: 500,
      motivo: 'error interno: ' + error
    });
  }
}

function accionCrear_(calendario, datos) {
  var tituloBase = texto_(datos.titulo);
  if (!tituloBase) {
    return respuesta_({ ok: false, codigo: 400, motivo: 'falta el titulo' });
  }

  var inicio = fecha_(datos.inicio);
  if (inicio === null) {
    return respuesta_({ ok: false, codigo: 400, motivo: 'la fecha no se entiende' });
  }

  var categoria = texto_(datos.categoria);
  var titulo = (categoria && tituloBase.charAt(0) !== '[')
    ? '[' + categoria + '] ' + tituloBase
    : tituloBase;

  var descripcion = texto_(datos.descripcion);
  if (!descripcion && datos.accion === undefined) {
    descripcion = categoria;
  }

  var opciones = { description: descripcion };
  var todoElDia = datos.todo_el_dia === true;
  var evento;
  if (todoElDia) {
    evento = calendario.createAllDayEvent(titulo, inicio, opciones);
  } else {
    var duracionMin = enteroPositivo_(datos.duracion_min, datos.accion ? 30 : 60);
    var fin = new Date(inicio.getTime() + duracionMin * 60 * 1000);
    evento = calendario.createEvent(titulo, inicio, fin, opciones);
  }

  aplicarAvisos_(evento, datos, todoElDia);
  aplicarColor_(evento, datos);

  return respuesta_({
    ok: true,
    id: evento.getId(),
    avisos: evento.getPopupReminders(),
    color: evento.getColor() || ''
  });
}

function accionListar_(calendario, datos) {
  var desdeTxt = texto_(datos.desde);
  var hastaTxt = texto_(datos.hasta);
  var desde = desdeTxt ? fechaDia_(desdeTxt, false) : inicioHoy_();
  if (desde === null) {
    return respuesta_({ ok: false, codigo: 400, motivo: 'fecha desde invalida' });
  }
  var hasta = hastaTxt
    ? fechaDia_(hastaTxt, true)
    : new Date(desde.getTime() + 7 * 24 * 60 * 60 * 1000);
  if (hasta === null) {
    return respuesta_({ ok: false, codigo: 400, motivo: 'fecha hasta invalida' });
  }

  var eventos = calendario.getEvents(desde, hasta).map(function (ev) {
    var todoElDia = ev.isAllDayEvent();
    return {
      id: ev.getId(),
      titulo: ev.getTitle(),
      inicio: formatearIso_(todoElDia ? ev.getAllDayStartDate() : ev.getStartTime()),
      fin: formatearIso_(todoElDia ? ev.getAllDayEndDate() : ev.getEndTime()),
      todo_el_dia: todoElDia,
      descripcion: ev.getDescription() || '',
      avisos: ev.getPopupReminders(),
      color: ev.getColor() || ''
    };
  });

  return respuesta_({ ok: true, total: eventos.length, eventos: eventos });
}

function accionMover_(calendario, datos) {
  var nuevoInicio = fecha_(datos.nuevo_inicio);
  if (nuevoInicio === null) {
    return respuesta_({ ok: false, codigo: 400, motivo: 'nuevo_inicio no se entiende' });
  }

  var evento = buscarEvento_(calendario, datos);
  if (evento === null) {
    return respuesta_({ ok: false, codigo: 404, motivo: 'evento no encontrado' });
  }

  var todoElDia = datos.todo_el_dia === true || (datos.todo_el_dia !== false && evento.isAllDayEvent());
  if (todoElDia) {
    evento.setAllDayDate(nuevoInicio);
  } else {
    var duracionMs = evento.getEndTime().getTime() - evento.getStartTime().getTime();
    var duracionMin = enteroPositivo_(datos.duracion_min, 0);
    if (duracionMin > 0) {
      duracionMs = duracionMin * 60 * 1000;
    } else if (duracionMs <= 0) {
      duracionMs = 30 * 60 * 1000;
    }
    evento.setTime(nuevoInicio, new Date(nuevoInicio.getTime() + duracionMs));
  }

  var tieneAvisoExplicito = datos.minutos_aviso !== undefined && datos.minutos_aviso !== null && datos.minutos_aviso !== '';
  if (!todoElDia && (tieneAvisoExplicito || evento.getPopupReminders().length === 0)) {
    aplicarAvisos_(evento, datos, false);
  } else if (todoElDia && tieneAvisoExplicito) {
    aplicarAvisos_(evento, datos, true);
  }

  var nuevoTitulo = texto_(datos.titulo);
  if (nuevoTitulo) {
    evento.setTitle(nuevoTitulo);
  }
  if (datos.descripcion !== undefined && datos.descripcion !== null) {
    evento.setDescription(texto_(datos.descripcion));
  }
  aplicarColor_(evento, datos);

  return respuesta_({
    ok: true,
    id: evento.getId(),
    avisos: evento.getPopupReminders(),
    color: evento.getColor() || ''
  });
}

function accionBorrar_(calendario, datos) {
  var evento = buscarEvento_(calendario, datos);
  if (evento === null) {
    return respuesta_({ ok: false, codigo: 404, motivo: 'evento no encontrado' });
  }
  var id = evento.getId();
  var titulo = evento.getTitle();
  evento.deleteEvent();
  return respuesta_({ ok: true, id: id, titulo: titulo });
}

function buscarEvento_(calendario, datos) {
  var id = texto_(datos.id);
  if (id) {
    var directo = calendario.getEventById(id);
    if (directo !== null) {
      return directo;
    }
  }
  var buscar = texto_(datos.buscar).toLowerCase();
  if (!buscar) {
    return null;
  }
  var desde = new Date(new Date().getTime() - 24 * 60 * 60 * 1000);
  var hasta = new Date(desde.getTime() + 60 * 24 * 60 * 60 * 1000);
  var candidatos = calendario.getEvents(desde, hasta);
  for (var i = 0; i < candidatos.length; i++) {
    var titulo = (candidatos[i].getTitle() || '').toLowerCase();
    if (titulo.indexOf(buscar) !== -1) {
      return candidatos[i];
    }
  }
  return null;
}

/**
 * Aplica un color de Google Calendar (IDs '1' a '11') si se pasa `datos.color`.
 */
function aplicarColor_(evento, datos) {
  var color = texto_(datos.color);
  if (!color || !COLORES_VALIDOS[color]) {
    return;
  }
  try {
    evento.setColor(color);
  } catch (error) {
    // Algunos calendarios compartidos no permiten cambiar color por evento.
  }
}

/**
 * Configura avisos popup explicitos para que el movil notifique siempre.
 * En eventos con hora garantiza aviso en el momento (0) y otro previo (15 min
 * por defecto, o el indicado en `minutos_aviso`).
 */
function aplicarAvisos_(evento, datos, todoElDia) {
  var lista = normalizarAvisos_(datos.minutos_aviso);
  if (todoElDia) {
    if (lista === null) {
      evento.resetRemindersToDefault();
      return;
    }
    evento.removeAllReminders();
    for (var i = 0; i < lista.length; i++) {
      evento.addPopupReminder(lista[i]);
    }
    return;
  }

  var finales = lista !== null ? lista : AVISOS_DEFECTO.slice();
  evento.removeAllReminders();
  for (var j = 0; j < finales.length; j++) {
    evento.addPopupReminder(finales[j]);
  }
}

function normalizarAvisos_(valor) {
  if (valor === undefined || valor === null || valor === '') {
    return null;
  }
  var salida = [];
  var vistos = {};
  function agregar(n) {
    var num = Number(n);
    if (!isFinite(num) || Math.floor(num) !== num) {
      return;
    }
    if (num < 0 || num > MAX_MINUTOS_AVISO || vistos[num]) {
      return;
    }
    vistos[num] = true;
    salida.push(num);
  }

  if (Object.prototype.toString.call(valor) === '[object Array]') {
    for (var i = 0; i < valor.length; i++) {
      agregar(valor[i]);
    }
    return salida.length ? salida : null;
  }

  var unico = Number(valor);
  if (!isFinite(unico) || Math.floor(unico) !== unico || unico < 0 || unico > MAX_MINUTOS_AVISO) {
    return null;
  }
  agregar(0);
  if (unico > 0) {
    agregar(unico);
  }
  return salida;
}

function enteroPositivo_(valor, defecto) {
  if (valor === undefined || valor === null || valor === '') {
    return defecto;
  }
  var num = Number(valor);
  if (!isFinite(num) || Math.floor(num) !== num || num <= 0) {
    return defecto;
  }
  return num;
}

/** El JSON del cuerpo del POST, o null si no se entiende. */
function leerCuerpo_(e) {
  try {
    return JSON.parse(e.postData.contents);
  } catch (error) {
    return null;
  }
}

function tokenCorrecto_(recibido) {
  var esperado = PropertiesService.getScriptProperties().getProperty(PROPIEDAD_TOKEN);
  if (!esperado) {
    return false;
  }
  return texto_(recibido) === esperado.trim() && texto_(recibido) !== '';
}

function calendario_() {
  var ident = texto_(PropertiesService.getScriptProperties().getProperty(PROPIEDAD_CALENDARIO));
  if (!ident) {
    return CalendarApp.getDefaultCalendar();
  }
  return CalendarApp.getCalendarById(ident);
}

/**
 * El `AAAA-MM-DDTHH:MM:SS` que manda el PC, como fecha del script.
 */
function fecha_(texto) {
  var trozos = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})$/.exec(texto_(texto));
  if (trozos === null) {
    return null;
  }
  var fecha = new Date(
    Number(trozos[1]),
    Number(trozos[2]) - 1,
    Number(trozos[3]),
    Number(trozos[4]),
    Number(trozos[5]),
    Number(trozos[6])
  );
  if (isNaN(fecha.getTime())) {
    return null;
  }
  if (fecha.getFullYear() !== Number(trozos[1]) ||
      fecha.getMonth() !== Number(trozos[2]) - 1 ||
      fecha.getDate() !== Number(trozos[3])) {
    return null;
  }
  return fecha;
}

function fechaDia_(texto, finDeDia) {
  var trozos = /^(\d{4})-(\d{2})-(\d{2})$/.exec(texto_(texto));
  if (trozos === null) {
    return null;
  }
  var h = finDeDia ? 23 : 0;
  var m = finDeDia ? 59 : 0;
  var s = finDeDia ? 59 : 0;
  var fecha = new Date(Number(trozos[1]), Number(trozos[2]) - 1, Number(trozos[3]), h, m, s);
  if (isNaN(fecha.getTime()) ||
      fecha.getFullYear() !== Number(trozos[1]) ||
      fecha.getMonth() !== Number(trozos[2]) - 1 ||
      fecha.getDate() !== Number(trozos[3])) {
    return null;
  }
  return fecha;
}

function inicioHoy_() {
  var ahora = new Date();
  return new Date(ahora.getFullYear(), ahora.getMonth(), ahora.getDate(), 0, 0, 0);
}

function formatearIso_(fecha) {
  var tz = Session.getScriptTimeZone() || 'Europe/Madrid';
  return Utilities.formatDate(fecha, tz, "yyyy-MM-dd'T'HH:mm:ss");
}

function texto_(valor) {
  if (valor === null || valor === undefined) {
    return '';
  }
  return String(valor).trim();
}

function respuesta_(carga) {
  return ContentService
    .createTextOutput(JSON.stringify(carga))
    .setMimeType(ContentService.MimeType.JSON);
}
