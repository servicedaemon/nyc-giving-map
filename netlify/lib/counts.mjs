// The map's own visitor counts (Ava, 2026-12-08). Visitors' browsers send three kinds of hit to /api/hit:
//   {kind: "visit", first?}      the map was opened
//   {kind: "open", id, first?}   a pin's card was opened
//   {kind: "out", id}            a card's link was followed, out to the listing's own page
// `first` is "day" or "month" when it is that browser's first visit (or first card) of the New York day or
// month (site/logic.js firsts), so people are counted with no cookie, id or address. Nothing about a visitor is
// stored: the "counts" store keeps one record per New York day, of totals, and per listing its title and two counts.
import { isDay } from "../../site/logic.js";
import { findListing } from "./hide.mjs";

const FIRSTS = new Set([undefined, "day", "month"]);
const TRIES = 5;

export const emptyDay = () => ({
  visits: 0, people: 0, peopleNewThisMonth: 0, opened: 0, openers: 0, openersNewThisMonth: 0, out: 0, listings: {},
});

// -> {kind: "visit", first} | {kind: "open" | "out", id, title, first} | null when it isn't a hit, or names
// nothing on the map (so the store only ever holds the map's own listings).
export function parseHit(body, doc) {
  if (typeof body !== "object" || body === null || !FIRSTS.has(body.first)) return null;
  const first = body.first ?? null;
  if (body.kind === "visit") return { kind: "visit", first };
  if ((body.kind !== "open" && body.kind !== "out") || typeof body.id !== "string") return null;
  const found = findListing(doc, body.id);
  if (!found) return null;
  return { kind: body.kind, id: body.id, title: found.title, first: body.kind === "open" ? first : null };
}

// The day's totals with one hit added. A record written before a field existed counts that field from 0.
export function addHit(day, hit) {
  const next = { ...emptyDay(), ...day, listings: { ...day.listings } };
  const counted = (people, newThisMonth) => {
    if (hit.first) next[people] += 1;
    if (hit.first === "month") next[newThisMonth] += 1;
  };
  if (hit.kind === "visit") {
    next.visits += 1;
    counted("people", "peopleNewThisMonth");
    return next;
  }
  const listing = { opened: 0, out: 0, ...next.listings[hit.id], title: hit.title };
  if (hit.kind === "open") {
    next.opened += 1;
    listing.opened += 1;
    counted("openers", "openersNewThisMonth");
  } else {
    next.out += 1;
    listing.out += 1;
  }
  next.listings[hit.id] = listing;
  return next;
}

// Adds a hit to the day stored under `key`. Blobs has no increment, so this reads the day and writes it back only
// if nobody wrote in between (by its etag), and tries again if someone did. -> false when it never got a turn:
// that hit goes uncounted.
export async function bump(store, key, hit) {
  for (let i = 0; i < TRIES; i++) {
    const found = await store.getWithMetadata(key, { type: "json" });
    const next = addHit(found?.data ?? emptyDay(), hit);
    const written = found
      ? found.etag && (await store.setJSON(key, next, { onlyIfMatch: found.etag }))
      : await store.setJSON(key, next, { onlyIfNew: true });
    if (written?.modified) return true;
  }
  return false;
}

// Each day's totals from `since` ("YYYY-MM-DD") on, as {day: totals}, oldest first.
export async function readSince(store, since) {
  const { blobs } = await store.list();
  const keys = blobs.map((b) => b.key).filter((key) => isDay(key) && key >= since).sort();
  const days = await Promise.all(keys.map((key) => store.get(key, { type: "json" })));
  return Object.fromEntries(keys.map((key, i) => [key, days[i]]).filter(([, day]) => day !== null));
}
