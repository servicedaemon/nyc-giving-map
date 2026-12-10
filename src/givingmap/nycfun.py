"""Reading NYC Fun Events' public event file (nycfunevents.com/events.json).

Its terms welcome reuse of its feeds with a link back to the event, which every card is. The file lands in data/,
which git ignores, and is never republished: only the cards the map makes from it are.
"""

import json
import math
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

import httpx

from .listing import RawListing, ny_datetime, real_end
from .loitering import DESCRIPTION_LIMIT

FEED = "https://nycfunevents.com/events.json"
FILE = "nycfunevents.json"
SOURCE = "nycfunevents"
ETAG = "nycfunevents.etag"

# The file holds ~30,000 events a month, nearly all shows, parties and classes. Only an event whose title or
# description uses one of these words is read, which kept 556 of 30,728 (1.8%) on 2026-12-10, so Haiku reads
# hundreds a day instead of tens of thousands. A way to give that uses none of them is missed; Loitering's
# listings, all of which Haiku reads, don't pass through this filter.
MAYBE_GIVING = re.compile(
    r"volunteer|fund-?rais|benefit|charit|donat|\bdrives?\b|proceeds|raise[sd]? (?:money|funds)|\bcause\b"
    r"|non-?profit|mutual aid|pantry|soup kitchen|food bank|\bcoats?\b|\btoys?\b|blood|clean-?\s?up|tutor|mentor"
    r"|\bgala\b|auction|raffle|in support of|to support|supporting|give back|giving|service day|community service"
    r"|shelter|rescue",
    re.IGNORECASE)
# Its times are UTC: 623 of the events Loitering also lists start at the same minute (2026-12-10). 34 were 5 hours
# late, New York times labeled UTC, nearly all from a few nightlife venues' own calendars that sent nothing past the
# word filter; a card that is off is what Report a problem is for.
SEARCH_PAGE = re.compile(r"^https?://(?:www\.)?google\.[a-z.]+/search", re.IGNORECASE)


class Robots(Protocol):
    def check(self, url: str) -> str: ...


def fetch(dest: Path, http: httpx.Client, robots: Robots) -> Path:
    """The event file into dest, asking only for a newer copy than the one held. A refusal from the site's robots
    file, a failed download, or one that doesn't read as the event file raises and leaves the last copy."""
    verdict = robots.check(FEED)
    if verdict != "allowed":
        raise ValueError(f"nycfunevents.com's robots.txt check came back {verdict}")
    out, etag = dest / FILE, dest / ETAG
    headers = {"If-None-Match": etag.read_text().strip()} if out.exists() and etag.exists() else {}
    response = http.get(FEED, headers=headers)
    if response.status_code == 304 and out.exists():
        return out
    response.raise_for_status()
    doc = response.json()  # raises ValueError when it isn't JSON
    if not isinstance(doc, dict) or not isinstance(doc.get("venues"), list) or not all(
            isinstance(v, dict) and isinstance(v.get("events"), list) for v in doc["venues"]):
        raise ValueError("NYC Fun Events' file didn't read as a list of venues with events")
    dest.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".json.part")
    try:
        tmp.write_bytes(response.content)
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    if tag := response.headers.get("etag"):
        etag.write_text(tag)
    else:
        etag.unlink(missing_ok=True)  # the old tag names a copy that is gone
    return out


def _pin(event: dict) -> tuple[float, float] | None:
    try:
        pin = float(event["lat"]), float(event["lng"])
    except (KeyError, TypeError, ValueError):
        return None
    return pin if all(map(math.isfinite, pin)) else None


def _location(event: dict) -> str | None:
    """Venue and address, as the source gives them. A venue it marks unknown is the organizing group's name."""
    if event.get("venue_unknown") is True:
        return None
    venue = (event.get("venue") or "").strip()
    address = ", ".join(line.strip() for line in (event.get("address") or "").splitlines() if line.strip())
    if venue and address and venue not in address:
        return f"{venue}, {address}"
    return address or venue or None


def read_new(path: Path, seen: set[str], window_days: int = 28, *, now: datetime) -> list[RawListing]:
    """Events that could be a way to give, starting from a day ago to window_days ahead or still running, whose
    link is an event's own page and not in seen. One per link and start: the one with the longest description."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    first, last = now - timedelta(days=1), now + timedelta(days=window_days)
    found: dict[tuple[str, datetime], RawListing] = {}
    for venue in doc["venues"]:
        for event in venue["events"]:
            if not isinstance(event, dict):
                continue
            url, title, text = (value if isinstance(value := event.get(key), str) else ""
                                for key in ("url", "name", "description"))
            title, description = title.strip(), text[:DESCRIPTION_LIMIT] or None
            start = ny_datetime(event.get("date"))
            end = ny_datetime(event.get("end"))  # kept as the source says it, like Loitering's; run reads it
            if (not url.startswith(("https://", "http://")) or SEARCH_PAGE.match(url) or url in seen or not title
                    or start is None or not (first <= start <= last or (start < now and (running := real_end(start, end)) and running > now))
                    or not MAYBE_GIVING.search(f"{title} {description or ''}")):
                continue
            raw = RawListing(url=url, title=title, description=description, start=start, end=end,
                             location=_location(event), source=SOURCE, page=None, pin=_pin(event))
            held = found.get((url, start))
            if held is None or len(description or "") > len(held.description or ""):
                found[(url, start)] = raw
    return sorted(found.values(), key=lambda r: (r.start, r.url))
