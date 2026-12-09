"""Venues our sources name without an address, and where they are.

registry/venues.toml is kept by hand: each entry's address was confirmed by a person.
OpenStreetMap can suggest addresses for the names nothing could place (suggest-venues),
but a suggestion only goes on the list after Ava confirms it; nothing is placed from it directly.
"""

import html
import re
import time
import tomllib
import unicodedata
from collections.abc import Callable, Iterable
from pathlib import Path

import httpx

NOMINATIM = "https://nominatim.openstreetmap.org/search"
# west, north, east, south: the five boroughs and a little around them.
NYC_BOX = "-74.26,40.92,-73.70,40.49"
NOMINATIM_PAUSE = 1.1  # the OpenStreetMap policy allows one request a second


def venue_key(name: str) -> str:
    """A venue name with case, accents, quotes, entities and punctuation removed: "Liz’s Café & Bar" -> "lizs cafe and bar"."""
    text = "".join(c for c in unicodedata.normalize("NFKD", html.unescape(name)) if not unicodedata.combining(c))
    text = text.lower().replace("’", "'").replace("‘", "'").replace("'", "").replace("&", " and ")
    return " ".join(re.findall(r"[a-z0-9]+", text))


def load_venues(path: Path) -> dict[str, str]:
    """Each venue's name (and any other names it goes by), as venue_key, to its address."""
    if not path.exists():
        return {}
    with path.open("rb") as f:
        entries = tomllib.load(f).get("venue", [])
    venues: dict[str, str] = {}
    for entry in entries:
        name, address = entry.get("name"), entry.get("address")
        if not (isinstance(name, str) and name.strip() and isinstance(address, str) and address.strip()):
            raise ValueError(f"venues.toml: every venue needs a name and an address ({entry})")
        for other in [name, *entry.get("also", [])]:
            key = venue_key(other)
            if key in venues:
                raise ValueError(f"venues.toml: {other!r} is listed twice")
            venues[key] = address.strip()
    return venues


def venue_for(name: str | None, venues: dict[str, str]) -> str | None:
    """The listed address of a venue, matched by name however it is spelled."""
    return venues.get(venue_key(name)) if name else None


def nominatim(name: str, http: httpx.Client) -> list[dict]:
    response = http.get(NOMINATIM, params={"q": name, "format": "jsonv2", "addressdetails": 1, "limit": 3,
                                           "viewbox": NYC_BOX, "bounded": 1})
    response.raise_for_status()
    return response.json()


def _address(found: dict) -> str:
    """An OpenStreetMap result as a street address, or its full name when it has no house number."""
    a = found.get("address") or {}
    street = " ".join(p for p in (a.get("house_number"), a.get("road")) if p)
    borough = a.get("suburb") or a.get("city_district") or a.get("city")
    if not (a.get("house_number") and street):
        return found.get("display_name") or ""
    return ", ".join(p for p in (street, borough, " ".join(p for p in ("NY", a.get("postcode")) if p)) if p)


Pin = tuple[float, float]


def suggest(held: Iterable[tuple[str | None, Pin | None]], venues: dict[str, str], ask: Callable[[str], list[dict]],
            cache: dict, where_is: Callable[[Pin], dict | None] = lambda pin: None,
            pause: Callable[[], None] = lambda: time.sleep(NOMINATIM_PAUSE)) -> list[dict]:
    """For each venue an unplaced listing names: OpenStreetMap's guesses, and where the calendar it came from
    is based (from the source's pin), for a person to confirm.

    held is each unplaced listing's (venue name or None, pin or None).
    """
    out, asked = [], set()
    for name, pin in held:
        key = venue_key(name or "")
        if not key or key in venues or key in asked:
            continue
        asked.add(key)
        if key not in cache:
            pause()
            cache[key] = [{"name": f.get("name") or "", "address": _address(f), "lat": float(f["lat"]),
                           "lon": float(f["lon"])} for f in ask(name)]
        out.append({"name": name, "found": cache[key], "calendar": where_is(tuple(pin)) if pin else None})
    return out


def report(suggestions: list[dict], day: str) -> str:
    """The suggestions as a page to read: one name at a time, what OpenStreetMap thinks it is."""
    lines = [f"# Venue suggestions, {day}", "",
             "Places our sources name without an address, and what OpenStreetMap suggests for each.",
             "Nothing here is on the map. A venue goes on the list (registry/venues.toml) only once a person confirms it.",
             "Where a calendar is based is where the group that posted it is; the event is often there, not always.",
             "Suggestions from OpenStreetMap, © OpenStreetMap contributors.", ""]
    for s in suggestions:
        lines.append(f"## {s['name']}")
        if not s["found"]:
            lines.append("OpenStreetMap has no place by this name in the city.")
        elif len(s["found"]) > 1:
            lines.append("More than one place has this name:")
        for f in s["found"]:
            lines.append(f"- {f['name'] or s['name']}: {f['address']}")
        if calendar := s.get("calendar"):
            hood = f" ({calendar['neighborhood']})" if calendar.get("neighborhood") else ""
            lines.append(f"- The calendar it came from is based at {calendar['label']}{hood}")
        lines.append("")
    return "\n".join(lines)
