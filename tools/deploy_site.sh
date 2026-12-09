#!/usr/bin/env bash
# Deploys the map's own Netlify site from this Mac. A draft (no credits) unless --prod (15 credits).
# The daily job never runs this: it only posts listings to the site's publish function.
set -euo pipefail
cd "$(dirname "$0")/.."

prod=""
if [[ "${1:-}" == "--prod" ]]; then prod="--prod"; fi

if [[ -f package.json ]]; then npm ci --silent; fi

rm -rf build/site
mkdir -p build
rsync -a --exclude tests/ site/ build/site/
# Once the functions exist, /data/listings.json is theirs: a stale file in the deploy would shadow it.
if [[ -d netlify/functions ]]; then
  rm -f build/site/data/listings.json
  functions="--functions netlify/functions"
else
  functions=""
fi

# $functions and $prod are fixed words above, so they are left unquoted on purpose.
# shellcheck disable=SC2086
netlify deploy --dir build/site $functions $prod --json \
  | python3 -c 'import json, sys; d = json.load(sys.stdin); print(d["url"] if sys.argv[1] else d["deploy_url"])' "$prod"
