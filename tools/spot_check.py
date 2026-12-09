"""Spot check (design section 8): draw live listings at random, open each link, look for its date and place.

    uv run python tools/spot_check.py --n 20 [--from https://nyc-giving-map.netlify.app]

With --from it checks what that address serves (the site's address, or its data/listings.json); without, the
last local build in site/data/.

Writes reports/spot-check-YYYY-MM-DD.md, one row per listing, with an empty note column for
Claude's reading of each miss. Standing shifts are left out of the draw: they are checked by hand.
"""

import argparse
import json
import random
import re
import sys
from datetime import date
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from givingmap.place import NOISE, SUFFIXES, _words  # noqa: E402
from givingmap.publish import USER_AGENT  # noqa: E402

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def date_forms(wall: str) -> list[str]:
    d = date.fromisoformat(wall[:10])
    month = MONTHS[d.month - 1]
    return [f"{month} {d.day}", f"{month[:3]} {d.day}", f"{month[:3]}. {d.day}", f"{d.month}/{d.day}", d.isoformat(),
            f"{d.day} {month}", f"{d.day} {month[:3]}"]


def place_words(listing: dict) -> set[str]:
    text = listing["neighborhood"] if listing["precision"] == "neighborhood" else (listing.get("where") or listing.get("neighborhood") or "")
    generic = set(SUFFIXES.values()) | NOISE
    return {w for w in _words(text.split(",")[0]) if w not in generic and len(w) > 2 or w[:1].isdigit()}


def page_text(url: str, http: httpx.Client) -> tuple[bool, str]:
    try:
        r = http.get(url, follow_redirects=True)
    except httpx.HTTPError as error:
        return False, f"{type(error).__name__}"
    if r.status_code >= 400:
        return False, f"HTTP {r.status_code}"
    soup = BeautifulSoup(r.text, "html.parser")
    return True, " ".join(soup.get_text(" ").split())


def load_listings(source: str | None, http: httpx.Client | None) -> list[dict]:
    """The listings to draw from, standing shifts left out."""
    if source:
        answer = http.get(source if source.endswith(".json") else f"{source.rstrip('/')}/data/listings.json")
        answer.raise_for_status()
        doc = answer.json()
    else:
        doc = json.loads((ROOT / "site/data/listings.json").read_text())
    return [l for l in doc["listings"] if l["source"] != "standing"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=20)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--from", dest="source", default=None, help="the map's address, to check what it serves")
    args = parser.parse_args()
    rows, passed = [], 0
    with httpx.Client(timeout=25, headers={"User-Agent": USER_AGENT}) as http:
        listings = load_listings(args.source, http)
        picked = random.Random(args.seed).sample(listings, min(args.n, len(listings)))
        for l in picked:
            ok, text = page_text(l["link"], http)
            low = text.lower()
            found_date = ok and any(f.lower() in low for f in date_forms(l["occurrences"][0]["start"]))
            words = place_words(l)
            found_place = ok and bool(words) and all(w in low for w in words)
            passed += ok and found_date and found_place
            rows.append(f"| [{l['title'][:60].replace('|', '/')}]({l['link']}) | {l['occurrences'][0]['start'][:10]} | "
                        f"{(l.get('where') or l.get('neighborhood') or '')[:40].replace('|', '/')} | {'yes' if ok else text} | "
                        f"{'yes' if found_date else 'no'} | {'yes' if found_place else 'no'} |  |")
    out = ROOT / "reports" / f"spot-check-{date.today().isoformat()}.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        f"# Spot check, {date.today().isoformat()}\n\n{passed} of {len(picked)} have a working link with the date and place found on the page "
        f"(target: 19 of 20).\n\n| Listing | Date | Place | Link works | Date found | Place found | Claude's note |\n|---|---|---|---|---|---|---|\n"
        + "\n".join(rows) + "\n"
    )
    print(f"{passed}/{len(picked)} -> {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
