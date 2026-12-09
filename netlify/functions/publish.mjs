// The daily job's only way onto the site: it posts the day's listings.json here (no deploy, no credits).
import { authorized } from "../lib/auth.mjs";
import { grow, isListingsDoc, prune } from "../lib/hide.mjs";
import { jsonBody, readAll, store } from "../lib/stores.mjs";

export default async (request) => {
  if (!authorized(request, process.env.PUBLISH_SECRET)) return Response.json({ error: "unauthorized" }, { status: 401 });
  const doc = await jsonBody(request);
  if (!isListingsDoc(doc)) return Response.json({ error: "not a listings file" }, { status: 400 });
  await store("map").setJSON("listings.json", doc);
  const reports = store("reports");
  const records = await readAll(reports);
  // A reported series keeps up with the ids its new dates are listed under, then old records are dropped.
  const grown = grow(records, doc);
  await Promise.all(Object.entries(grown).map(([id, record]) => reports.setJSON(id, record)));
  const old = prune({ ...records, ...grown }, doc, new Date());
  await Promise.all(old.map((id) => reports.delete(id)));
  // stored: the listings and groups now on the map, before any hiding.
  return Response.json({ stored: doc.listings.length + doc.groups.length });
};

export const config = { path: "/api/publish", method: "POST" };
