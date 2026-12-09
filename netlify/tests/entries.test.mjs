import { test } from "node:test";
import assert from "node:assert/strict";
import { entryRecord } from "../lib/entries.mjs";

const NOW = new Date("2026-12-08T15:00:00Z");

test("an http link is kept and the note is cut to 200 characters", () => {
  const r = entryRecord({ "form-name": "entry", link: " https://church.example/coats ", note: "x".repeat(250) }, NOW);
  assert.equal(r.link, "https://church.example/coats");
  assert.equal(r.note, "x".repeat(200));
  assert.equal(r.status, "new");
  assert.equal(r.at, NOW.toISOString());
  assert.match(r.id, /^[0-9a-f]{40}$/);
});

test("a javascript: link, a 600-character link, or no link is refused", () => {
  assert.equal(entryRecord({ link: "javascript:alert(1)" }, NOW), null);
  assert.equal(entryRecord({ link: `https://a.example/${"x".repeat(580)}` }, NOW), null);
  assert.equal(entryRecord({ link: "ftp://a.example/file" }, NOW), null);
  assert.equal(entryRecord({ link: "not a link" }, NOW), null);
  assert.equal(entryRecord({ note: "no link" }, NOW), null);
});

test("the same link sent twice gets one id", () => {
  const a = entryRecord({ link: "https://church.example/coats", note: "Coat drive" }, NOW);
  const b = entryRecord({ link: "https://church.example/coats", note: "" }, new Date("2026-12-09T15:00:00Z"));
  const c = entryRecord({ link: "https://church.example/food" }, NOW);
  assert.equal(a.id, b.id);
  assert.notEqual(a.id, c.id);
});

test("an empty or missing note is null", () => {
  assert.equal(entryRecord({ link: "https://a.example/", note: "   " }, NOW).note, null);
  assert.equal(entryRecord({ link: "https://a.example/" }, NOW).note, null);
});

test("another form's submission is not an entry", () => {
  assert.equal(entryRecord({ "form-name": "contact", link: "https://a.example/" }, NOW), null);
});
