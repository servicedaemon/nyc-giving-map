import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";

// Ava, 2026-12-10: "I want it legible and uniform and not weird looking visually", and, asked in the map's own
// session, Rubik for the whole map page (title, filters, cards, entry form, credits, About), downloaded and hosted
// here. It replaces 12-09's "go serifed" Cormorant and the system sans the cards briefly used. One font, one place.
const read = (file) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8");
const css = read("style.css").replace(/\/\*[\s\S]*?\*\//g, "");

test("the giving map uses one font, Rubik, named in one place", () => {
  assert.match(css, /--font\s*:\s*Rubik\s*,[^;]*sans-serif/, "style.css names the font once, as --font");
  const faces = [...css.matchAll(/@font-face\s*\{[^}]*font-family\s*:\s*'?([^;']+)'?/g)].map((m) => m[1].trim());
  assert.deepEqual(faces, ["Rubik"]);
  for (const [, selector, value] of css.matchAll(/([^{};]+)\{[^}]*?(?:^|;|\{)\s*font(?:-family)?\s*:([^;}]*)/g)) {
    if (/@font-face/.test(selector) || !/[a-z]{3,}/i.test(value.replace(/inherit|var\(--font\)/g, ""))) continue;
    assert.fail(`${selector.trim()} names a font other than var(--font): ${value.trim()}`);
  }
  for (const file of ["style.css", "index.html", "about.html", "app.js", "logic.js"])
    assert.doesNotMatch(read(file), /Poiret|Cormorant|--sans/i, `${file} still names an old font`);
});

test("the site ships only the font it uses, with its license, and the README says which", () => {
  assert.deepEqual(readdirSync(new URL("../fonts/", import.meta.url)).sort(), ["OFL-rubik.txt", "rubik-latin.woff2"]);
  const readme = readFileSync(new URL("../../README.md", import.meta.url), "utf8");
  assert.match(readme, /Rubik in `site\/fonts\/`/);
  assert.doesNotMatch(readme, /Cormorant/);
});
