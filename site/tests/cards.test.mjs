import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// MapLibre focuses a card's first link as the card opens. When that link lands below the map's edge, the browser
// scrolls the map's frame to reach it, keepInView measures a card that seems to fit, and MapLibre then scrolls the
// frame back: the card stays cut off. So the page turns that focus off and focuses the card itself, without
// scrolling, once the card is fitted.
const app = readFileSync(new URL("../app.js", import.meta.url), "utf8");

test("cards open without MapLibre's own focus, which scrolls the map's frame", () => {
  const made = app.match(/new maplibregl\.Popup\(\{([^}]*)\}\)/);
  assert.ok(made, "app.js makes the cards with maplibregl.Popup");
  assert.match(made[1], /focusAfterOpen:\s*false/);
});

test("an opening card is fitted first, then focused without scrolling", () => {
  const opened = app.match(/popup\.on\("open", \(\) => \{([\s\S]*?)\n  \}\);/);
  assert.ok(opened, "app.js handles a card opening");
  const fit = opened[1].indexOf("keepInView(");
  const focus = opened[1].search(/\.focus\(\{\s*preventScroll:\s*true\s*\}\)/);
  assert.ok(fit >= 0, "keepInView fits the card");
  assert.ok(focus > fit, "then the card takes focus with preventScroll");
});
