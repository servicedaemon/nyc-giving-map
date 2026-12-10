import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";

// What X, LinkedIn and chat apps show when someone shares the map's link.
const page = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const meta = (key) => page.match(new RegExp(`<meta (?:property|name)="${key}" content="([^"]*)"`))?.[1];
const SHARED = "https://artofservice.nyc/giving-map/";

test("a shared link shows the map's name, its description and a large picture", () => {
  assert.equal(meta("og:title"), "NYC Giving Map");
  assert.equal(meta("og:description"), meta("description"), "the preview says what the search snippet says");
  assert.equal(meta("og:url"), SHARED);
  assert.equal(meta("twitter:card"), "summary_large_image");
  assert.ok(meta("og:image:alt"), "the picture has alt text");
});

test("the preview picture is a file the site serves, at the address people share", () => {
  const image = meta("og:image");
  assert.ok(image?.startsWith(SHARED), `og:image should start with ${SHARED}`);
  const file = image.slice(SHARED.length);
  assert.ok(existsSync(new URL(`../${file}`, import.meta.url)), `site/${file} is missing`);
});
