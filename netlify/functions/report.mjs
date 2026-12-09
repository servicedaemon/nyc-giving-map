// "Report a problem": body {"id", "reason"}. Hides the listing (within the daily limit) or records it.
import { judgeReport } from "../lib/hide.mjs";
import { jsonBody, readAll, readDoc, store } from "../lib/stores.mjs";

const ERRORS = { 400: "not a report", 404: "no such listing" };

export default async (request) => {
  const body = await jsonBody(request);
  const reports = store("reports");
  const doc = (await readDoc()) ?? { listings: [], groups: [] };
  const result = judgeReport(body, doc, await readAll(reports), new Date());
  if (result.status !== 200) return Response.json({ error: ERRORS[result.status] }, { status: result.status });
  // onlyIfNew: of two reports racing on one id, the first record stands.
  if (result.created) await reports.setJSON(body.id, result.record, { onlyIfNew: true });
  return Response.json({ status: result.record.status });
};

export const config = { path: "/api/report", method: "POST" };
