// The Mac's view of the counts: GET /api/visitors?since=YYYY-MM-DD answers each New York day's totals from that day on.
import { authorized } from "../lib/auth.mjs";
import { isDay } from "../../site/logic.js";
import { readSince } from "../lib/counts.mjs";
import { store } from "../lib/stores.mjs";

export default async (request) => {
  if (!authorized(request, process.env.PUBLISH_SECRET)) return Response.json({ error: "unauthorized" }, { status: 401 });
  const since = new URL(request.url).searchParams.get("since");
  if (!isDay(since)) return Response.json({ error: "since takes a day, YYYY-MM-DD" }, { status: 400 });
  return Response.json(await readSince(store("counts"), since), { headers: { "cache-control": "no-store" } });
};

export const config = { path: "/api/visitors", method: "GET" };
