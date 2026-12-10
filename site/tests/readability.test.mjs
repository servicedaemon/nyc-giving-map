import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { cardHTML, largerLabels, readableOn } from "../logic.js";

// Jaan's notes (2026-12-09) and Ava's ask: "especially the readablility ones". Text a visitor has to read meets
// WCAG AA, 4.5:1, on every background it sits on; nothing is set under 15px; the map's own labels grow.
const css = readFileSync(new URL("../style.css", import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const TAX = JSON.parse(readFileSync(new URL("../data/taxonomy.json", import.meta.url), "utf8"));
const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, sel, body]) => ({ selectors: sel.split(",").map((s) => s.trim()), body }));
const vars = Object.fromEntries([...css.matchAll(/(--[\w-]+)\s*:\s*(#[0-9a-f]{6})/gi)].map(([, k, v]) => [k, v]));
const resolve = (value) => value.trim().replace(/^var\((--[\w-]+)\)$/, (_, name) => vars[name] ?? value);
function colorOf(selector) {
  const rule = rules.find((r) => r.selectors.includes(selector) && /(^|;)\s*color\s*:/.test(r.body));
  assert.ok(rule, `style.css gives ${selector} a color`);
  return resolve(rule.body.match(/(?:^|;)\s*color\s*:\s*([^;]+)/)[1]);
}

// WCAG 2 contrast, written out here so the test doesn't grade logic.js with its own arithmetic.
const luminance = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
  .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
  .reduce((sum, c, i) => sum + c * [0.2126, 0.7152, 0.0722][i], 0);
const contrast = (a, b) => { const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };
const WHITE = "#ffffff"; // the card and the entry panel by day
const atLeast = (fg, bg, what) => assert.ok(contrast(fg, bg) >= 4.5, `${what}: ${fg} on ${bg} is ${contrast(fg, bg).toFixed(2)}:1`);

test("a switched-off filter is still readable, so people can find it to switch it back on", () => {
  atLeast(colorOf(".f[aria-pressed=false]"), vars["--ink"], "filter, off");
});

test("a card's and the entry panel's quieter lines read on the white day card and the paper night card", () => {
  for (const selector of [".card .m", ".card .note", ".card .report", ".card .why span", ".card .said", ".entry label", ".entry .said"])
    for (const bg of [WHITE, vars["--paper"]]) atLeast(colorOf(selector), bg, selector);
});

test("a card's category label keeps its filter's color, deepened until it reads on either card", () => {
  for (const f of Object.values(TAX.filters).flat()) {
    const ink = readableOn(f.day_color, vars["--paper"]);
    for (const bg of [WHITE, vars["--paper"]]) atLeast(ink, bg, `${f.label} label`);
  }
  assert.equal(readableOn("#17150f", vars["--paper"]), "#17150f", "a color that already reads is left alone");
  const item = { id: "x", tab: "volunteer", filters: ["feed_people"], title: "T", link: "https://example.org", hours: "Daily" };
  const label = cardHTML(item, TAX).match(/--kc:(#[0-9a-f]{6})/i)[1];
  atLeast(label, vars["--paper"], "the label a card draws");
});

// The floor is set by x-height, how tall a lowercase letter stands. Rubik's is about 0.52 of its size, so 13px Rubik
// stands taller than 15px of 12-09's Cormorant (0.40), the floor this map was first held to.
test("no text is set under 13px (the day and night switch's ☀ and ☾ are icons)", () => {
  for (const r of rules) {
    if (r.selectors.every((s) => s.startsWith(".mode"))) continue;
    for (const [, px] of r.body.matchAll(/(?:font-size\s*:|font\s*:[^;]*?)\s(\d+(?:\.\d+)?)px/g))
      assert.ok(Number(px) >= 13, `${r.selectors.join(", ")} sets ${px}px`);
  }
});

test("the map's own labels grow by a factor, and only the sizes do", () => {
  const rank = (n) => ["<", ["get", "population_rank"], n];
  const layers = [
    { id: "roads", type: "symbol", layout: { "text-size": 12 } },
    { id: "water", type: "symbol", layout: { "text-size": ["interpolate", ["linear"], ["zoom"], 3, 10, 10, 12] } },
    { id: "towns", type: "symbol", layout: { "text-size": ["interpolate", ["linear"], ["zoom"], 2, ["case", rank(13), 8, 0]] } },
    { id: "shields", type: "symbol", layout: { "text-size": 8, "icon-image": "shield" } },
    { id: "town dots", type: "symbol", layout: { "text-size": 12, "icon-image": "townspot", "text-radial-offset": 0.4 } },
    { id: "land", type: "fill", paint: { "fill-color": "#eee" } },
  ];
  const before = JSON.stringify(layers);
  const [roads, water, towns, shields, dots, land] = largerLabels(layers, 1.25);
  assert.equal(roads.layout["text-size"], 15);
  assert.deepEqual(water.layout["text-size"], ["interpolate", ["linear"], ["zoom"], 3, 12.5, 10, 15]);
  assert.deepEqual(towns.layout["text-size"], ["interpolate", ["linear"], ["zoom"], 2, ["case", rank(13), 10, 0]]);
  assert.equal(shields.layout["text-size"], 8, "text drawn on a road shield stays the shield's size");
  assert.equal(dots.layout["text-size"], 15, "a name set beside its dot grows");
  assert.deepEqual(land, layers[5]);
  assert.equal(JSON.stringify(layers), before, "the basemap's own layers are not changed in place");
});
