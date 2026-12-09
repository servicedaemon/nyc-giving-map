// Visitors' reports: which listings they hide, and how many may be hidden in a day.
// A record is stored per reported id: {status: "hidden" | "recorded" | "restored", reason, label, title,
// members, at, noted}. Hiding goes by members (the raw ids a listing was merged from), so a series stays
// hidden when the next day's build lists it under another id.
import { REASONS } from "../../site/reasons.js";
import { nyDay } from "./day.mjs";

export const DAILY_HIDES = 10;
const KEEP_DAYS = 35;
const DAY_MS = 86_400_000;

const membersOf = (listing) => listing.members ?? [listing.id];

function idsWith(records, status) {
  const ids = new Set();
  for (const record of Object.values(records)) {
    if (record.status === status) for (const id of record.members) ids.add(id);
  }
  return ids;
}

const isId = (value) => typeof value === "string" && value !== "";

// The shape everything here relies on: listings with string ids (and string members, when given), groups
// with string ids. Publish refuses anything else, so the rest can trust it.
export function isListingsDoc(doc) {
  if (typeof doc !== "object" || doc === null || !Array.isArray(doc.listings) || !Array.isArray(doc.groups)) return false;
  const listingOk = (l) => typeof l === "object" && l !== null && isId(l.id) && (l.members === undefined || (Array.isArray(l.members) && l.members.every(isId)));
  const groupOk = (g) => typeof g === "object" && g !== null && isId(g.id);
  return doc.listings.every(listingOk) && doc.groups.every(groupOk);
}

// What each record counts as. Reports sent at the same moment each see fewer than DAILY_HIDES hides and all
// write "hidden", so the limit is kept here, where records are read: only the first DAILY_HIDES of a New York
// day, by time, hide; the rest count as recorded.
export function effective(records) {
  const days = new Map();
  for (const [id, record] of Object.entries(records)) {
    if (record.status !== "hidden") continue;
    const day = nyDay(new Date(record.at));
    days.set(day, [...(days.get(day) ?? []), [id, record]]);
  }
  const over = new Set();
  for (const day of days.values()) {
    day.sort(([ia, a], [ib, b]) => new Date(a.at) - new Date(b.at) || ia.localeCompare(ib));
    for (const [id] of day.slice(DAILY_HIDES)) over.add(id);
  }
  return Object.fromEntries(Object.entries(records).map(([id, r]) => [id, over.has(id) ? { ...r, status: "recorded" } : r]));
}

// Records whose series the doc lists with members they don't hold yet, with those added. Every date of a series
// has its own id, so a series reported weeks ago would otherwise come back once its reported dates had passed.
export function grow(records, doc) {
  const grown = {};
  for (const [id, record] of Object.entries(records)) {
    const held = new Set(record.members);
    const more = doc.listings.map(membersOf).filter((ms) => ms.some((m) => held.has(m))).flat().filter((m) => !held.has(m));
    if (more.length) grown[id] = { ...record, members: [...record.members, ...new Set(more)] };
  }
  return grown;
}

export const hiddenIds = (records) => idsWith(effective(records), "hidden");
export const restoredIds = (records) => idsWith(records, "restored");

export function withoutHidden(doc, hidden) {
  return {
    ...doc,
    listings: doc.listings.filter((listing) => !membersOf(listing).some((id) => hidden.has(id))),
    groups: doc.groups.filter((group) => !hidden.has(group.id)),
  };
}

// The listing or group an id names in the doc, as {title, members}, or null.
export function findListing(doc, id) {
  const listing = doc.listings.find((l) => l.id === id);
  if (listing) return { title: listing.title, members: [...membersOf(listing)] };
  const group = doc.groups.find((g) => g.id === id);
  return group ? { title: group.title, members: [group.id] } : null;
}

// -> {status: 400 | 404} | {status: 200, record, created}. `created` is false when the id was already
// reported: the first record stands and nothing is written.
export function judgeReport(body, doc, records, now) {
  if (typeof body !== "object" || body === null || typeof body.id !== "string") return { status: 400 };
  const reason = REASONS.find((r) => r.key === body.reason);
  if (!reason) return { status: 400 };
  const found = findListing(doc, body.id);
  if (!found) return { status: 404 };
  if (Object.hasOwn(records, body.id)) return { status: 200, record: records[body.id], created: false };

  const today = nyDay(now);
  const hiddenToday = Object.values(effective(records)).filter((r) => r.status === "hidden" && nyDay(new Date(r.at)) === today).length;
  const restored = restoredIds(records);
  const status = hiddenToday >= DAILY_HIDES || found.members.some((id) => restored.has(id)) ? "recorded" : "hidden";
  const record = { status, reason: reason.key, label: reason.label, title: found.title, members: found.members, at: now.toISOString(), noted: false };
  return { status: 200, record, created: true };
}

// Ids of records older than KEEP_DAYS whose members the doc no longer lists.
export function prune(records, doc, now) {
  const listed = new Set([...doc.listings.flatMap(membersOf), ...doc.groups.map((g) => g.id)]);
  return Object.entries(records)
    .filter(([, r]) => now.getTime() - new Date(r.at).getTime() > KEEP_DAYS * DAY_MS && !r.members.some((id) => listed.has(id)))
    .map(([id]) => id);
}
