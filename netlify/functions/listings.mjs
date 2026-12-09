// The map's data: the day's published doc minus what visitors' reports have hidden.
import { hiddenIds, withoutHidden } from "../lib/hide.mjs";
import { readAll, readDoc, store } from "../lib/stores.mjs";

const NO_STORE = { "cache-control": "no-store" };

export default async () => {
  const doc = await readDoc();
  if (doc === null) return Response.json({ error: "not built yet" }, { status: 503, headers: NO_STORE });
  const records = await readAll(store("reports"));
  return Response.json(withoutHidden(doc, hiddenIds(records)), { headers: NO_STORE });
};

export const config = { path: "/data/listings.json", method: "GET" };
