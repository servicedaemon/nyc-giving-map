// The page's pure logic: which listings show, and how dates and cards read.
// Times in the data are New York wall-clock strings ("2026-12-09T10:00"). A "day" here is a
// Date at UTC midnight of a New York calendar day, so day arithmetic never meets a time zone.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const DAY_MS = 86400000;
const LINK_TEXT = { volunteer: "Details and sign-up →", fundraisers: "Tickets and details →", donate: "Drive details →" };

export const dayOf = (wall) => new Date(`${wall.slice(0, 10)}T00:00:00Z`);
export const addDays = (day, n) => new Date(day.getTime() + n * DAY_MS);
const sameDay = (a, b) => a.getTime() === b.getTime();

/** Today in New York, as a day. */
export function todayNY(now = new Date()) {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
  return dayOf(parts);
}

const endDay = (o) => dayOf(o.end ?? o.start);

/** Does the listing show for this tab, these filters and these days? Groups (no dates) ignore the days. */
export function visible(listing, state) {
  if (listing.tab !== state.tab) return false;
  if (!listing.filters.some((f) => state.filters.has(f))) return false;
  if (!listing.occurrences) return true;
  return listing.occurrences.some((o) => dayOf(o.start) <= state.to && endDay(o) >= state.from);
}

const md = (day) => `${MONTHS[day.getUTCMonth()]} ${day.getUTCDate()}`;
const wmd = (day) => `${WEEKDAYS[day.getUTCDay()]}, ${md(day)}`;

export function rangeLabel(from, to, today) {
  if (sameDay(from, today) && sameDay(to, today)) return "Today";
  if (sameDay(from, today) && sameDay(to, addDays(today, 6))) return "Next 7 days";
  if (sameDay(from, today) && sameDay(to, addDays(today, 13))) return "Next two weeks";
  if (sameDay(from, today) && sameDay(to, addDays(today, 27))) return "Next four weeks";
  const dow = today.getUTCDay();
  const saturday = dow === 0 ? addDays(today, -1) : addDays(today, 6 - dow);
  const sunday = addDays(saturday, 1);
  if (sameDay(to, sunday) && (sameDay(from, saturday) || (dow === 0 && sameDay(from, today)))) return "This weekend";
  return sameDay(from, to) ? md(from) : `${md(from)} – ${md(to)}`;
}

function clock(wall) {
  const h = Number(wall.slice(11, 13));
  const m = wall.slice(14, 16);
  const hour = h % 12 === 0 ? 12 : h % 12;
  return { text: m === "00" ? `${hour}` : `${hour}:${m}`, half: h < 12 ? "AM" : "PM" };
}

// An evening that runs past midnight ("6:45 PM – 2 AM") is one night, not two days.
const NIGHT_ENDS_BEFORE = 6;
function oneNight(o) {
  if (!o.end) return true;
  const start = dayOf(o.start), end = dayOf(o.end);
  return sameDay(start, end) || (sameDay(addDays(start, 1), end) && Number(o.end.slice(11, 13)) < NIGHT_ENDS_BEFORE);
}

function timeRange(o) {
  const noTime = o.start.slice(11, 16) === "00:00" && !o.end;
  if (noTime) return null;
  const a = clock(o.start);
  if (!o.end || !oneNight(o)) return `${a.text} ${a.half}`;
  const b = clock(o.end);
  return a.half === b.half ? `${a.text} – ${b.text} ${b.half}` : `${a.text} ${a.half} – ${b.text} ${b.half}`;
}

/** When the listing next happens, in plain words. */
export function whenLabel(listing, today) {
  const upcoming = listing.occurrences.filter((o) => endDay(o) >= today);
  const next = upcoming[0] ?? listing.occurrences[listing.occurrences.length - 1];
  const time = timeRange(next);
  if (listing.every) return [listing.every, time].filter(Boolean).join(" · ");
  const start = dayOf(next.start);
  if (!oneNight(next)) {
    const end = dayOf(next.end);
    return start < today || sameDay(start, today) ? `Through ${wmd(end)}` : `${wmd(start)} – ${wmd(end)}`;
  }
  const more = upcoming.length - 1;
  return [wmd(start), time, more > 0 ? `and ${more} more date${more > 1 ? "s" : ""}` : null].filter(Boolean).join(" · ");
}

// Pins at the very same spot (one church's several programs) sit on a small ring around it, so each can be clicked.
const PIN_GAP = 16; // pixels between neighbors on the ring: a pin and its white edge

/** Pixel offsets, by id, for pins that share a spot; a pin alone gets none. */
export function spreadPins(items) {
  const at = new Map();
  for (const item of items) {
    const key = `${item.lat},${item.lon}`;
    at.set(key, [...(at.get(key) ?? []), item]);
  }
  const offsets = new Map();
  for (const same of at.values()) {
    if (same.length < 2) continue;
    const radius = PIN_GAP / (2 * Math.sin(Math.PI / same.length));
    same.forEach((item, i) => {
      const angle = (2 * Math.PI * i) / same.length - Math.PI / 2;
      offsets.set(item.id, [Math.round(radius * Math.cos(angle)), Math.round(radius * Math.sin(angle))]);
    });
  }
  return offsets;
}

/** A card's offset for each side it can open on, `gap` pixels off its pin, when the pin is moved by [dx, dy]. */
export function popupOffset(gap, [dx, dy]) {
  const c = Math.round(gap / Math.SQRT2);
  const sides = { center: [0, 0], top: [0, gap], "top-left": [c, c], "top-right": [-c, c], bottom: [0, -gap],
    "bottom-left": [c, -c], "bottom-right": [-c, -c], left: [gap, 0], right: [-gap, 0] };
  return Object.fromEntries(Object.entries(sides).map(([side, [x, y]]) => [side, [x + dx, y + dy]]));
}

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ESCAPES[c]);
const safeLink = (url) => (/^https?:\/\//i.test(url ?? "") ? esc(url) : null);

export function filterInfo(taxonomy, tab, key) {
  return taxonomy.filters[tab].find((f) => f.key === key);
}

// What the page says when something is sent, or doesn't load. Ava approves this copy (no em dashes).
export const LOAD_ERROR = "The listings didn't load. Please try again in a little while.";
export const REPORTED = "Thanks. It's off the map until someone checks it.";
export const ENTRY_SENT = "Thanks. If it checks out, it goes on the map with the next update.";
export const NOT_SENT = "That didn't go through. Please try again later.";

/** The card shown when a pin is tapped. Every value from the data is escaped. */
export function cardHTML(listing, taxonomy, today = todayNY()) {
  const kinds = listing.filters.map((k) => filterInfo(taxonomy, listing.tab, k)).filter(Boolean);
  const kind = `<div class="k" style="--kc:${esc(kinds[0]?.day_color ?? "#888")}">${kinds.map((f) => esc(f.label)).join(" · ")}</div>`;
  const place = listing.precision === "neighborhood" ? `${listing.neighborhood} (neighborhood only)` : listing.neighborhood || listing.where;
  const href = safeLink(listing.link);
  const parts = [`<div class="card">`, kind, `<h3>${esc(listing.title)}</h3>`];
  if (!listing.occurrences) {
    if (listing.hours) parts.push(`<div class="w">${esc(listing.hours)}</div>`);
    parts.push(`<div class="m">${esc([listing.where, listing.neighborhood].filter(Boolean).join(" · "))}</div>`);
    if (listing.takes) parts.push(`<p>${esc(listing.takes)}</p>`);
    if (listing.neighborhood_group === true) parts.push(`<p class="note">Neighborhood group, not a registered charity</p>`);
    if (href) parts.push(`<a href="${href}" data-out="${esc(listing.id)}" target="_blank" rel="noopener">Their wish list →</a>`);
  } else {
    parts.push(`<div class="w">${esc(whenLabel(listing, today))}</div>`);
    parts.push(`<div class="m">${esc([listing.group, place].filter(Boolean).join(" · "))}</div>`);
    const text = [listing.what_helps, listing.who].filter(Boolean).join(" ");
    if (text) parts.push(`<p>${esc(text)}</p>`);
    if (href) parts.push(`<a href="${href}" data-out="${esc(listing.id)}" target="_blank" rel="noopener">${LINK_TEXT[listing.tab] ?? "Details →"}</a>`);
  }
  parts.push(`<button class="report" type="button" data-id="${esc(listing.id)}">Report a problem</button>`);
  parts.push(`</div>`);
  return parts.join("");
}

/** First tap shows only that kind; tapping the only one brings all back; otherwise it toggles. */
export function togglePick(selected, key, all) {
  if (selected.size === all.length) return new Set([key]);
  if (selected.size === 1 && selected.has(key)) return new Set(all);
  const next = new Set(selected);
  if (next.has(key)) next.delete(key);
  else next.add(key);
  return next.size ? next : new Set(all);
}

/** A New York day as the counts write it, "YYYY-MM-DD" (also the key of each day's totals on the server). */
export const isDay = (value) => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value);

/** Counting (Ava, 2026-12-08). The browser keeps only `kept`, the last New York day it was counted ("YYYY-MM-DD"),
 * so a visitor is counted as new once a day ("day") and once a month ("month"), with no cookie and no id.
 * Anything kept that isn't a day counts as never seen. -> {first: "month" | "day" | null, seen: today} */
export function firsts(kept, today) {
  const last = isDay(kept) ? kept : null;
  const first = last === today ? null : last?.slice(0, 7) === today.slice(0, 7) ? "day" : "month";
  return { first, seen: today };
}
