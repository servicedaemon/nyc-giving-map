import { test } from "node:test";
import assert from "node:assert/strict";
import { authorized } from "../lib/auth.mjs";

const req = (headers) => new Request("https://map.example/api/publish", { method: "POST", headers });

test("the right bearer secret is authorized", () => {
  assert.equal(authorized(req({ authorization: "Bearer s3cret" }), "s3cret"), true);
});

test("no secret set, a wrong one, or no header is refused", () => {
  assert.equal(authorized(req({ authorization: "Bearer s3cret" }), undefined), false);
  assert.equal(authorized(req({ authorization: "Bearer " }), ""), false);
  assert.equal(authorized(req({ authorization: "Bearer wrong" }), "s3cret"), false);
  assert.equal(authorized(req({ authorization: "s3cret" }), "s3cret"), false);
  assert.equal(authorized(req({}), "s3cret"), false);
});
