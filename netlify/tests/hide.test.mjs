import { test } from "node:test";
import assert from "node:assert/strict";
import { effective, grow, hiddenIds, isListingsDoc, judgeReport, prune, withoutHidden } from "../lib/hide.mjs";

const NOW = new Date("2026-12-08T15:00:00Z"); // 10 AM in New York
const doc = () => ({
  built: "2026-12-08T05:00-05:00",
  listings: [
    { id: "a", members: ["a", "b"], title: "Pantry shift" },
    { id: "c", members: ["c"], title: "Coat drive" },
  ],
  groups: [{ id: "g1", title: "A fridge" }],
});
const rec = (o = {}) => ({
  status: "hidden", reason: "date", label: "Wrong date or time", title: "x", members: ["x"],
  at: NOW.toISOString(), noted: false, ...o,
});
const daysAgo = (n) => new Date(NOW.getTime() - n * 86_400_000).toISOString();

test("a reported member hides its whole series", () => {
  const r = judgeReport({ id: "a", reason: "date" }, doc(), {}, NOW);
  assert.equal(r.status, 200);
  assert.deepEqual(r.record, {
    status: "hidden", reason: "date", label: "Wrong date or time", title: "Pantry shift",
    members: ["a", "b"], at: NOW.toISOString(), noted: false,
  });
  // The next day the same series is listed under its other member's id.
  const tomorrow = { ...doc(), listings: [{ id: "b", members: ["b"], title: "Pantry shift" }, { id: "c", members: ["c"], title: "Coat drive" }] };
  const shown = withoutHidden(tomorrow, hiddenIds({ a: r.record }));
  assert.deepEqual(shown.listings.map((l) => l.id), ["c"]);
  assert.deepEqual(shown.groups.map((g) => g.id), ["g1"]);
  assert.equal(shown.built, tomorrow.built);
});

test("a group is hidden by its id", () => {
  const r = judgeReport({ id: "g1", reason: "place" }, doc(), {}, NOW);
  assert.equal(r.record.status, "hidden");
  assert.deepEqual(r.record.members, ["g1"]);
  const shown = withoutHidden(doc(), hiddenIds({ g1: r.record }));
  assert.deepEqual(shown.groups, []);
  assert.equal(shown.listings.length, 2);
});

test("only hidden records hide anything", () => {
  const records = { a: rec({ status: "recorded", members: ["a", "b"] }), g1: rec({ status: "restored", members: ["g1"] }) };
  const shown = withoutHidden(doc(), hiddenIds(records));
  assert.equal(shown.listings.length, 2);
  assert.equal(shown.groups.length, 1);
});

test("an unknown id gives 404", () => {
  assert.equal(judgeReport({ id: "nope", reason: "date" }, doc(), {}, NOW).status, 404);
});

test("an unknown reason, or a body that isn't a report, gives 400", () => {
  assert.equal(judgeReport({ id: "a", reason: "spam" }, doc(), {}, NOW).status, 400);
  assert.equal(judgeReport({ id: "a" }, doc(), {}, NOW).status, 400);
  assert.equal(judgeReport({ id: 7, reason: "date" }, doc(), {}, NOW).status, 400);
  assert.equal(judgeReport(null, doc(), {}, NOW).status, 400);
  assert.equal(judgeReport(["a", "date"], doc(), {}, NOW).status, 400);
});

test("the 11th hide of a New York day is only recorded", () => {
  const records = {};
  for (let i = 0; i < 9; i++) records[`t${i}`] = rec({ members: [`t${i}`], at: "2026-12-08T05:30:00Z" }); // 12:30 AM in New York
  records.late = rec({ members: ["late"], at: "2026-12-08T04:30:00Z" }); // 11:30 PM the day before, in New York
  records.kept = rec({ status: "recorded", members: ["kept"] });
  assert.equal(judgeReport({ id: "a", reason: "date" }, doc(), records, NOW).record.status, "hidden");
  records.t9 = rec({ members: ["t9"] });
  assert.equal(judgeReport({ id: "a", reason: "date" }, doc(), records, NOW).record.status, "recorded");
});

test("a report on a series with a restored member is only recorded", () => {
  const records = { old: rec({ status: "restored", members: ["b"], at: daysAgo(3) }) };
  const r = judgeReport({ id: "a", reason: "not_giving" }, doc(), records, NOW);
  assert.equal(r.status, 200);
  assert.equal(r.record.status, "recorded");
  assert.equal(r.record.label, "Not a way to give");
});

test("a second report leaves the first record alone", () => {
  const first = judgeReport({ id: "a", reason: "date" }, doc(), {}, NOW);
  assert.equal(first.created, true);
  const later = new Date(NOW.getTime() + 3_600_000);
  const second = judgeReport({ id: "a", reason: "other" }, doc(), { a: first.record }, later);
  assert.equal(second.status, 200);
  assert.equal(second.created, false);
  assert.deepEqual(second.record, first.record);
});

test("prune drops old records whose members are gone and keeps the rest", () => {
  const records = {
    still_listed: rec({ members: ["b"], at: daysAgo(40) }),
    gone: rec({ members: ["z"], at: daysAgo(40) }),
    recent_gone: rec({ members: ["y"], at: daysAgo(10) }),
    group: rec({ members: ["g1"], at: daysAgo(40) }),
  };
  assert.deepEqual(prune(records, doc(), NOW), ["gone"]);
});

test("publish takes only a doc whose ids hiding can read", () => {
  assert.equal(isListingsDoc(doc()), true);
  assert.equal(isListingsDoc({ ...doc(), listings: [{ id: "a", title: "No members yet" }] }), true);
  assert.equal(isListingsDoc(null), false);
  assert.equal(isListingsDoc({ listings: [] }), false);
  assert.equal(isListingsDoc({ ...doc(), listings: [{ title: "No id" }] }), false);
  assert.equal(isListingsDoc({ ...doc(), listings: [{ id: "a", members: "a" }] }), false);
  assert.equal(isListingsDoc({ ...doc(), groups: [{ id: 3 }] }), false);
});

test("reports written at once past the daily limit hide only the first ten of that New York day", () => {
  // Sixty reports racing each read fewer than ten hides and write "hidden"; reading decides what counts.
  const records = {};
  for (let i = 0; i < 12; i++) {
    records[`r${i}`] = rec({ members: [`m${i}`], at: new Date(NOW.getTime() + i * 1000).toISOString() });
  }
  records.yesterday = rec({ members: ["y"], at: daysAgo(1) });
  const hidden = hiddenIds(records);
  assert.equal(hidden.size, 11);
  assert.ok(hidden.has("m9") && !hidden.has("m10") && !hidden.has("m11") && hidden.has("y"));
  assert.equal(effective(records).r10.status, "recorded");
  assert.equal(effective(records).r9.status, "hidden");
  assert.equal(judgeReport({ id: "c", reason: "date" }, doc(), records, NOW).record.status, "recorded");
});

test("a hidden series takes on the members it is listed with, so it stays hidden once its first dates pass", () => {
  const records = { a: rec({ members: ["a", "b"] }), z: rec({ members: ["z"] }) };
  const later = { listings: [{ id: "b", members: ["b", "e"] }, { id: "q", members: ["q"] }], groups: [] };
  assert.deepEqual(grow(records, later), { a: { ...records.a, members: ["a", "b", "e"] } });
  // Weeks on, only the new dates are listed: still hidden.
  const grown = { ...records, ...grow(records, later) };
  const weeksOn = { listings: [{ id: "e", members: ["e", "f"] }], groups: [] };
  assert.deepEqual(withoutHidden(weeksOn, hiddenIds(grown)).listings, []);
  assert.deepEqual(grow(grown, { listings: [{ id: "b", members: ["b"] }], groups: [] }), {});
});
