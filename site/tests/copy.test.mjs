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
