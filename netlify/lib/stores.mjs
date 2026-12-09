// The site's four Blobs stores: "map" (key listings.json, the day's doc), "reports" (keyed by reported
// id), "entries" (keyed by the sha1 of the link) and "counts" (keyed by New York day, see counts.mjs). Reads are strongly consistent, so a report or a
// publish is seen by the very next request.
import { getStore } from "@netlify/blobs";

export const store = (name) => getStore({ name, consistency: "strong" });

export const readDoc = () => store("map").get("listings.json", { type: "json" });

// Every record of a store, as {key: record}.
export async function readAll(s) {
  const { blobs } = await s.list();
  const pairs = await Promise.all(blobs.map(async ({ key }) => [key, await s.get(key, { type: "json" })]));
  return Object.fromEntries(pairs.filter(([, record]) => record !== null));
}

export async function jsonBody(request) {
  try {
    return await request.json();
  } catch {
    return undefined;
  }
}
