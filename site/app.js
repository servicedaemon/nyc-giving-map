// NYC Giving Map: wires the data, the menu and the map together. The rules live in logic.js.
import * as maplibregl from "./vendor/maplibre-gl.mjs";
import { addDays, cardHTML, ENTRY_SENT, esc, firsts, fitShift, largerLabels, LOAD_ERROR, NOT_SENT, PIN, popupOffset, rangeLabel, REPORTED, spreadPins, startBounds, todayNY, togglePick, visible, whenLabel } from "./logic.js";
import { REASONS } from "./reasons.js";

const DAYS = 28; // the slider reaches four weeks
const LABEL_SCALE = 1.2; // the basemap's street and place names read small next to Google Maps' (Jaan, 2026-12-09)
const CARD_GAP = PIN / 2 + 7; // pixels from a pin's center to its card: half the dot, its 2 px edge, then 5
const THANKS_MS = 2200; // how long a reported card says thanks before it closes
const ROOT = new URL(".", location.href).href;
const app = document.getElementById("app");
app.style.setProperty("--pin", `${PIN}px`);

// The listings come from the site's function, which answers 503 until the first day is published. On any
// failure the map still draws, with no pins and LOAD_ERROR over it.
async function getJSON(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}
function loadError() {
  const el = app.querySelector(".load-error");
  el.textContent = LOAD_ERROR;
  el.hidden = false;
}
const taxonomy = await getJSON("data/taxonomy.json").catch((error) => {
  loadError();
  throw error; // nothing can be drawn without the kinds
});
const data = await getJSON("data/listings.json").catch(() => {
  loadError();
  return { listings: [], groups: [] };
});
const items = [...data.listings, ...data.groups];
const today = todayNY();
const filtersOf = (tab) => taxonomy.filters[tab];

// --- counting (Ava, 2026-12-08): a visit, a card opened and a click out, each sent to the map's own server
// (netlify/lib/counts.mjs). The browser keeps only the last day it was counted, under each key. Automated browsers
// aren't counted, and neither is a browser that once opened the map with ?dontcountme (Ava's own).
const notCounted = (() => {
  const asked = new URLSearchParams(location.search).has("dontcountme");
  try {
    if (asked) localStorage.setItem("gm-dont-count", "yes");
    return asked || navigator.webdriver || localStorage.getItem("gm-dont-count") === "yes";
  } catch {
    return asked || navigator.webdriver;
  }
})();
function firstOf(key) {
  try {
    const { first, seen } = firsts(localStorage.getItem(key), today.toISOString().slice(0, 10));
    localStorage.setItem(key, seen);
    return first ?? undefined;
  } catch {
    return undefined; // storage blocked: never counted as new, rather than new on every visit
  }
}
function count(hit) {
  if (!notCounted) navigator.sendBeacon?.("api/hit", JSON.stringify(hit));
}
// A followed listing link (a card's, or the screen reader list's). -> the link, or null.
function countOut(ev) {
  const out = ev.target.closest("[data-out]");
  if (out) count({ kind: "out", id: out.dataset.out });
  return out;
}
const state = {
  tab: taxonomy.tabs[0].key,
  mode: "day",
  from: 0,
  to: 6, // opens on the next seven days
  picked: Object.fromEntries(taxonomy.tabs.map((t) => [t.key, new Set(filtersOf(t.key).map((f) => f.key))])),
};
const current = () => ({ tab: state.tab, filters: state.picked[state.tab], from: addDays(today, state.from), to: addDays(today, state.to) });

// --- the map, on self-hosted tiles, fonts and sprites
const protocol = new pmtiles.Protocol();
maplibregl.addProtocol("pmtiles", protocol.tile);
const ATTRIBUTION = '<a href="https://protomaps.com">Protomaps</a> © <a href="https://openstreetmap.org/copyright">OpenStreetMap</a>';

function style(mode) {
  const flavor = mode === "day" ? "light" : "dark";
  return {
    version: 8,
    glyphs: `${ROOT}vendor/assets/fonts/{fontstack}/{range}.pbf`,
    sprite: `${ROOT}vendor/assets/sprites/v4/${flavor}`,
    sources: { protomaps: { type: "vector", url: `pmtiles://${ROOT}tiles/nyc.pmtiles`, attribution: ATTRIBUTION } },
    layers: largerLabels(basemaps.layers("protomaps", basemaps.namedFlavor(flavor), { lang: "en" }), LABEL_SCALE),
  };
}

// Night: the dark map recolored to artofservice.nyc's forest night.
function nightColors(map) {
  for (const layer of map.getStyle().layers) {
    const id = layer.id;
    try {
      if (layer.type === "background") map.setPaintProperty(id, "background-color", "#1c221a");
      else if (layer.type === "fill") map.setPaintProperty(id, "fill-color", /water/.test(id) ? "#050707" : /park|landcover|wood|grass|green|landuse|scrub/.test(id) ? "#1f3224" : /building/.test(id) ? "#22281f" : "#1c221a");
      else if (layer.type === "line") map.setPaintProperty(id, "line-color", /water|river/.test(id) ? "#050707" : /boundar/.test(id) ? "#4a4d42" : /highway|major/.test(id) ? "#4d5642" : "#323b2c");
      else if (layer.type === "symbol" && layer.layout?.["text-field"]) {
        map.setPaintProperty(id, "text-color", "#aaa59a");
        map.setPaintProperty(id, "text-halo-color", "#0a0c0a");
      }
    } catch {
      // a layer without that paint property keeps its own color
    }
  }
}

const map = new maplibregl.Map({ container: "map", style: style("day"), center: [-73.94, 40.73], zoom: 10.1, attributionControl: { compact: true } });
// The thank-you to Jaan (Ava, 2026-12-08), added before the zoom buttons so it sits just above the attribution.
const thanks = document.getElementById("thanks");
map.addControl({ onAdd: () => { thanks.hidden = false; return thanks; }, onRemove: () => thanks.remove() }, "bottom-right");
map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
const NYC = [[-74.2, 40.53], [-73.76, 40.91]]; // the five boroughs: where the map opens when no pins show
let framed = false;
map.on("style.load", () => {
  if (state.mode === "night") nightColors(map);
  if (!framed) {
    framed = true;
    const first = items.filter((item) => visible(item, current())).map((item) => [item.lon, item.lat]);
    // Room at the bottom for the credits and attribution, on the right for the zoom buttons, on top for the phone's credit.
    map.fitBounds(startBounds(first, NYC), { padding: { top: 48, bottom: 80, left: 36, right: 56 }, maxZoom: 13, duration: 0 });
  }
});

// --- pins: one button per listing, with its card
const markers = items.map((item) => {
  const f = filtersOf(item.tab).find((x) => x.key === item.filters[0]);
  const el = document.createElement("button");
  el.type = "button";
  el.className = "pin";
  el.innerHTML = '<span class="dot"></span>'; // MapLibre moves the button; only the dot may scale or ease
  el.style.setProperty("--cd", f.day_color);
  el.style.setProperty("--cn", f.night_color);
  el.setAttribute("aria-label", item.occurrences ? `${item.title}, ${whenLabel(item, today)}` : `${item.title}, ${item.hours ?? "year-round"}`);
  // MapLibre's own focus on open would scroll the map's frame to reach a link below its edge, so keepInView would
  // measure a shifted card and MapLibre would then scroll the frame back. The card takes focus here instead, once
  // it fits, without scrolling.
  const popup = new maplibregl.Popup({ offset: CARD_GAP, maxWidth: "290px", closeButton: false, focusAfterOpen: false })
    .setHTML(cardHTML(item, taxonomy, today));
  popup.on("open", () => {
    const card = popup.getElement();
    keepInView(card);
    card.querySelector("a[href], button:not([disabled])")?.focus({ preventScroll: true });
    count({ kind: "open", id: item.id, first: firstOf("gm-opened") });
  });
  const marker = new maplibregl.Marker({ element: el }).setLngLat([item.lon, item.lat]).setPopup(popup).addTo(map);
  return { item, el, marker };
});

// A card that runs past the map's edge moves the map until it fits, below the credit when the credit sits at the
// top. Long cards run off the bottom; on a phone, MapLibre opens a card beside a pin right of center, off the left.
function keepInView(card) {
  const frame = map.getContainer().getBoundingClientRect();
  const credit = app.querySelector(".credit").getBoundingClientRect();
  const top = (credit.top < frame.top + 50 ? credit.bottom : frame.top) + 8;
  const [dx, dy] = fitShift(card.getBoundingClientRect(), { left: frame.left + 8, top, right: frame.right - 8, bottom: frame.bottom - 8 });
  if (dx || dy) map.panBy([dx, dy], { duration: 200 });
}

// --- the menu
function render() {
  app.querySelector(".tabs").innerHTML = taxonomy.tabs
    .map((t) => `<button class="tab" data-tab="${esc(t.key)}" aria-pressed="${t.key === state.tab}" style="--tc:${esc(t.color)}">${esc(t.label)}</button>`)
    .join("");
  const on = state.picked[state.tab];
  app.querySelector(".filters").innerHTML = filtersOf(state.tab)
    .map((f) => `<button class="f" data-filter="${esc(f.key)}" aria-pressed="${on.has(f.key)}" data-tip="${esc(f.covers)}"><span class="dot" style="--c:${esc(state.mode === "day" ? f.day_color : f.night_color)}"></span>${esc(f.label)}</button>`)
    .join("");
  refresh();
}

function refresh() {
  const s = current();
  const shown = [];
  for (const { item, el, marker } of markers) {
    const v = visible(item, s);
    el.hidden = !v;
    if (!v && marker.getPopup().isOpen()) marker.togglePopup();
    if (v) shown.push(item);
  }
  const offsets = spreadPins(shown);
  for (const { item, marker } of markers) {
    const o = offsets.get(item.id) ?? [0, 0];
    marker.setOffset(o);
    marker.getPopup().setOffset(popupOffset(CARD_GAP, o));
  }
  app.querySelector(".when").textContent = rangeLabel(s.from, s.to, today);
  app.querySelector(".list").innerHTML = shown
    .map((i) => `<li><a ${/^https?:/i.test(i.link) ? `href="${esc(i.link)}" data-out="${esc(i.id)}"` : 'href="#"'}>${esc(i.title)}</a>, ${esc(i.occurrences ? whenLabel(i, today) : i.hours ?? "")}, ${esc(i.neighborhood ?? i.where ?? "")}</li>`)
    .join("");
  sync();
}

app.addEventListener("click", (ev) => {
  if (countOut(ev)) return; // the link still opens
  const tab = ev.target.closest("[data-tab]");
  if (tab) {
    state.tab = tab.dataset.tab;
    return render();
  }
  const report = ev.target.closest(".report");
  if (report) return askWhy(report);
  const why = ev.target.closest("[data-reason]");
  if (why) return sendReport(why);
  if (ev.target.closest(".add")) return toggleEntry();
  const f = ev.target.closest("[data-filter]");
  if (f) {
    state.picked[state.tab] = togglePick(state.picked[state.tab], f.dataset.filter, filtersOf(state.tab).map((x) => x.key));
    return render();
  }
  const mode = ev.target.closest("[data-mode]");
  if (mode && mode.dataset.mode !== state.mode) {
    state.mode = mode.dataset.mode;
    app.querySelectorAll("[data-mode]").forEach((b) => b.setAttribute("aria-pressed", String(b === mode)));
    app.classList.toggle("day", state.mode === "day");
    app.classList.toggle("night", state.mode === "night");
    map.setStyle(style(state.mode), { diff: false });
    render();
  }
});

// --- the hairline slider with two beads
const range = app.querySelector(".range");
range.innerHTML = `<div class="track"></div><div class="fill"></div><input type="range" min="0" max="${DAYS - 1}" aria-label="First day"><input type="range" min="0" max="${DAYS - 1}" aria-label="Last day">`;
const [a, b] = range.querySelectorAll("input");
const fill = range.querySelector(".fill");
function sync() {
  a.value = state.from;
  b.value = state.to;
  const w = (range.clientWidth || 1) - 11;
  fill.style.left = `${5.5 + (w * state.from) / (DAYS - 1)}px`;
  fill.style.width = `${(w * (state.to - state.from)) / (DAYS - 1)}px`;
}
function slide(moved) {
  let x = +a.value;
  let y = +b.value;
  if (x > y) moved === a ? (y = x) : (x = y);
  state.from = x;
  state.to = y;
  refresh();
}
a.oninput = () => slide(a);
b.oninput = () => slide(b);
new ResizeObserver(sync).observe(range);

render();

// --- Report a problem: the card asks why, the site hides the listing, and it leaves this map too
function askWhy(button) {
  const card = button.closest(".maplibregl-popup");
  const id = esc(button.dataset.id);
  const choices = REASONS.map((r) => `<button type="button" data-reason="${esc(r.key)}" data-id="${id}">${esc(r.label)}</button>`);
  button.outerHTML = `<div class="why"><span>What's wrong?</span>${choices.join("")}</div>`;
  keepInView(card);
}

async function sendReport(choice) {
  const box = choice.closest(".why");
  box.querySelectorAll("button").forEach((b) => (b.disabled = true));
  const { id, reason } = choice.dataset;
  const sent = await fetch("api/report", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id, reason }) })
    .then((r) => r.ok, () => false);
  box.outerHTML = `<p class="said" role="status">${esc(sent ? REPORTED : NOT_SENT)}</p>`;
  if (!sent) return;
  const m = markers.find((x) => x.item.id === id);
  if (!m) return;
  const popup = m.marker.getPopup();
  popup.once("close", () => drop(m));
  setTimeout(() => popup.remove(), THANKS_MS);
}

function drop(m) {
  const at = markers.indexOf(m);
  if (at < 0) return;
  markers.splice(at, 1);
  items.splice(items.indexOf(m.item), 1);
  m.marker.remove();
  refresh();
}

// --- Add an entry: a link and one optional line, sent to the site's form
const entry = document.getElementById("entry");
const addButton = app.querySelector(".add");
function toggleEntry(open = entry.hidden) {
  entry.hidden = !open;
  addButton.setAttribute("aria-expanded", String(open));
  if (open) {
    entry.querySelector(".said").textContent = "";
    entry.querySelector("[name=link]").focus();
  }
}
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && !entry.hidden) {
    toggleEntry(false);
    addButton.focus();
  }
});
entry.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const send = entry.querySelector(".send");
  send.disabled = true;
  const body = new URLSearchParams({ "form-name": "entry", ...Object.fromEntries(new FormData(entry)) });
  const sent = await fetch(location.pathname, { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: body.toString() })
    .then((r) => r.ok, () => false);
  send.disabled = false;
  entry.querySelector(".said").textContent = sent ? ENTRY_SENT : NOT_SENT;
  if (sent) entry.reset();
});

app.addEventListener("auxclick", (ev) => ev.button === 1 && countOut(ev)); // a middle click opens a link without a click
count({ kind: "visit", first: firstOf("gm-counted") });
