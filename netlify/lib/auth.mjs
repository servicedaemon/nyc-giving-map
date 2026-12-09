// The secret that guards publish and the admin paths. Both sides are hashed first so the compare takes
// the same time whatever the header holds.
import { createHash, timingSafeEqual } from "node:crypto";

const digest = (text) => createHash("sha256").update(text).digest();

export function authorized(request, secret) {
  if (!secret) return false;
  const header = request.headers.get("authorization") ?? "";
  return timingSafeEqual(digest(header), digest(`Bearer ${secret}`));
}
