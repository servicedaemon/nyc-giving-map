import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// MapLibre moves a marker by writing `transform: translate(...)` on the element it was given: the .pin button.
// A transition there eases every move, so pins trail the map while it zooms; a transform there never applies.
const css = readFileSync(new URL("../style.css", import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, sel, body]) => ({ selectors: sel.split(",").map((s) => s.trim()), body }));
const last = (selector) => selector.split(/[\s>+~]+/).pop(); // the element a selector styles
const styling = (match) => rules.filter((r) => r.selectors.some((s) => match(last(s), s)));
const isPin = (el) => /(^|[^\w-])\.pin(?![\w-])/.test(el);
const isDot = (el, s) => /\.pin(?![\w-])/.test(s) && /\.dot(?![\w-])/.test(el);

test("nothing eases, animates or transforms the pin button MapLibre moves", () => {
  const pin = styling(isPin);
  assert.ok(pin.length > 0, "style.css styles .pin");
  for (const r of pin) assert.doesNotMatch(r.body, /(^|;|\s)(transition|transform|animation)\s*:/, r.selectors.join(", "));
});

test("the dot inside a pin is what grows on hover and focus, and what eases", () => {
  const dot = styling(isDot);
  assert.ok(dot.some((r) => /transition\s*:\s*transform/.test(r.body)), "the dot eases its transform");
  const grows = styling((el, s) => isDot(el, s) && /\.pin:(hover|focus-visible)/.test(s));
  assert.ok(grows.some((r) => /transform\s*:\s*scale\(/.test(r.body)), "the dot scales on hover");
});

test("the dot's size is --pin, the number app.js sets from logic.js's PIN", () => {
  assert.ok(styling(isDot).some((r) => /width\s*:\s*var\(--pin\)/.test(r.body) && /height\s*:\s*var\(--pin\)/.test(r.body)));
});

// On a phone a long card reaches the map's bottom edge, where the credits and MapLibre's corner controls sit. Drawn
// under them it hid its own Details and sign-up link (seen live, 2026-12-10). An open card is drawn above them.
test("an open card is drawn above the credits and the map's corner controls", () => {
  const z = (source, selector) => {
    const rule = [...source.matchAll(/([^{}]+)\{([^{}]*)\}/g)].find(([, sel, body]) => sel.split(",").map((s) => s.trim()).includes(selector) && /z-index/.test(body));
    return rule ? Number(rule[2].match(/z-index\s*:\s*(\d+)/)[1]) : 0;
  };
  const vendor = readFileSync(new URL("../vendor/maplibre-gl.css", import.meta.url), "utf8");
  const card = z(css, ".maplibregl-popup");
  for (const [what, layer] of [["the credit", z(css, ".credit")], ["the corner controls", z(vendor, ".maplibregl-ctrl-bottom-right")]])
    assert.ok(card > layer, `a card (z-index ${card}) draws under ${what} (z-index ${layer})`);
});
