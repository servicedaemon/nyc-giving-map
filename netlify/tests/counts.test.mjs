import { test } from "node:test";
import assert from "node:assert/strict";
import { addHit, bump, emptyDay, parseHit, readSince } from "../lib/counts.mjs";

const doc = { listings: [{ id: "a", members: ["a"], title: "Pantry shift" }], groups: [{ id: "g1", title: "A fridge" }] };
const tally = (bodies) => bodies.reduce((day, body) => addHit(day, parseHit(body, doc)), emptyDay());

// A Blobs store as far as counting uses it: etags change on every write, and conditional writes can fail.
function fakeStore(seed = {}) {
  let n = 0;
  const data = new Map(Object.entries(seed).map(([k, v]) => [k, { value: v, etag: `e${++n}` }]));
  return {
    data,
    async list() { return { blobs: [...data.keys()].map((key) => ({ key })), directories: [] }; },
    async get(key) { return data.has(key) ? structuredClone(data.get(key).value) : null; },
    async getWithMetadata(key) {
      const v = data.get(key);
      return v ? { data: structuredClone(v.value), etag: v.etag, metadata: {} } : null;
    },
    async setJSON(key, value, opts = {}) {
      const now = data.get(key);
      if ((opts.onlyIfNew && now) || (opts.onlyIfMatch && now?.etag !== opts.onlyIfMatch)) return { modified: false };
      data.set(key, { value: structuredClone(value), etag: `e${++n}` });
      return { modified: true, etag: `e${n}` };
    },
  };
}

test("every visit counts; a browser's first of the day counts a person, its first of the month too", () => {
  const day = tally([{ kind: "visit", first: "month" }, { kind: "visit", first: "day" }, { kind: "visit" }]);
  assert.deepEqual(day, { ...emptyDay(), visits: 3, people: 2, peopleNewThisMonth: 1 });
});

test("cards opened and clicks out count per listing, under its title", () => {
  const day = tally([
    { kind: "open", id: "a", first: "month" }, { kind: "open", id: "a" }, { kind: "out", id: "a" },
    { kind: "open", id: "g1", first: "day" },
  ]);
  assert.equal(day.opened, 3);
  assert.equal(day.openers, 2);
  assert.equal(day.openersNewThisMonth, 1);
  assert.equal(day.out, 1);
  assert.deepEqual(day.listings, { a: { title: "Pantry shift", opened: 2, out: 1 }, g1: { title: "A fridge", opened: 1, out: 0 } });
});

test("a hit that isn't one of the three, or names no listing on the map, is refused", () => {
  const bad = [undefined, null, "visit", [], {}, { kind: "dance" }, { kind: "open" }, { kind: "open", id: 5 },
    { kind: "out", id: "nope" }, { kind: "open", id: "__proto__" }, { kind: "visit", first: "year" }, { kind: "visit", first: true }];
  for (const body of bad) assert.equal(parseHit(body, doc), null, JSON.stringify(body));
});

test("hits sent at the same moment all count", async () => {
  const s = fakeStore();
  const hit = parseHit({ kind: "visit", first: "day" }, doc);
  const done = await Promise.all([1, 2, 3, 4].map(() => bump(s, "2026-12-08", hit)));
  assert.deepEqual(done, [true, true, true, true]);
  assert.equal(s.data.get("2026-12-08").value.visits, 4);
  assert.equal(s.data.get("2026-12-08").value.people, 4);
});

test("a hit gives up, uncounted, when the day keeps changing under it", async () => {
  const s = fakeStore({ "2026-12-08": emptyDay() });
  s.setJSON = async () => ({ modified: false });
  assert.equal(await bump(s, "2026-12-08", parseHit({ kind: "visit" }, doc)), false);
});

test("the Mac reads the days from a date on", async () => {
  const s = fakeStore({ "2026-11-30": { ...emptyDay(), visits: 1 }, "2026-12-01": { ...emptyDay(), visits: 2 }, "2026-12-07": { ...emptyDay(), visits: 3 } });
  assert.deepEqual(Object.keys(await readSince(s, "2026-12-01")), ["2026-12-01", "2026-12-07"]);
});
