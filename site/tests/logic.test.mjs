import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { cardHTML, firsts, fitShift, isDay, PIN, popupOffset, rangeLabel, spreadPins, startBounds, togglePick, visible, whenLabel } from "../logic.js";

const TAX = JSON.parse(readFileSync(new URL("../data/taxonomy.json", import.meta.url), "utf8"));
const D = (iso) => new Date(`${iso.slice(0, 10)}T00:00:00Z`); // a New York calendar day
const L = (o = {}) => ({
  id: "x", tab: "volunteer", filters: ["feed_people"], title: "Pantry shift", group: "A pantry",
  lat: 40.7, lon: -73.9, precision: "address", neighborhood: "Fort Greene", where: "332 Myrtle Ave",
  every: null, occurrences: [{ start: "2026-12-09T10:00", end: "2026-12-09T13:00" }],
  what_helps: "Pack food.", who: "Anyone.", link: "https://a.org/x", source: "calendars", last_seen: "2026-12-08",
  ...o,
});
const G = (o = {}) => ({
  id: "g", tab: "donate", filters: ["food"], title: "A fridge", where: "1 Main St", neighborhood: "Bushwick",
  lat: 40.69, lon: -73.92, hours: "Open all day", takes: "Fresh food.", link: "https://fridge.org", registered: null,
  checked: "2026-12-08", ...o,
});
const S = (o = {}) => {
  const tab = o.tab ?? "volunteer";
  return { tab, filters: new Set(TAX.filters[tab].map((f) => f.key)), ...o, from: D(o.from ?? "2026-12-08"), to: D(o.to ?? "2026-12-14") };
};

test("an ongoing drive counts in today's range", () => {
  const drive = L({ tab: "donate", filters: ["clothes"], occurrences: [{ start: "2026-12-05T08:00", end: "2026-12-10T16:00" }] });
  assert.ok(visible(drive, S({ tab: "donate", from: "2026-12-08", to: "2026-12-08" })));
  assert.ok(!visible(drive, S({ tab: "donate", from: "2026-12-11", to: "2026-12-14" })));
  assert.match(cardHTML(drive, TAX, D("2026-12-08")), /Drive details →/);
});
test("donate tab ignores dates", () => assert.ok(visible(G(), S({ tab: "donate", from: "2027-01-01", to: "2027-01-01" }))));
test("a listing outside the range, tab or filters is hidden", () => {
  assert.ok(!visible(L(), S({ from: "2026-12-10", to: "2026-12-14" })));
  assert.ok(!visible(L(), S({ tab: "fundraisers" })));
  assert.ok(!visible(L(), S({ filters: new Set(["organize"]) })));
});
test("midnight with no end shows the date only", () =>
  assert.equal(whenLabel(L({ occurrences: [{ start: "2026-12-12T00:00", end: null }] }), D("2026-12-08")), "Sat, Dec 12"));
test("a start and end on one day show both times", () =>
  assert.equal(whenLabel(L(), D("2026-12-08")), "Wed, Dec 9 · 10 AM – 1 PM"));
test("a drive running past today shows when it ends", () =>
  assert.equal(whenLabel(L({ occurrences: [{ start: "2026-12-05T08:00", end: "2026-12-10T16:00" }] }), D("2026-12-08")), "Through Thu, Dec 10"));
test("an evening that runs past midnight is one night, not two days", () =>
  assert.equal(whenLabel(L({ occurrences: [{ start: "2026-12-10T18:45", end: "2026-12-11T02:00" }] }), D("2026-12-08")), "Thu, Dec 10 · 6:45 PM – 2 AM"));
test("standing shifts say how often", () =>
  assert.equal(whenLabel(L({ every: "Every Sunday", occurrences: [{ start: "2026-12-13T09:00", end: "2026-12-13T17:00" }, { start: "2026-12-20T09:00", end: "2026-12-20T17:00" }] }), D("2026-12-08")), "Every Sunday · 9 AM – 5 PM"));
test("text from sources is escaped", () => {
  const html = cardHTML(L({ title: '<img src=x onerror=alert(1)>' }), TAX);
  assert.ok(!html.includes("<img") && html.includes("&lt;img"));
});
test("only web links are linked", () => {
  assert.ok(!cardHTML(L({ link: "javascript:alert(1)" }), TAX).includes("javascript:"));
  assert.ok(cardHTML(L(), TAX).includes('href="https://a.org/x"'));
});
test("only a group the curator marked says it is not a registered charity", () => {
  // A missing EIN or charity record is not a fact about the group (final review C1).
  assert.ok(!cardHTML(G(), TAX).includes("not a registered charity"));
  assert.ok(!cardHTML(G({ registered: false }), TAX).includes("not a registered charity"));
  assert.ok(cardHTML(G({ neighborhood_group: true }), TAX).includes("Neighborhood group, not a registered charity"));
});
test("a neighborhood-only place says so", () =>
  assert.ok(cardHTML(L({ precision: "neighborhood", neighborhood: "Bushwick", where: null }), TAX).includes("Bushwick (neighborhood only)")));
test("tapping a filter when all are on keeps only it; tapping it again restores all", () => {
  const all = ["a", "b", "c"];
  assert.deepEqual([...togglePick(new Set(all), "b", all)], ["b"]);
  assert.deepEqual([...togglePick(new Set(["b"]), "b", all)].sort(), all);
  assert.deepEqual([...togglePick(new Set(["b"]), "c", all)].sort(), ["b", "c"]);
});
test("repeated shifts show their next date and a count", () =>
  assert.match(whenLabel(L({ occurrences: [{ start: "2026-12-10T13:00" }, { start: "2026-12-12T16:00" }] }), D("2026-12-08")), /^Thu, Dec 10 · 1 PM · and 1 more date$/));
test("range labels", () => {
  const today = D("2026-12-08"); // a Tuesday
  assert.equal(rangeLabel(D("2026-12-08"), D("2026-12-08"), today), "Today");
  assert.equal(rangeLabel(D("2026-12-08"), D("2026-12-14"), today), "Next 7 days");
  assert.equal(rangeLabel(D("2026-12-08"), D("2026-12-21"), today), "Next two weeks");
  assert.equal(rangeLabel(D("2026-12-12"), D("2026-12-13"), today), "This weekend");
  assert.equal(rangeLabel(D("2026-12-09"), D("2026-12-14"), today), "Dec 9 – Dec 14");
});

test("pins at the very same spot sit apart on a ring, and a pin alone stays put", () => {
  const at = (id, lat, lon) => ({ id, lat, lon });
  const offsets = spreadPins([at("a", 40.7, -73.9), at("b", 40.7, -73.9), at("c", 40.7, -73.9), at("d", 40.8, -73.9)]);
  assert.equal(offsets.has("d"), false);
  const [a, b, c] = ["a", "b", "c"].map((id) => offsets.get(id));
  const width = PIN + 2 * 2; // a dot and its 2 px edge on each side
  for (const [p, q] of [[a, b], [a, c], [b, c]]) assert.ok(Math.hypot(p[0] - q[0], p[1] - q[1]) >= width);
});

test("pins a meter apart share one ring too, and a pin down the block stays put", () => {
  // Rodeph Sholom's two programs and a WSCAH listing 0.7 m away, which covered each other at every zoom (2026-12-21).
  const at = (id, lat, lon) => ({ id, lat, lon });
  const offsets = spreadPins([at("a", 40.783906, -73.971502), at("b", 40.783906, -73.971502), at("c", 40.7839, -73.9715),
    at("d", 40.7843, -73.9715)]); // d is 44 m north
  assert.equal(offsets.has("d"), false);
  const [a, b, c] = ["a", "b", "c"].map((id) => offsets.get(id));
  assert.ok(a && b && c, "all three near pins are spread");
  const width = PIN + 2 * 2;
  for (const [p, q] of [[a, b], [a, c], [b, c]]) assert.ok(Math.hypot(p[0] - q[0], p[1] - q[1]) >= width);
});

test("a card that runs off the map moves back inside, keeping its top-left edge when it can't all fit", () => {
  const room = { left: 15, top: 50, right: 360, bottom: 800 };
  assert.deepEqual(fitShift({ left: 20, top: 60, right: 300, bottom: 400 }, room), [0, 0]);
  assert.deepEqual(fitShift({ left: -70, top: 297, right: 220, bottom: 610 }, room), [-85, 0]); // a phone, pin right of center
  assert.deepEqual(fitShift({ left: 100, top: 300, right: 390, bottom: 900 }, room), [30, 100]);
  assert.deepEqual(fitShift({ left: 0, top: 0, right: 400, bottom: 1000 }, room), [-15, -50]);
});

test("a moved pin's card opens over that pin", () => {
  const o = popupOffset(12, [5, -8]);
  assert.deepEqual(o.bottom, [5, -20]);
  assert.deepEqual(o.top, [5, 4]);
  assert.deepEqual(o.left, [17, -8]);
});
test("every card, listing or group, ends with Report a problem carrying the escaped id", () => {
  const button = '<button class="report" type="button" data-id="&quot;&gt;&lt;x">Report a problem</button>';
  for (const card of [cardHTML(L({ id: '"><x' }), TAX), cardHTML(G({ id: '"><x' }), TAX)]) {
    assert.ok(card.endsWith(`${button}</div>`), card.slice(-160));
    assert.ok(!card.includes('"><x'));
  }
});

// Counting (Ava, 2026-12-08): the browser keeps only the last day it was counted, and says whether this is its
// first visit of the day or of the month.
test("a browser counts as new once a day and once a month", () => {
  assert.deepEqual(firsts(null, "2026-12-08"), { first: "month", seen: "2026-12-08" });
  assert.deepEqual(firsts("2026-12-08", "2026-12-08"), { first: null, seen: "2026-12-08" });
  assert.deepEqual(firsts("2026-12-07", "2026-12-08"), { first: "day", seen: "2026-12-08" });
  assert.deepEqual(firsts("2026-11-30", "2026-12-01"), { first: "month", seen: "2026-12-01" });
  assert.deepEqual(firsts("2025-12-08", "2026-12-08"), { first: "month", seen: "2026-12-08" });
});

test("a stored value that isn't a day counts as never seen", () => {
  for (const kept of ["", "yesterday", "{}", "2026-12"]) assert.deepEqual(firsts(kept, "2026-12-08"), { first: "month", seen: "2026-12-08" });
});

test("a card's link names its listing, so a click out can be counted", () => {
  assert.match(cardHTML(L(), TAX, D("2026-12-08")), /<a href="https:\/\/a.org\/x" data-out="x"/);
  assert.match(cardHTML(G(), TAX, D("2026-12-08")), /<a href="https:\/\/fridge.org" data-out="g"/);
});

test("a day is written YYYY-MM-DD", () => {
  assert.equal(isDay("2026-12-01"), true);
  for (const bad of [null, undefined, "", "2026-12", "12/01/2026", "2026-12-01T00:00", 20261201]) assert.equal(isDay(bad), false);
});

// Ava, 2026-12-10, with a Google Maps screenshot: "can we make sure the map starts a little more zoomed in?", framed
// on "the area with icons". The map opens on the pins it shows first, not on all five boroughs.
test("the map opens on the box around its pins, leaving out one far from the rest", () => {
  const NYC = [[-74.2, 40.53], [-73.76, 40.91]];
  assert.deepEqual(startBounds([], NYC), NYC, "no pins: the five boroughs");
  // Today's Volunteer pins, Sunset Park to Astoria: all kept, the box just around them.
  const city = [[-74.013, 40.71], [-73.99, 40.72], [-73.98, 40.68], [-73.96, 40.78], [-73.97, 40.661], [-73.914, 40.77], [-74.0, 40.784]];
  assert.deepEqual(startBounds(city, NYC), [[-74.013, 40.661], [-73.914, 40.784]]);
  // A Staten Island drop-off doesn't zoom the whole map back out.
  assert.deepEqual(startBounds([...city, [-74.19, 40.53]], NYC), [[-74.013, 40.661], [-73.914, 40.784]]);
  // Pins stacked on one spot still keep their neighbors a few blocks off.
  const stacked = [[-73.96, 40.78], [-73.96, 40.78], [-73.96, 40.78], [-73.96, 40.78], [-73.97, 40.77], [-73.95, 40.785]];
  assert.deepEqual(startBounds(stacked, NYC), [[-73.97, 40.77], [-73.95, 40.785]]);
  assert.deepEqual(startBounds([[-73.95, 40.7]], NYC), [[-73.95, 40.7], [-73.95, 40.7]], "one pin: its spot (the map caps the zoom)");
});
