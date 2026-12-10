import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// Ava's rule for visitor copy: no em dashes.
for (const file of ["index.html", "about.html", "logic.js", "app.js", "reasons.js"]) {
  test(`${file} has no em dash`, () => {
    const text = readFileSync(new URL(`../${file}`, import.meta.url), "utf8");
    assert.ok(!text.includes("—"), `${file} line ${text.slice(0, text.indexOf("—")).split("\n").length}`);
  });
}

// Ava, 2026-12-10, approving the drafts through her parent session: the daily job runs on her Mac and skips mornings
// it is off or asleep, so no page promises "every morning" or "once a day"; and the About page says Claude sorts.
test("the About page promises most mornings, not every day", () => {
  const about = readFileSync(new URL("../about.html", import.meta.url), "utf8");
  assert.match(about, /Most mornings the map reads /);
  for (const file of ["about.html", "index.html"])
    assert.doesNotMatch(readFileSync(new URL(`../${file}`, import.meta.url), "utf8"), /once a day|every morning|every day/i, file);
});

test("the About page says an AI model, Claude, sorts the listings", () => {
  const about = readFileSync(new URL("../about.html", import.meta.url), "utf8");
  assert.ok(about.includes("An AI model, Claude, reads each one and decides whether it's a way to give back. It's asked to copy only what the source says, so a detail the source leaves out stays blank."));
});

// Ava, 2026-12-10: the About page as short questions with plain answers, the shape of Pigeon's about and privacy
// pages (askpigeon.com), in our own words. What it claims is tied to the code below, so the page can't drift.
const aboutPage = () => readFileSync(new URL("../about.html", import.meta.url), "utf8");

test("the About page is a short intro, then questions answered in plain paragraphs", () => {
  const about = aboutPage();
  const questions = [...about.matchAll(/<h2>([^<]+)<\/h2>/g)].map((m) => m[1]);
  assert.ok(questions.length >= 6 && questions.length <= 8, `${questions.length} questions`);
  for (const q of questions) assert.match(q, /\?$/, q);
  assert.match(about, /<h1>About the map<\/h1>\s*<p>/, "an intro paragraph before the first question");
  assert.doesNotMatch(about, /<hr|<ol|<ul|<table|<section/, "no dividers, numbering, lists or boxes");
  for (const answer of about.split(/<h2>/).slice(1)) {
    const text = answer.slice(answer.indexOf("</h2>")).replace(/<p class="credits">[\s\S]*?<\/p>/, ""); // the closing credit isn't an answer
    const sentences = text.replace(/<[^>]+>/g, "").match(/[.?!](\s|$)/g) ?? [];
    assert.ok(sentences.length <= 6, `an answer runs ${sentences.length} sentences`);
  }
});

test("the About page credits and links both event sources, the code and the contact address", () => {
  const about = aboutPage();
  for (const link of ["https://loiteringnyc.jaan.io/map", "https://nycfunevents.com/", "https://github.com/servicedaemon/nyc-giving-map", "mailto:haecceitaself@gmail.com"])
    assert.ok(about.includes(`href="${link}"`), link);
  assert.ok(about.includes("Some event data from Loitering NYC and NYC Fun Events."));
  assert.ok(about.includes("MIT License"));
});

test("what the About page says about reports and counting matches the code", async () => {
  const about = aboutPage();
  const { DAILY_HIDES } = await import("../../netlify/lib/hide.mjs");
  assert.equal(DAILY_HIDES, 10, "the page says ten listings a day");
  assert.match(about, /Up to ten listings a day/);
  const app = readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.ok(app.includes('has("dontcountme")') && about.includes("?dontcountme"), "the opt-out the page names is the one app.js reads");
});
