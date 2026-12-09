// A visitor's hit (see lib/counts.mjs), added to today's New York totals. Open to anyone, like a report: a hit only
// ever adds one to a total, and only for a listing that is on the map.
import { bump, parseHit } from "../lib/counts.mjs";
import { nyDay } from "../lib/day.mjs";
import { jsonBody, readDoc, store } from "../lib/stores.mjs";

export default async (request) => {
  const hit = parseHit(await jsonBody(request), (await readDoc()) ?? { listings: [], groups: [] });
  if (!hit) return new Response(null, { status: 400 });
  const counted = await bump(store("counts"), nyDay(new Date()), hit);
  return new Response(null, { status: counted ? 204 : 503 });
};

export const config = { path: "/api/hit", method: "POST" };
