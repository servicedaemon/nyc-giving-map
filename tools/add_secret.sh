#!/usr/bin/env bash
# Asks for a secret in a macOS dialog with hidden text and writes NAME=value into .env, replacing an earlier
# value. Nothing is printed. Usage: tools/add_secret.sh GMAIL_APP_PASSWORD
set -euo pipefail
cd "$(dirname "$0")/.."
name="${1:?usage: tools/add_secret.sh NAME}"
[[ "$name" =~ ^[A-Z][A-Z0-9_]*$ ]] || { echo "NAME must be capital letters, digits and underscores" >&2; exit 2; }

secret=$(osascript -e "text returned of (display dialog \"Paste the value for $name. It goes into the map's .env file and is not shown anywhere.\" default answer \"\" with hidden answer with title \"NYC Giving Map\" buttons {\"Cancel\", \"Save\"} default button \"Save\")") || { echo "Cancelled, nothing changed."; exit 1; }
[[ -n "$secret" ]] || { echo "Empty, nothing changed."; exit 1; }

printf '%s=%s\n' "$name" "$secret" | python3 tools/env_write.py .env
echo "Saved $name to .env."
