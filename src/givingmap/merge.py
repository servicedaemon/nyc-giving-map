"""One pin per real thing: repeated shifts share a pin, and the same event listed twice shows once."""

import math
import re
from dataclasses import replace

from .listing import Listing

SHIFT_NUMBER = re.compile(r"(?i)\bshift\s+\w+\s*:\s*")
NEARBY_METERS = 150
SHARED_WORDS = 0.5
STOP = {"a", "an", "the", "and", "of", "at", "for", "in", "on", "to", "with", "&"}


def clean_title(title: str) -> str:
    return " ".join(SHIFT_NUMBER.sub("", title).split())


def _words(title: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", title.lower())) - STOP


def _meters(a: Listing, b: Listing) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a.place.lat, a.place.lon, b.place.lat, b.place.lon))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def _fuller(a: Listing, b: Listing) -> Listing:
    return b if b.filled() > a.filled() else a


def _repeat_key(listing: Listing) -> tuple:
    """Dates of one series: the source's own title at one place. The model words a group or title
    differently from date to date ("All Souls NYC", "All Souls Church"), so its wording is the fallback."""
    where = (round(listing.place.lat, 3), round(listing.place.lon, 3))
    if listing.series:
        return (listing.tab, "series", clean_title(listing.series).lower(), *where)
    return (listing.tab, (listing.group or "").lower(), clean_title(listing.title).lower(), *where)


def _join(group: list[Listing]) -> Listing:
    """The fullest listing of the group, with every date and filter any of them has."""
    keep = group[0]
    for other in group[1:]:
        keep = _fuller(keep, other)
    by_start = {}
    for o in (o for l in group for o in l.occurrences):
        if o.start not in by_start or by_start[o.start].end is None:  # one start once, with its end if any copy has it
            by_start[o.start] = o
    occurrences = tuple(sorted(by_start.values(), key=lambda o: o.start))
    filters = tuple(dict.fromkeys(f for l in group for f in l.filters))
    members = tuple(dict.fromkeys(m for l in group for m in l.members))
    return replace(keep, title=clean_title(keep.title), occurrences=occurrences, filters=filters, members=members)


def _same_event(a: Listing, b: Listing) -> bool:
    if a.tab != b.tab or a.place.precision != b.place.precision or _meters(a, b) > NEARBY_METERS:
        return False
    if a.group and b.group and a.group.lower() != b.group.lower():  # two named groups are two things
        return False
    if not {o.start.date() for o in a.occurrences} & {o.start.date() for o in b.occurrences}:
        return False
    wa, wb = _words(a.title), _words(b.title)
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) >= SHARED_WORDS


def merge(listings: list[Listing]) -> list[Listing]:
    """Join repeats (same group, title without shift numbers, place), then drop same-day duplicates."""
    groups: dict[tuple, list[Listing]] = {}
    for listing in listings:
        groups.setdefault(_repeat_key(listing), []).append(listing)
    joined = [_join(g) for g in groups.values()]

    kept: list[Listing] = []
    for listing in joined:
        for i, other in enumerate(kept):
            if _same_event(listing, other):
                kept[i] = _join([other, listing])
                break
        else:
            kept.append(listing)
    return sorted(kept, key=lambda l: (l.occurrences[0].start.isoformat() if l.occurrences else "", l.id))
