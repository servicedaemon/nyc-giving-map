"""The shapes a listing takes on its way to the map.

RawListing: what a source said. Decision: what the AI made of it, validated here
at the boundary. Place: where it goes on the map. Listing: what the page shows.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal, get_args
from zoneinfo import ZoneInfo

from .taxonomy import KIND_TO_TAB, OLD_DRIVE_FILTERS, filter_keys

NY = ZoneInfo("America/New_York")

Kind = Literal["volunteer", "fundraiser", "drive", "help_for_recipients", "not_giving"]
KINDS: frozenset[str] = frozenset(get_args(Kind))
CONFIDENCE = ("high", "medium", "low")
ALL_DATED_FILTERS = frozenset().union(*(filter_keys(tab) for tab in KIND_TO_TAB.values()))


def ny_datetime(value: object) -> datetime | None:
    """A New York date-time from an ISO string; naive times are New York wall time.

    Returns None for a missing or unreadable value, or anything but a string or a datetime (a page's own event
    data can hold a list or a number): a date the source doesn't state clearly is left blank, never guessed.
    """
    if not isinstance(value, (str, datetime)) or value == "":
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    return value.replace(tzinfo=NY) if value.tzinfo is None else value.astimezone(NY)


def _text(value) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return value or None


# A model told to leave unstated facts blank still sometimes writes the gap down ("sign-up not stated"), and the
# card would show that note to visitors (seen live 2026-12-10). The note's clause goes; the facts beside it stay.
# "Not provided" and "not available" stay off the list: "tools not provided" is a fact a listing states.
_NOTE = re.compile(r"\b(?:not|none)\s+(?:\w+\s+)?(?:stated|specified|mentioned|listed|indicated|disclosed|noted|known|clear)\b"
                   r"|\bno\s+(?:[\w-]+\s+)?(?:info|information|details|mention)\b"
                   r"|\bunspecified\b|\bunknown\b|\bunclear\b|^(?:n/?a|none)\W*$", re.IGNORECASE)
_ASIDE = re.compile(r"\s*\([^()]*\)")
_CLAUSE_END = re.compile(r"(?<=[;.,])\s+")


def _stated(value) -> str | None:
    """A visitor-facing line with any note about what the listing left out taken away; None if nothing else is left."""
    text = _text(value)
    if text is None:
        return None
    text = _ASIDE.sub(lambda aside: "" if _NOTE.search(aside.group()) else aside.group(), text)
    kept = " ".join(clause for clause in _CLAUSE_END.split(text) if not _NOTE.search(clause)).strip()
    if kept.endswith((";", ",")):
        kept = kept[:-1] + "."
    return kept or None


def real_end(start: datetime | None, end: datetime | None) -> datetime | None:
    """The end as a person would say it.

    An end no later than the start ("1:30 to 1:30") means the source gave no end. A whole day
    (midnight to midnight, or 12 AM to 11:59 PM) is a day with no time listed, which is also no end;
    several whole days end at 11:59 PM on the last of them.
    """
    if not (start and end):
        return end
    if end <= start:
        return None
    if start.time() == time(0, 0) and end.time() in (time(0, 0), time(23, 59), time(23, 59, 59)):
        last = (end - timedelta(minutes=1)).date() if end.time() == time(0, 0) else end.date()
        return None if last == start.date() else datetime.combine(last, time(23, 59), tzinfo=end.tzinfo)
    return end


def start_and_end(raw: "RawListing", decision: "Decision") -> tuple[datetime | None, datetime | None]:
    """When it happens: the source's own structured dates when it has them, else the model's."""
    start = raw.start or decision.start
    return start, real_end(start, raw.end or decision.end)


@dataclass(frozen=True)
class RawListing:
    url: str
    title: str
    description: str | None
    start: datetime | None
    end: datetime | None
    location: str | None
    source: str
    # The page a visitor opens, when url (the listing's identity) is a calendar feed that would download a file.
    page: str | None = None
    # The source's own point (latitude, longitude): where the calendar's group is based, which is not always
    # where the event is. A hint for suggest-venues, never a place. Not part of content_hash.
    pin: tuple[float, float] | None = None

    @property
    def link(self) -> str:
        return self.page or self.url

    def to_json(self) -> dict:
        return {"url": self.url, "title": self.title, "description": self.description, "start": wall(self.start),
                "end": wall(self.end), "location": self.location, "source": self.source, "page": self.page,
                "pin": list(self.pin) if self.pin else None}

    @classmethod
    def from_json(cls, d: dict) -> "RawListing":
        return cls(url=d["url"], title=d["title"], description=d.get("description"), start=ny_datetime(d.get("start")),
                   end=ny_datetime(d.get("end")), location=d.get("location"), source=d["source"], page=d.get("page"),
                   pin=tuple(d["pin"]) if d.get("pin") else None)

    def content_hash(self) -> str:
        parts = (self.title, self.description, self.start, self.end, self.location)
        text = "\x1f".join("" if p is None else (p.isoformat() if isinstance(p, datetime) else str(p)) for p in parts)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Evidence:
    kind: str
    date: str | None
    place: str | None


@dataclass(frozen=True)
class Decision:
    kind: Kind
    in_nyc: bool
    runs_food_program: bool
    filters: tuple[str, ...]
    title: str
    group: str | None
    start: datetime | None
    end: datetime | None
    address: str | None
    neighborhood: str | None
    what_helps: str | None
    who_can_come: str | None
    evidence: Evidence
    confidence: Literal["high", "medium", "low"]

    @property
    def tab(self) -> str | None:
        return KIND_TO_TAB.get(self.kind)

    @classmethod
    def from_json(cls, d: dict) -> "Decision":
        kind = d.get("kind")
        if kind not in KINDS:
            raise ValueError(f"unknown kind: {kind!r}")
        filters = tuple(new for f in d.get("filters") or () if (new := OLD_DRIVE_FILTERS.get(f, f)))
        unknown = [f for f in filters if f not in ALL_DATED_FILTERS]
        if unknown:
            raise ValueError(f"unknown filter: {unknown}")
        tab = KIND_TO_TAB.get(kind)
        # A filter from another kind's list is dropped, not trusted.
        filters = tuple(dict.fromkeys(f for f in filters if f in filter_keys(tab))) if tab else ()
        confidence = d.get("confidence")
        if confidence not in CONFIDENCE:
            raise ValueError(f"unknown confidence: {confidence!r}")
        ev = d.get("evidence") or {}
        start = ny_datetime(d.get("start"))
        end = real_end(start, ny_datetime(d.get("end")))
        return cls(
            kind=kind,
            in_nyc=bool(d.get("in_nyc")),
            runs_food_program=bool(d.get("runs_food_program")),
            filters=filters,
            title=_stated(d.get("title")) or "",  # empty: run.py shows the source's own title
            group=_stated(d.get("group")),
            start=start,
            end=end,
            address=_stated(d.get("address")),
            neighborhood=_stated(d.get("neighborhood")),
            what_helps=_stated(d.get("what_helps")),
            who_can_come=_stated(d.get("who_can_come")),
            evidence=Evidence(_text(ev.get("kind")) or "", _text(ev.get("date")), _text(ev.get("place"))),
            confidence=confidence,
        )

    def to_json(self) -> dict:
        return {
            "kind": self.kind, "in_nyc": self.in_nyc, "runs_food_program": self.runs_food_program,
            "filters": list(self.filters), "title": self.title, "group": self.group,
            "start": self.start.isoformat() if self.start else None,
            "end": self.end.isoformat() if self.end else None,
            "address": self.address, "neighborhood": self.neighborhood,
            "what_helps": self.what_helps, "who_can_come": self.who_can_come,
            "evidence": {"kind": self.evidence.kind, "date": self.evidence.date, "place": self.evidence.place},
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class Place:
    lat: float
    lon: float
    precision: Literal["address", "neighborhood"]
    neighborhood: str | None


@dataclass(frozen=True)
class Occurrence:
    start: datetime
    end: datetime | None


@dataclass(frozen=True)
class Listing:
    id: str
    tab: str
    filters: tuple[str, ...]
    title: str
    group: str | None
    place: Place
    occurrences: tuple[Occurrence, ...]
    what_helps: str | None
    who: str | None
    link: str
    source: str
    last_seen: date
    where: str | None = None  # the address or venue as the source states it
    every: str | None = None  # standing shifts: "Every Sunday"
    series: str | None = None  # the source's own title, the same on every date of a series however the model words it; not shown
    # The ids of every listing merged into this one (itself when none were): a report on any of them hides the pin.
    members: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.members:
            object.__setattr__(self, "members", (self.id,))

    def filled(self) -> int:
        """How many optional facts this listing has, to keep the fuller of two duplicates."""
        return sum(v is not None for v in (self.group, self.what_helps, self.who, self.where, self.place.neighborhood))


def wall(dt: datetime | None) -> str | None:
    """New York wall-clock time as the page reads it: YYYY-MM-DDTHH:MM."""
    return dt.astimezone(NY).strftime("%Y-%m-%dT%H:%M") if dt else None


def listing_json(listing: Listing) -> dict:
    p = listing.place
    return {
        "id": listing.id, "tab": listing.tab, "filters": list(listing.filters),
        "title": listing.title, "group": listing.group,
        "lat": round(p.lat, 6), "lon": round(p.lon, 6), "precision": p.precision, "neighborhood": p.neighborhood,
        "where": listing.where, "every": listing.every,
        "occurrences": [{"start": wall(o.start), "end": wall(o.end)} for o in listing.occurrences],
        "what_helps": listing.what_helps, "who": listing.who, "link": listing.link,
        "source": listing.source, "last_seen": listing.last_seen.isoformat(), "members": list(listing.members),
    }
