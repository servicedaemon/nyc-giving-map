"""Putting listings on the map, and refusing to when the match is only a lookalike.

NYC's GeoSearch always answers with some NYC place, at the same confidence
whether it found the address or a namesake ("Sunset Center, Carmel, California"
comes back as Sunset Play Center in Brooklyn). So a match is accepted only when
the returned label says the same thing as the query.

When the address is only a venue's name, the hand-kept venue list (registry/venues.toml) can place it.
An address with a street is placed by that street, unless the list names that whole address.
The source's own pin never does: Loitering pins every event of a calendar where the calendar's group
is based, so it is shown to a person as a hint (suggest-venues), not used as the event's place.
"""

import csv
import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import httpx

from .listing import Decision, Place
from .venues import venue_for

GEOSEARCH = "https://geosearch.planninglabs.nyc/v2/search"
REVERSE = "https://geosearch.planninglabs.nyc/v2/reverse"
# A point is described only this close to an address the city knows (inside the city it is a few meters;
# in Hoboken or Yonkers the nearest NYC address is kilometers away and the borough is blank).
NEAR_KM = 0.2

SUFFIXES = {"ave": "avenue", "av": "avenue", "st": "street", "blvd": "boulevard", "rd": "road", "pl": "place",
            "pkwy": "parkway", "dr": "drive", "ln": "lane", "ct": "court", "sq": "square", "hwy": "highway",
            "e": "east", "w": "west", "n": "north", "s": "south", "bway": "broadway"}
# Words that say nothing about which place it is: the city, boroughs, country, joiners.
NOISE = {"nyc", "ny", "new", "york", "city", "brooklyn", "manhattan", "queens", "bronx", "the", "staten", "island",
         "usa", "us", "united", "states", "at", "of", "and", "in", "on", "si", "bk"}
# Street-type and direction words, which say nothing about which street it is.
# They don't name the street, but a label must keep them: 7 Street is not 7 Avenue, East 20 is not West 20.
DIRECTIONS = {"east", "west", "north", "south"}
GENERIC = {"avenue", "street", "boulevard", "road", "place", "parkway", "drive", "lane", "court", "highway"} | DIRECTIONS
SHARE = 0.6
# GeoSearch ranks "18 Bleecker Street" in Brooklyn and in Manhattan the same, so several answers are kept.
CANDIDATES = 5
ZIP_BOROUGH = {"100": "Manhattan", "101": "Manhattan", "102": "Manhattan", "103": "Staten Island", "104": "Bronx",
               "112": "Brooklyn", "111": "Queens", "113": "Queens", "114": "Queens", "116": "Queens"}
# 110xx is mostly Nassau County; these two are the Queens side of the line.
QUEENS_110 = {"11004", "11005"}
STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NC ND "
             "OH OK OR PA PR RI SC SD TN TX UT VT VA WA WV WI WY".split())
STATE_AT_END = re.compile(r",\s*([a-z]{2})\.?(?:\s+\d{5}(?:-\d{4})?)?\s*(?:,\s*(?:usa?|united states))?\s*$", re.I)
STREET_AFTER = r"\s+(?:avenue|ave|av|street|st|boulevard|blvd|road|rd|place|pl|parkway|pkwy|drive|dr|expressway|expy|bridge|terrace)\b"
BOROUGH_NAMES = {"manhattan": "Manhattan", "brooklyn": "Brooklyn", "queens": "Queens", "bronx": "Bronx",
                 "staten island": "Staten Island"}
BOROUGHS = frozenset(BOROUGH_NAMES.values())
# A part of an address that starts with a house number and a street: "802 Broadway", not a lone ZIP.
STREET_PART = re.compile(r"\d+[a-z]?(?:-\d+)?\s+[a-z]", re.I)


class Hit(NamedTuple):
    lat: float
    lon: float
    label: str
    neighborhood: str | None


def _words(text: str) -> list[str]:
    words = re.findall(r"\d+(?:-\d+)?|[a-z]+", text.lower().replace("’", "'").replace("'", ""))
    # Ordinals: "3rd" is read as "3" then "rd"; drop the ending before "rd" can become "road".
    words = [w for i, w in enumerate(words) if not (w in {"st", "nd", "rd", "th"} and i and words[i - 1][-1:].isdigit())]
    # A Queens number's second part is written padded or not: "58-2" is the city's "58-02".
    words = [re.sub(r"^(\d+)-0+(?=\d)", r"\1-", w) for w in words]
    return [SUFFIXES.get(w, w) for w in words]


def _is_zip(word: str) -> bool:
    return bool(re.fullmatch(r"1[01]\d{3}", word))


def _houses(words: list[str]) -> list[tuple[str, list[str], list[str]]]:
    """Each house number in the query, with its street's naming words and its type and direction words.

    Every number is tried, not just the first: "P.S. 5 - The Huguenot School, 348 Deisius Street"
    names a school before it gives the address.
    """
    found = []
    for i, w in enumerate(words):
        if not w[0].isdigit() or _is_zip(w):
            continue
        names, kinds = [], []
        for nxt in words[i + 1:i + 5]:
            if nxt in NOISE or _is_zip(nxt):
                break
            (kinds if nxt in GENERIC else names).append(nxt)
            if names and nxt in GENERIC - DIRECTIONS:  # "Street" ends the street's name
                break
        if names:
            found.append((w, names, kinds))
    return found


def _same_street(number: str, names: list[str], kinds: list[str], label: list[str]) -> bool:
    if number not in label or not all(k in label for k in kinds):
        return False
    if all(n[0].isdigit() for n in names):  # a numbered street is named by its numbers
        return all(n in label for n in names)
    return any(n in label for n in names if not n[0].isdigit())


def _distinct(words: list[str]) -> set[str]:
    return {w for w in words if w not in NOISE and not _is_zip(w)}


def accept_match(query: str, label: str) -> bool:
    """True only when the geocoder's label names the same place as the query."""
    q, name = _words(query), _words(label.split(",")[0])
    houses = _houses(q)
    if houses:
        return any(_same_street(number, names, kinds, name) for number, names, kinds in houses)
    q_set, name_set = _distinct(q), _distinct(name)
    if not q_set or not name_set:
        return False
    # Most of the query's words are in the label, and the label adds none of its own:
    # a lookalike always adds or swaps a word ("Sunset Center" -> "Sunset Play Center").
    return name_set <= q_set and len(q_set & name_set) / len(q_set) >= SHARE


def geosearch(text: str, client: httpx.Client | None = None) -> dict:
    http = client or httpx.Client(timeout=20)
    response = http.get(GEOSEARCH, params={"text": text, "size": CANDIDATES})
    return _json(response)


def reverse(lat: float, lon: float, client: httpx.Client | None = None) -> dict:
    http = client or httpx.Client(timeout=20)
    response = http.get(REVERSE, params={"point.lat": lat, "point.lon": lon, "size": 1})
    return _json(response)


def _json(response: httpx.Response) -> dict:
    """GeoSearch's answer. A busy page in place of JSON is an HTTP error like any other, so the listing is held
    for no place and nothing is cached."""
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as error:
        raise httpx.DecodingError(f"GeoSearch answered with something other than JSON: {error}", request=response.request) from error


def _zips(address: str) -> list[str]:
    """ZIP codes: a five-digit number that ends its part of the address (a house number never does)."""
    return [m.group(1) for part in address.split(",") if (m := re.search(r"\b(\d{5})(?:-\d{4})?\s*$", part.strip()))]


def _zip_borough(zip_code: str) -> str | None:
    return "Queens" if zip_code in QUEENS_110 else ZIP_BOROUGH.get(zip_code[:3])


def outside_nyc(address: str) -> bool:
    """True when the address itself says it is elsewhere: a ZIP outside the five boroughs, or another state."""
    zips = _zips(address)
    if zips and not any(_zip_borough(z) for z in zips):
        return True
    state = STATE_AT_END.search(address)
    if state and state.group(1).upper() in STATES - {"NY"}:
        return True
    return bool(re.search(r"\b(?:new jersey|connecticut)\b", address.lower()))


def named_borough(address: str) -> str | None:
    """The borough an address names, by its ZIP code or by name; "New York, NY" is the post office's Manhattan.

    A borough word that names a street ("67 Manhattan Ave, Brooklyn") is not the borough, and the last
    borough named wins, since the borough comes after the street.
    """
    text = address.lower()
    boroughs = [b for z in _zips(text) if (b := _zip_borough(z))]
    if boroughs:
        return boroughs[-1]
    named = [(m.start(), borough) for name, borough in BOROUGH_NAMES.items()
             for m in re.finditer(rf"\b{name}\b(?!{STREET_AFTER})", text)]
    if named:
        return max(named)[1]
    return "Manhattan" if re.search(r"\bnew york\b", text) else None


def _street_part(address: str) -> str | None:
    """The address from its first street on, when a name comes first: "Grace Church, 802 Broadway, ..."."""
    parts = [p.strip() for p in address.split(",")]
    for i, part in enumerate(parts[1:], 1):
        if STREET_PART.match(part):
            return ", ".join(parts[i:])
    return None


def _candidates(text: str, fetch: Callable[[str], dict], cache: dict) -> list[dict]:
    key = " ".join(text.lower().split())
    if not isinstance(cache.get(key), list):  # never asked, or asked when only the first answer was kept
        candidates = []
        for feature in fetch(text).get("features") or []:
            lon, lat = feature["geometry"]["coordinates"][:2]
            props = feature.get("properties") or {}
            candidates.append({"lat": lat, "lon": lon, "label": props.get("label") or "",
                               "neighborhood": props.get("neighbourhood"), "borough": props.get("borough")})
        cache[key] = candidates  # only after GeoSearch answered: a timeout is asked again next run
    return cache[key]


def geocode(address: str, fetch: Callable[[str], dict], cache: dict) -> Hit | None:
    """The address's point and label, or None when GeoSearch finds only a lookalike or can't tell which borough.

    A venue's name before the street makes GeoSearch answer with places of that name, so when the
    whole address fails, the part from the street on is asked again.
    """
    if outside_nyc(address):
        return None
    borough = named_borough(address)
    for text in dict.fromkeys(t for t in (address, _street_part(address)) if t):
        found = [c for c in _candidates(text, fetch, cache) if accept_match(text, c["label"])]
        if borough:
            found = [c for c in found if c["borough"] == borough]
        if found:
            if len({c["borough"] for c in found}) > 1:  # the same address in two boroughs: asking again can't say which
                return None
            c = found[0]
            return Hit(c["lat"], c["lon"], c["label"], c["neighborhood"])
    return None


def venue_name(address: str | None) -> str | None:
    """The venue an address names when it gives no street: "Trinity Commons", "Woodbine" from "Woodbine, Bushwick".

    An address with a street of its own is placed by that street, never by a venue list.
    """
    parts = [p.strip() for p in (address or "").split(",")]
    if any(STREET_PART.match(p) for p in parts):
        return None
    return parts[0] if _distinct(_words(parts[0])) else None  # "Brooklyn" or "New York" alone is no venue


def listed_venue(address: str | None, venues: dict[str, str]) -> str | None:
    """The hand-kept list's address for an address it lists whole, so a generic room name can be listed with its
    school ("Main Building Cafeteria and Annex Lobby, P.S. / I.S. 30 - ...") and a street the city doesn't know
    with its venue ("Trans-Pecos, 9-15 Wyckoff Ave, ..."); else for a venue-only address, by its name.
    A venue's name alone never replaces a street the address gives."""
    name = venue_name(address)
    return venue_for(address, venues) or (venue_for(name, venues) if name else None)


def in_city(lat: float, lon: float, look_up: Callable[[float, float], dict], cache: dict) -> dict | None:
    """The city's nearest address to a point, with its borough and neighborhood, when the point is in a borough."""
    key = f"point:{lat:.5f},{lon:.5f}"
    if not isinstance(cache.get(key), dict):
        features = look_up(lat, lon).get("features") or []
        props = (features[0].get("properties") or {}) if features else {}
        cache[key] = {"label": props.get("label"), "borough": props.get("borough"),
                      "neighborhood": props.get("neighbourhood"), "km": props.get("distance")}
    found = cache[key]
    if found["borough"] in BOROUGHS and found["km"] is not None and found["km"] <= NEAR_KM:
        return found
    return None


def load_neighborhoods(path: Path) -> dict[str, tuple[float, float]]:
    """Neighborhood centers by name, from Loitering NYC's public list (its event counts are not read)."""
    if not path.exists():
        raise SystemExit(f"{path} is missing: `run` and `daily` download it from Loitering NYC's public site.")
    with path.open(encoding="utf-8") as f:
        return {row["neighborhood"]: (float(row["lat"]), float(row["lon"])) for row in csv.DictReader(f)}


def _neighborhood(name: str | None, neighborhoods: dict[str, tuple[float, float]]) -> tuple[str, tuple[float, float]] | None:
    if not name:
        return None
    wanted = " ".join(name.lower().split())
    for known, center in neighborhoods.items():
        if known.lower() == wanted:
            return known, center
    return None


def place_for(decision: Decision, fetch: Callable[[str], dict], cache: dict,
              neighborhoods: dict[str, tuple[float, float]], venues: dict[str, str] | None = None) -> Place | None:
    """The address's point (or its venue's, from the hand-kept list); else the named neighborhood's center,
    marked as such; else nothing."""
    address = decision.address
    if not decision.in_nyc or (address and outside_nyc(address)):
        return None
    if address:
        for text in dict.fromkeys(t for t in (listed_venue(address, venues or {}), address) if t):
            hit = geocode(text, fetch, cache)
            if hit:
                return Place(hit.lat, hit.lon, "address", decision.neighborhood or hit.neighborhood)
    found = _neighborhood(decision.neighborhood, neighborhoods)
    if found:
        name, (lat, lon) = found
        return Place(lat, lon, "neighborhood", name)
    return None
