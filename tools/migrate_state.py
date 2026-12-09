#!/usr/bin/env python3
"""One-time: rewrite stage 1's link records to stage 2's shape. Usage: tools/migrate_state.py data/

links.json: {"ok", "checked"} becomes {"state", "checked", "last_ok"}. A link stage 1 called broken may only have
refused the bot, so it becomes "unconfirmed" and the next run checks it again.
group-checks.json: "link_ok" becomes "link_state". Records already in the new shape are left alone.
"""

import json
import sys
from pathlib import Path


def migrate(data: Path) -> None:
    links_path, groups_path = data / "links.json", data / "group-checks.json"
    if links_path.exists():
        links = json.loads(links_path.read_text())
        for url, entry in links.items():
            if "ok" in entry and "state" not in entry:
                ok = entry["ok"]
                links[url] = {"state": "ok" if ok else "unconfirmed", "checked": entry.get("checked"),
                              "last_ok": entry.get("checked") if ok else None}
        links_path.write_text(json.dumps(links, ensure_ascii=False, indent=1) + "\n")
    if groups_path.exists():
        checks = json.loads(groups_path.read_text())
        for g in checks.get("groups", []):
            if "link_ok" in g:
                g["link_state"] = "ok" if g.pop("link_ok") else "unconfirmed"
        groups_path.write_text(json.dumps(checks, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    migrate(Path(sys.argv[1]))
