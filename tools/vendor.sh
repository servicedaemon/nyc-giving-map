#!/usr/bin/env bash
# Copy the map's browser libraries, their licenses, and the basemap fonts and sprites into site/vendor/,
# so visitors' browsers never fetch anything from another site.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
(cd "$tmp" && npm init -y >/dev/null && npm install --silent --no-audit --no-fund maplibre-gl@6.21.0 pmtiles@4.5.0 @protomaps/basemaps@5.7.2)
v=site/vendor
mkdir -p "$v/licenses" "$v/assets"
# The packages ship no license file of their own, so the full text comes from each project, after a line naming it.
license() { { echo "$1"; echo; curl -fsS "$2"; } > "$v/licenses/$3"; }
m="$tmp/node_modules"
# MapLibre 6 ships as ES modules; the main module loads the worker module from its own folder.
cp "$m/maplibre-gl/dist/maplibre-gl.mjs" "$m/maplibre-gl/dist/maplibre-gl-worker.mjs" "$m/maplibre-gl/dist/maplibre-gl.css" "$v/"
cp "$m/maplibre-gl/LICENSE.txt" "$v/licenses/maplibre-gl.txt"
cp "$m/pmtiles/dist/pmtiles.js" "$v/pmtiles.js"
license "pmtiles 4.5.0, https://github.com/protomaps/PMTiles" https://raw.githubusercontent.com/protomaps/PMTiles/main/LICENSE pmtiles.txt
cp "$m/@protomaps/basemaps/dist/basemaps.js" "$v/basemaps.js"
license "@protomaps/basemaps 5.7.2, https://github.com/protomaps/basemaps" https://raw.githubusercontent.com/protomaps/basemaps/main/LICENSE.md basemaps.txt
# Fonts (glyph ranges) and sprites, from protomaps/basemaps-assets.
git clone --quiet --depth 1 https://github.com/protomaps/basemaps-assets "$tmp/assets"
rm -rf "$v/assets/fonts" "$v/assets/sprites"
mkdir -p "$v/assets/fonts" "$v/assets/sprites/v4"
for font in "Noto Sans Regular" "Noto Sans Medium" "Noto Sans Italic"; do
  mkdir -p "$v/assets/fonts/$font"
  for range in 0-255 256-511 8192-8447; do
    cp "$tmp/assets/fonts/$font/$range.pbf" "$v/assets/fonts/$font/"
  done
done
cp "$tmp/assets/sprites/v4/light"* "$tmp/assets/sprites/v4/dark"* "$v/assets/sprites/v4/"
cp "$tmp/assets/LICENSE"* "$v/licenses/basemaps-assets.txt" 2>/dev/null || true
cp "$tmp/assets/fonts/"*LICENSE* "$v/licenses/" 2>/dev/null || true
du -sh "$v"
license "Noto Sans fonts, via https://github.com/protomaps/basemaps-assets" https://raw.githubusercontent.com/google/fonts/main/ofl/notosans/OFL.txt noto-sans.txt
# No source maps are shipped, so drop the comments that point at them.
for f in "$v/maplibre-gl.mjs" "$v/maplibre-gl-worker.mjs" "$v/pmtiles.js" "$v/basemaps.js"; do sed -i '' '/^\/\/# sourceMappingURL=/d' "$f"; done
