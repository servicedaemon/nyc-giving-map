// "Add an entry" submissions as stored for the daily job: {id, link, note, at, status: "new" | "read"},
// keyed by the sha1 of the link so the same link sent twice is one entry.
import { createHash } from "node:crypto";

const LINK_LIMIT = 500;
const NOTE_LIMIT = 200;

function webLink(text) {
  if (typeof text !== "string") return null;
  let url;
  try {
    url = new URL(text.trim());
  } catch {
    return null;
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return null;
  return url.href.length <= LINK_LIMIT ? url.href : null;
}

export function entryRecord(fields, now) {
  const form = fields["form-name"];
  if (form !== undefined && form !== "entry") return null;
  const link = webLink(fields.link);
  if (!link) return null;
  const note = [...(typeof fields.note === "string" ? fields.note.trim() : "")].slice(0, NOTE_LIMIT).join("").trim();
  return { id: createHash("sha1").update(link).digest("hex"), link, note: note || null, at: now.toISOString(), status: "new" };
}
