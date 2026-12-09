#!/usr/bin/env bash
# Going live, part A: makes the secret that guards the map site's publish and admin paths, gives it to the Netlify
# site, and writes it into .env with the site's address. Prints no secret. The newsletter inbox's address goes in
# .env on its own: tools/add_secret.sh GMAIL_USER.
# Run it before the production deploy: the site's functions read the secret when they are deployed.
# Running it again makes a new secret everywhere at once. Usage: tools/set_secrets.sh
set -euo pipefail
cd "$(dirname "$0")/.."

MAP_SITE_URL="https://nyc-giving-map.netlify.app"

secret=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
# The CLI echoes what it set, so its output goes nowhere; the .env file changes only once Netlify has the value.
if ! netlify env:set PUBLISH_SECRET "$secret" >/dev/null 2>&1; then
  echo "Netlify didn't take the secret, so nothing changed. Is this folder still linked to the nyc-giving-map site?" >&2
  exit 1
fi
printf 'PUBLISH_SECRET=%s\nMAP_SITE_URL=%s\n' "$secret" "$MAP_SITE_URL" \
  | python3 tools/env_write.py .env
echo "Saved PUBLISH_SECRET on the Netlify site and in .env, with MAP_SITE_URL."
