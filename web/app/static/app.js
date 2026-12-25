"use strict";

const ZONA = "America/Argentina/Buenos_Aires";
const CADA_MS = 30_000;
// Si el último punto tiene más de esto, el marcador se pone gris.
const VIEJO_MIN = 45;

const estado = { yo: null, mapa: null, capas: {}, lugares: [], elegido: null, marcando: false };
const $ = (sel) => document.querySelector(sel);

// Arma nodos sin innerHTML: los nombres y reseñas no pueden inyectar HTML.
function h(tag, attrs = {}, ...hijos) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const hijo of hijos.flat()) if (hijo != null && hijo !== false) el.append(hijo);
  return el;
}

async function api(metodo, ruta, cuerpo) {
  const opciones = { method: metodo, headers: { "x-mapa": "1" }, credentials: "same-origin" };
  if (cuerpo instanceof FormData) opciones.body = cuerpo;
  else if (cuerpo !== undefined) {
    opciones.body = JSON.stringify(cuerpo);
    opciones.headers["content-type"] = "application/json";
  }
  const r = await fetch(ruta, opciones);
  if (r.status === 401) { mostrarLogin(); throw new Error("sin sesión"); }
  const datos = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(datos.detail || `Error ${r.status}`);
  return datos;
}

// ---------- fechas ----------

const fmtFecha = new Intl.DateTimeFormat("es-AR", { timeZone: ZONA, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const fmtDia = new Intl.DateTimeFormat("es-AR", { timeZone: ZONA, day: "numeric", month: "short", year: "numeric" });
const fmtHora = new Intl.DateTimeFormat("es-AR", { timeZone: ZONA, hour: "2-digit", minute: "2-digit" });
const fmtTituloDia = new Intl.DateTimeFormat("es-AR", { timeZone: ZONA, weekday: "long", day: "numeric", month: "long" });
const fecha = (iso) => fmtFecha.format(new Date(iso));
const hora = (iso) => fmtHora.format(new Date(iso));
const dia = (iso) => fmtDia.format(new Date(iso));

function hace(iso) {
  const min = Math.round((Date.now() - new Date(iso)) / 60000);
  if (min < 1) return "recién";
  if (min < 60) return `hace ${min} min`;
  const hs = Math.round(min / 60);
  if (hs < 24) return `hace ${hs} h`;
  return `el ${fecha(iso)}`;
}

function duracion(desde, hasta) {
  const min = Math.round((new Date(hasta) - new Date(desde)) / 60000);
  if (min < 60) return `${min} min`;
  const hs = Math.floor(min / 60), resto = min % 60;
  return resto ? `${hs} h ${resto} min` : `${hs} h`;
}

const estrellas = (n) => (n ? "★".repeat(Math.round(n)) + "☆".repeat(5 - Math.round(n)) : "");

// ---------- login ----------

async function arrancar() {
  const config = await fetch("/api/config").then((r) => r.json());
  document.title = config.titulo;
  document.querySelectorAll("[data-titulo]").forEach((el) => (el.textContent = config.titulo));
  estado.config = config;
  const r = await fetch("/api/yo", { credentials: "same-origin" });
  if (r.ok) entrar(await r.json());
  else mostrarLogin(r.status === 403 ? "Tu mail ya no está en la lista." : "");
}

function mostrarLogin(error = "") {
  $("#app").hidden = true;
  $("#login").hidden = false;
  $("#login-error").textContent = error;
  const { google_client_id: cid, login_dev } = estado.config || {};
  if (login_dev) $("#login-dev").hidden = false;
  if (!cid) return;
  const iniciar = () => {
    google.accounts.id.initialize({ client_id: cid, callback: alEntrarConGoogle });
    google.accounts.id.renderButton($("#boton-google"), { theme: "outline", size: "large", shape: "pill", text: "signin_with", locale: "es" });
  };
  if (window.google?.accounts) iniciar();
  else window.addEventListener("load", iniciar, { once: true });
}

async function alEntrarConGoogle({ credential }) {
  await iniciarSesion("/api/sesion/google", { credencial: credential });
}

async function iniciarSesion(ruta, cuerpo) {
  const r = await fetch(ruta, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(cuerpo) });
  const datos = await r.json().catch(() => ({}));
  if (!r.ok) { $("#login-error").textContent = datos.detail || "No se pudo entrar"; return; }
  entrar(datos);
}

$("#login-dev").addEventListener("submit", (e) => {
  e.preventDefault();
  iniciarSesion("/api/sesion/dev", { email: e.target.email.value });
});

$("#salir").addEventListener("click", async () => {
  await fetch("/api/sesion/salir", { method: "POST" });
  location.reload();
});

// ---------- mapa ----------

function crearMapa() {
  const mapa = L.map("mapa", { zoomControl: false }).setView([-34.6, -58.45], 5);
  L.control.zoom({ position: "topright" }).addTo(mapa);
  L.tileLayer("https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png", {
    maxZoom: 19, subdomains: "abcd",
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a>',
  }).addTo(mapa);
  estado.capas.lugares = L.layerGroup().addTo(mapa);
  estado.capas.recorrido = L.polyline([], { color: "#c4512a", weight: 3, opacity: 0.55 }).addTo(mapa);
  mapa.on("click", (e) => { if (estado.marcando) formularioLugarNuevo(e.latlng); });
  estado.mapa = mapa;
}

function dibujarLugares() {
  const capa = estado.capas.lugares;
  capa.clearLayers();
  for (const l of estado.lugares) {
    const icono = L.divIcon({ className: "", html: `<div class="pin${l.id === estado.elegido ? " elegido" : ""}"></div>`, iconSize: [12, 12] });
    L.marker([l.lat, l.lng], { icon: icono, title: l.nombre || "Lugar sin nombre" })
      .on("click", () => abrirLugar(l.id))
      .addTo(capa);
  }
}

// ---------- ahora ----------

let centrado = false;

async function actualizarAhora() {
  const datos = await api("GET", "/api/ahora");
  const el = $("#estado");
  el.replaceChildren();
  if (!datos.compartiendo && estado.yo.rol !== "admin") {
    el.append("Ahora no está compartiendo la ubicación.");
    estado.capas.yo?.remove();
    estado.capas.recorrido.setLatLngs([]);
    return;
  }
  const u = datos.ultimo;
  if (!u) { el.append("Todavía no llegó ninguna ubicación."); return; }

  const viejo = (Date.now() - new Date(u.registrado)) / 60000 > VIEJO_MIN;
  const icono = L.divIcon({ className: "", html: `<div class="yo${viejo ? " viejo" : ""}"></div>`, iconSize: [18, 18] });
  if (!estado.capas.yo) estado.capas.yo = L.marker([u.lat, u.lng], { icon: icono, zIndexOffset: 1000 }).addTo(estado.mapa);
  else estado.capas.yo.setLatLng([u.lat, u.lng]).setIcon(icono).addTo(estado.mapa);
  estado.capas.recorrido.setLatLngs(datos.recorrido);
  if (!centrado) { estado.mapa.setView([u.lat, u.lng], 14); centrado = true; }

  const lugar = datos.lugar_actual;
  const r = datos.resumen;
  el.append(
    lugar ? h("span", {}, "Está en ", h("strong", {}, lugar.nombre || "un lugar nuevo"), lugar.ciudad ? `, ${lugar.ciudad}` : "", ` desde las ${hora(lugar.llegada)}. `) : "",
    `Última ubicación ${hace(u.registrado)}`,
    u.bateria != null ? ` · batería ${u.bateria}%` : "",
    ".",
    u.bateria != null && u.bateria <= 15 ? h("span", { class: "aviso" }, " Le queda poca batería, puede dejar de actualizarse.") : "",
    datos.proximo ? h("span", { class: "linea" }, "Próximo destino: ", h("strong", {}, datos.proximo)) : "",
    r && r.desde ? h("span", { class: "linea chico" }, `${r.km} km · ${r.lugares} lugares · ${r.ciudades} ciudades desde el ${dia(r.desde)}`) : "",
  );
  if (!datos.compartiendo) el.append(h("span", { class: "aviso linea" }, "Pausado: solo vos la ves."));
  estado.proximo = datos.proximo;
}

// ---------- lugares ----------

async function cargarLugares() {
  estado.lugares = await api("GET", "/api/lugares");
  dibujarLugares();
}

function vistaLugares() {
  const admin = estado.yo.rol === "admin";
  // Agrupados por el día de la última visita, como un diario del viaje.
  const porDia = new Map();
  for (const l of estado.lugares) {
    const clave = l.ultima_visita ? fmtTituloDia.format(new Date(l.ultima_visita)) : "Sin fecha";
    if (!porDia.has(clave)) porDia.set(clave, []);
    porDia.get(clave).push(l);
  }
  const lista = [...porDia].map(([titulo, lugares]) => [
    h("h4", { class: "dia" }, titulo),
    h("ul", { class: "lista" }, lugares.map((l) => h("li", { class: "con-foto", onclick: () => abrirLugar(l.id) },
      l.portada ? h("img", { class: "miniatura", src: `/api/fotos/${l.portada}`, alt: "", loading: "lazy" }) : h("span", { class: "miniatura vacia" }),
      h("div", {},
        h("div", { class: "nombre" }, l.nombre || "Lugar sin nombre", l.oculto ? " (oculto)" : ""),
        h("div", { class: "meta" },
          [l.ciudad, l.ultima_visita && hora(l.ultima_visita), l.visitas > 1 && `${l.visitas} visitas`, l.puntaje && `★ ${l.puntaje}`, l.fotos && `${l.fotos} fotos`]
            .filter(Boolean).join(" · "))),
    ))),
  ]);
  return [
    admin ? h("div", { class: "fila" }, h("button", { class: "boton", onclick: empezarAMarcar }, "Marcar un lugar")) : null,
    estado.lugares.length ? lista.flat() : h("p", { class: "vacio" }, "Todavía no hay lugares. Se suman solos cuando se queda 10 minutos en un lugar."),
  ];
}

function empezarAMarcar() {
  estado.marcando = true;
  document.body.classList.add("modo-marcar");
  mostrar([
    h("p", {}, "Tocá el mapa donde está el lugar."),
    h("div", { class: "fila" },
      h("button", { class: "boton suave", onclick: usarUltimaUbicacion }, "Usar mi última ubicación"),
      h("button", { class: "boton suave", onclick: () => { dejarDeMarcar(); irA("lugares"); } }, "Cancelar")),
  ]);
}

function usarUltimaUbicacion() {
  const yo = estado.capas.yo;
  if (!yo) { alert("Todavía no hay ubicación"); return; }
  formularioLugarNuevo(yo.getLatLng());
}

function dejarDeMarcar() {
  estado.marcando = false;
  document.body.classList.remove("modo-marcar");
}

function formularioLugarNuevo(latlng) {
  dejarDeMarcar();
  const form = h("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      const { id } = await api("POST", "/api/lugares", { nombre: form.nombre.value, lat: latlng.lat, lng: latlng.lng });
      await cargarLugares();
      abrirLugar(id);
    },
  },
  h("input", { name: "nombre", placeholder: "Nombre del lugar", required: true, maxlength: "120", autofocus: true }),
  h("div", { class: "fila" }, h("button", { class: "boton" }, "Guardar"), h("button", { type: "button", class: "boton suave", onclick: () => irA("lugares") }, "Cancelar")));
  mostrar([h("p", {}, `Lugar en ${latlng.lat.toFixed(5)}, ${latlng.lng.toFixed(5)}`), form]);
  form.nombre.focus();
}

async function abrirLugar(id) {
  estado.elegido = id;
  dibujarLugares();
  const l = await api("GET", `/api/lugares/${id}`);
  estado.mapa.setView([l.lat, l.lng], Math.max(estado.mapa.getZoom(), 15));
  const admin = estado.yo.rol === "admin";
  const maps = `https://www.google.com/maps/search/?api=1&query=${l.lat},${l.lng}`;

  const titulo = h("h2", {}, l.nombre || "Lugar sin nombre");
  if (admin) {
    titulo.title = "Tocá para cambiar el nombre";
    titulo.style.cursor = "text";
    titulo.addEventListener("click", async () => {
      const nombre = prompt("Nombre del lugar", l.nombre || "");
      if (nombre && nombre.trim()) { await api("PATCH", `/api/lugares/${id}`, { nombre }); await cargarLugares(); abrirLugar(id); }
    });
  }

  mostrar(h("div", { class: "detalle" },
    h("button", { class: "volver", onclick: () => { estado.elegido = null; dibujarLugares(); irA("lugares"); } }, "← Lugares"),
    titulo,
    h("div", { class: "chico" }, [l.ciudad, h("a", { class: "link", href: maps, target: "_blank", rel: "noopener" }, "Abrir en Google Maps")].filter(Boolean).map((x, i) => (i ? [" · ", x] : x))),

    h("h3", {}, "Reseñas"),
    l.resenas.length ? l.resenas.map((r) => h("div", { class: "resena" },
      h("div", {}, h("span", { class: "estrellas" }, estrellas(r.puntaje)), " ", h("span", { class: "chico" }, dia(r.creada)),
        admin ? h("button", { class: "chico", onclick: async () => { if (confirm("¿Borrar esta reseña?")) { await api("DELETE", `/api/resenas/${r.id}`); abrirLugar(id); } } }, " · borrar") : null),
      r.texto ? h("p", {}, r.texto) : null))
      : h("p", { class: "vacio" }, "Sin reseñas todavía."),
    admin ? formularioResena(id) : null,

    h("h3", {}, "Fotos"),
    l.fotos.length ? h("div", { class: "fotos" }, l.fotos.map((f) => h("img", { src: `/api/fotos/${f.id}`, loading: "lazy", alt: "Foto", onclick: () => verFoto(f.id) })))
      : h("p", { class: "vacio" }, "Sin fotos todavía."),
    admin ? subidaDeFoto(id) : null,

    h("h3", {}, "Visitas"),
    h("ul", { class: "lista" }, l.visitas.map((v) => h("li", { style: "cursor:default" },
      h("div", {}, fecha(v.llegada)),
      h("div", { class: "meta" }, v.origen === "manual" ? "Marcado a mano" : `Estuvo ${duracion(v.llegada, v.salida)}`)))),

    admin ? h("div", { class: "fila" }, h("button", {
      class: "boton suave",
      onclick: async () => {
        await api("PATCH", `/api/lugares/${id}`, { oculto: !l.oculto });
        await cargarLugares();
        abrirLugar(id);
      },
    }, l.oculto ? "Volver a mostrar este lugar" : "Ocultar este lugar a los demás")) : null,
  ));
}

function formularioResena(id) {
  let puntaje = null;
  const botones = [1, 2, 3, 4, 5].map((n) => h("button", {
    type: "button", "aria-label": `${n} estrellas`,
    onclick: () => { puntaje = n; botones.forEach((b, i) => b.classList.toggle("on", i < n)); },
  }, "★"));
  const form = h("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      try {
        await api("POST", `/api/lugares/${id}/resenas`, { puntaje, texto: form.texto.value });
        await cargarLugares();
        abrirLugar(id);
      } catch (err) { alert(err.message); }
    },
  },
  h("div", { class: "elegir-estrellas" }, botones),
  h("textarea", { name: "texto", placeholder: "Qué te pareció", maxlength: "4000" }),
  h("div", { class: "fila" }, h("button", { class: "boton" }, "Guardar reseña")));
  return form;
}

function subidaDeFoto(id) {
  const entrada = h("input", { type: "file", accept: "image/*", multiple: true, hidden: true });
  const aviso = h("span", { class: "chico" });
  entrada.addEventListener("change", async () => {
    const archivos = [...entrada.files];
    for (const [i, archivo] of archivos.entries()) {
      aviso.textContent = `Subiendo ${i + 1} de ${archivos.length}…`;
      try {
        const datos = new FormData();
        datos.append("archivo", await achicar(archivo), "foto.jpg");
        await api("POST", `/api/lugares/${id}/fotos`, datos);
      } catch (err) { alert(`No se pudo subir ${archivo.name}: ${err.message}`); }
    }
    await cargarLugares();
    abrirLugar(id);
  });
  return h("div", { class: "fila" }, h("button", { class: "boton", onclick: () => entrada.click() }, "Subir fotos o tickets"), aviso, entrada);
}

// Pasa la foto a JPEG de 1600 px: pesa menos y le saca los datos EXIF (incluida la ubicación).
async function achicar(archivo, lado = 1600) {
  try {
    const img = await createImageBitmap(archivo, { imageOrientation: "from-image" });
    const escala = Math.min(1, lado / Math.max(img.width, img.height));
    const lienzo = document.createElement("canvas");
    lienzo.width = Math.round(img.width * escala);
    lienzo.height = Math.round(img.height * escala);
    lienzo.getContext("2d").drawImage(img, 0, 0, lienzo.width, lienzo.height);
    return await new Promise((ok) => lienzo.toBlob(ok, "image/jpeg", 0.82));
  } catch {
    return archivo;
  }
}

function verFoto(fotoId) {
  const visor = $("#visor");
  visor.querySelector("img").src = `/api/fotos/${fotoId}`;
  visor.hidden = false;
}
$("#visor").addEventListener("click", () => ($("#visor").hidden = true));

// ---------- ajustes (solo el dueño) ----------

async function vistaAjustes() {
  const [personas, ahora] = await Promise.all([api("GET", "/api/personas"), api("GET", "/api/ahora")]);
  const form = h("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      try { await api("POST", "/api/personas", { email: form.email.value }); irA("ajustes"); } catch (err) { alert(err.message); }
    },
  },
  h("input", { name: "email", type: "email", placeholder: "mail de Google de la persona", required: true }),
  h("div", { class: "fila" }, h("button", { class: "boton" }, "Darle acceso")));

  return h("div", { class: "detalle" },
    h("h3", {}, "Compartir ubicación"),
    h("p", {}, ahora.compartiendo ? "Los demás ven dónde estás." : "Pausado: nadie más ve dónde estás. Los lugares siguen visibles."),
    h("button", {
      class: "boton",
      onclick: async () => { await api("POST", "/api/compartir", { activo: !ahora.compartiendo }); await actualizarAhora(); irA("ajustes"); },
    }, ahora.compartiendo ? "Pausar" : "Volver a compartir"),

    h("h3", {}, "Próximo destino"),
    formularioProximo(),

    h("h3", {}, "Quién puede entrar"),
    h("ul", { class: "lista" }, personas.map((p) => h("li", { style: "cursor:default" },
      h("div", { class: "nombre" }, p.email),
      h("div", { class: "meta" }, p.rol === "admin" ? "Dueño" : h("button", {
        class: "link",
        onclick: async () => { if (confirm(`¿Sacarle el acceso a ${p.email}?`)) { await api("DELETE", `/api/personas/${encodeURIComponent(p.email)}`); irA("ajustes"); } },
      }, "Sacar acceso"))))),
    form,
    h("p", { class: "chico" }, "La persona entra con ese mail de Google. Si la sacás, pierde el acceso al instante."),
  );
}

function formularioProximo() {
  const form = h("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      await api("POST", "/api/proximo", { texto: form.texto.value });
      await actualizarAhora();
      irA("ajustes");
    },
  },
  h("input", { name: "texto", placeholder: "Ej.: Villa Carlos Paz, el martes", maxlength: "120", value: estado.proximo || "" }),
  h("div", { class: "fila" }, h("button", { class: "boton" }, "Guardar"), h("span", { class: "chico" }, "Vacío para no mostrar nada.")));
  return form;
}

// ---------- navegación ----------

function mostrar(nodos) {
  $("#contenido").replaceChildren(...[nodos].flat(Infinity).filter(Boolean));
  if (window.matchMedia("(max-width: 760px)").matches && $("#panel").classList.contains("chico")) $("#panel").classList.remove("chico");
}

async function irA(vista) {
  dejarDeMarcar();
  document.querySelectorAll("#pestanas [data-vista]").forEach((b) => b.classList.toggle("activa", b.dataset.vista === vista));
  if (vista === "ajustes") mostrar(await vistaAjustes());
  else mostrar(vistaLugares());
}

document.querySelectorAll("#pestanas [data-vista]").forEach((b) => b.addEventListener("click", () => irA(b.dataset.vista)));

$("#asa").addEventListener("click", () => {
  const panel = $("#panel");
  if (panel.classList.contains("chico")) panel.classList.remove("chico");
  else if (panel.classList.contains("grande")) { panel.classList.remove("grande"); panel.classList.add("chico"); }
  else panel.classList.add("grande");
});

async function entrar(yo) {
  estado.yo = yo;
  $("#login").hidden = true;
  $("#app").hidden = false;
  document.querySelectorAll("[data-admin]").forEach((el) => (el.hidden = yo.rol !== "admin"));
  if (!estado.mapa) crearMapa();
  estado.mapa.invalidateSize();
  await Promise.all([actualizarAhora(), cargarLugares()]);
  if (!centrado && estado.lugares.length) estado.mapa.setView([estado.lugares[0].lat, estado.lugares[0].lng], 13);
  irA("lugares");
  setInterval(() => { if (!document.hidden) actualizarAhora().catch(() => {}); }, CADA_MS);
  setInterval(() => { if (!document.hidden) cargarLugares().catch(() => {}); }, CADA_MS * 4);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) actualizarAhora().catch(() => {}); });
}

arrancar();
