"""The checks a listing passes before it goes live (design 4c, step 5). Anything else is held."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal
from urllib.parse import urlsplit

import httpx

from .listing import Decision, Place, RawListing, start_and_end
from .loitering import SCHOOL_EVENT_GONE, SCHOOL_EVENT_PATH
from .sort.prompts import listing_text

USER_AGENT = "NYCGivingMap/0.2 (+https://artofservice.nyc/giving-map/about.html)"
NO_PLACE = "no place"  # the reason a listing is held when nothing could place it (read by suggest-venues)
# Quotes are often several short pieces joined by an ellipsis or a semicolon.
PIECES = re.compile(r"\.\.\.|…|;\s")
QUOTED = re.compile(r'"([^"]+)"')


@dataclass(frozen=True)
class Verdict:
    live: bool
    reason: str | None


HELD = lambda reason: Verdict(False, reason)  # noqa: E731
LIVE = Verdict(True, None)


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")
    return " ".join(text.split())


def quote_in(quote: str, source: str) -> bool:
    """Every piece of the quote (split at ellipses and semicolons) appears in the source, ignoring case and spacing."""
    plain = _plain(quote)
    # Several quotes in quotation marks ('"a" and "b"', 'Title: "a"'): check each quoted piece.
    pieces = QUOTED.findall(plain) or PIECES.split(plain)
    pieces = [p.strip(" \"'") for p in pieces]
    pieces = [p for p in pieces if p]
    return bool(pieces) and all(p in source for p in pieces)


def ends_at(raw: RawListing, decision: Decision) -> datetime | None:
    """When the listing is over. With no end, it lasts the day it starts on (a midnight start means no time was listed)."""
    start, end = start_and_end(raw, decision)
    if end is not None:
        return end
    if start is None:
        return None
    return datetime.combine(start.date() + timedelta(days=1), time(0, 0), tzinfo=start.tzinfo)


def current_pairs(pair_jsons, now: datetime) -> list[tuple[RawListing, Decision]]:
    """Saved (raw, decision) pairs whose listing isn't over yet: what a day's run gets from the inbox and entries."""
    pairs = []
    for raw_json, decision_json in pair_jsons:
        raw, decision = RawListing.from_json(raw_json), Decision.from_json(decision_json)
        end = ends_at(raw, decision)
        if end is not None and end >= now:
            pairs.append((raw, decision))
    return pairs


def gate(raw: RawListing, decision: Decision, place: Place | None, link_problem: str | None, now: datetime) -> Verdict:
    if not decision.in_nyc:
        return HELD("not in NYC")
    end = ends_at(raw, decision)
    if end is None or end < now:
        return HELD("over")
    ev = decision.evidence
    if not ev.date or not ev.place:
        return HELD("unsupported date or place")
    # Exactly what the model was shown: the source's text with its labelled fields ("Starts: ...").
    source = _plain(listing_text(raw))
    if not all(quote_in(q, source) for q in (ev.kind, ev.date, ev.place) if q):
        return HELD("quote not in source")
    if place is None:
        return HELD(NO_PLACE)
    if link_problem:
        return HELD(link_problem)
    return LIVE


LinkState = Literal["ok", "dead", "unconfirmed"]
GRACE = timedelta(days=7)  # how long a link that worked may refuse the bot before its listing is held


def link_state(url: str, client: httpx.Client) -> LinkState:
    """ok under 400 (HEAD first, then GET for sites that refuse HEAD); dead for 404 or 410; anything else (401,
    403, 429, 5xx, timeouts, a name that doesn't resolve) is unconfirmed: from a data center, many sites refuse
    every bot, so a refusal says nothing about the link, and an offline Mac or a flaky resolver can't tell a gone
    domain from a blip. A link that worked in the last 7 days rides out either. A school event page is read too:
    it answers 200 once the school deletes the event."""
    state = _answer_state(url, client)
    if state != "ok" or urlsplit(url).path != SCHOOL_EVENT_PATH:
        return state
    try:
        return "dead" if SCHOOL_EVENT_GONE in client.get(url, follow_redirects=True).text else "ok"
    except httpx.HTTPError:
        return "unconfirmed"


def _answer_state(url: str, client: httpx.Client) -> LinkState:
    try:
        response = client.head(url, follow_redirects=True)
        if response.status_code < 400:
            return "ok"
        with client.stream("GET", url, follow_redirects=True) as response:
            status = response.status_code
    except httpx.HTTPError:
        return "unconfirmed"
    if status < 400:
        return "ok"
    return "dead" if status in (404, 410) else "unconfirmed"


def link_problem(entry: dict, today: date) -> str | None:
    """Why a listing is held for its link, from links.json: none when it works, or when it refuses the bot but
    worked within the last 7 days."""
    if entry.get("state") == "ok":
        return None
    if entry.get("state") == "dead":
        return "dead link"
    last_ok = entry.get("last_ok")
    if last_ok and today - date.fromisoformat(last_ok) <= GRACE:
        return None
    return "link unconfirmed"


def http_client() -> httpx.Client:
    return httpx.Client(timeout=20, headers={"User-Agent": USER_AGENT})
