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
