// The Mac's and the job's view of reports and entries. GET answers every record as a list, each with its
// id (a report past the day's hiding limit as "recorded"); POST {"action", "ids"} changes them one write each.
import { authorized } from "../lib/auth.mjs";
import { effective } from "../lib/hide.mjs";
import { jsonBody, readAll, store } from "../lib/stores.mjs";

const DELETE = Symbol("delete");
const CHANGES = {
  reports: { ack: { noted: true }, restore: { status: "restored" } },
  // A read entry's result lives on in the Mac's data/entries.jsonl, so it leaves the store, which then holds
  // only the entries still waiting.
  entries: { read: DELETE },
};

export default async (request) => {
  if (!authorized(request, process.env.PUBLISH_SECRET)) return Response.json({ error: "unauthorized" }, { status: 401 });
  const name = new URL(request.url).pathname.endsWith("/entries") ? "entries" : "reports";
  const records = store(name);
  if (request.method === "GET") {
    const all = await readAll(records);
    return Response.json(Object.entries(name === "reports" ? effective(all) : all).map(([id, record]) => ({ ...record, id })));
  }
  const body = await jsonBody(request);
  const change = CHANGES[name][body?.action];
  if (!change || !Array.isArray(body.ids) || !body.ids.every((id) => typeof id === "string")) {
    return Response.json({ error: `${name} take ${Object.keys(CHANGES[name]).join(" or ")} with a list of ids` }, { status: 400 });
  }
  let changed = 0;
  for (const id of body.ids) {
    const record = await records.get(id, { type: "json" });
    if (record === null) continue;
    if (change === DELETE) await records.delete(id);
    else await records.setJSON(id, { ...record, ...change });
    changed += 1;
  }
  return Response.json({ changed });
};

export const config = { path: ["/api/reports", "/api/entries"], method: ["GET", "POST"] };
