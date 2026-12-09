#!/usr/bin/env bash
# Lay the committed files at HEAD, minus the private build notes in docs/, into a folder for the public repository
# (github.com/servicedaemon/nyc-giving-map). Only files: the history stays in the private repository.
# The folder must be empty or a clone of the public repository; what the last snapshot left there is replaced.
# Usage: tools/public_snapshot.sh <folder>
set -euo pipefail
cd "$(dirname "$0")/.."
here=$(pwd -P)
dest=${1:?Usage: tools/public_snapshot.sh <folder>}
mkdir -p "$dest"
dest=$(cd "$dest" && pwd -P)
if [ "$dest" = "$here" ]; then
  echo "That folder is this repository. Nothing changed." >&2
  exit 1
fi
if [ -n "$(ls -A "$dest")" ] && [ ! -d "$dest/.git" ]; then
  echo "$dest has files but isn't a clone of the public repository. Nothing changed." >&2
  exit 1
fi
find "$dest" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
git archive HEAD -- . ':(exclude)docs' | tar -x -C "$dest"
echo "Snapshot of $(git rev-parse --short HEAD) in $dest, without docs/."
