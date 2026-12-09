// Stores each "Add an entry" submission that passed Netlify's honeypot and spam filter, once per link.
// Netlify calls formSubmitted with a signed event. Netlify Dev instead POSTs {"payload": {"form_name", "data"}}
// to this file's name, which fetch takes; anywhere else fetch answers 404, so nobody can post around the filter.
import { entryRecord } from "../lib/entries.mjs";
import { jsonBody, store } from "../lib/stores.mjs";

const WAITING_CAP = 200; // entries waiting to be read; past it, new ones wait in Netlify's Forms list only

async function keep(fields) {
  const record = entryRecord(fields, new Date());
  if (!record) return;
  const entries = store("entries");
  if ((await entries.list()).blobs.length >= WAITING_CAP) return;
  await entries.setJSON(record.id, record, { onlyIfNew: true });
}

export default {
  async formSubmitted(event) {
    await keep(event.data);
  },
  async fetch(request) {
    if (process.env.NETLIFY_DEV !== "true") return new Response(null, { status: 404 });
    const payload = (await jsonBody(request))?.payload;
    if (typeof payload?.data === "object" && payload.data !== null) {
      await keep({ "form-name": payload.form_name, ...payload.data });
    }
    return new Response(null, { status: 204 });
  },
};
