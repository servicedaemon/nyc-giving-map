#!/usr/bin/env bash
# Cut the five boroughs out of the newest Protomaps world build into site/tiles/nyc.pmtiles.
# Needs the pmtiles CLI (brew install pmtiles). The file is git-ignored; rerun to refresh.
set -euo pipefail
cd "$(dirname "$0")/.."
key=$(curl -sS https://build-metadata.protomaps.dev/builds.json | python3 -c 'import json,sys; print(sorted(b["key"] for b in json.load(sys.stdin))[-1])')
echo "Protomaps build: $key"
mkdir -p site/tiles
pmtiles extract "https://build.protomaps.com/$key" site/tiles/nyc.pmtiles \
  --bbox=-74.2591,40.4774,-73.7004,40.9176 --maxzoom=15
ls -l site/tiles/nyc.pmtiles
