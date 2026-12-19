"""Hand-curated standing shifts (registry/standing.toml), donation groups (registry/groups.toml) and dated events
(registry/events.toml): an event a group asked the map to share, when no page the map may read lists it.

Every entry is checked from the group's own page; `checked` is the date it was.
Entries are validated when loaded: a typo stops the run with the entry's id.
"""

import tomllib
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .listing import NY, Listing, Occurrence, Place
from .taxonomy import FILTERS, filter_keys

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_NAMES = dict(zip(DAYS, ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")))
STALE_AFTER = timedelta(days=45)


@dataclass(frozen=True)
class StandingShift:
    id: str
    group: str
    title: str
    filters: tuple[str, ...]
    days: tuple[str, ...]
    start: time
    end: time
    where: str
    lat: float
    lon: float
    who: str | None
    link: str
    checked: date
    what_helps: str | None = None
    neighborhood: str | None = None
    every: str | None = None  # overrides the label made from days, e.g. "Every weekday"
    skip: frozenset[date] = frozenset()  # days the group says the shift doesn't run, e.g. a holiday


@dataclass(frozen=True)
class Group:
    id: str
    title: str
    filters: tuple[str, ...]
    where: str
    lat: float
    lon: float
    hours: str | None
    takes: str | None
    link: str
    ein: str | None
    checked: date
    neighborhood: str | None = None
    # Set by hand ("neighborhood_group = true") for a mutual-aid group known not to be a charity;
    # a missing EIN says nothing either way.
    neighborhood_group: bool = False


@dataclass(frozen=True)
class DatedEvent:
    id: str
    group: str
    title: str
    tab: str
    filters: tuple[str, ...]
    occurrences: tuple[Occurrence, ...]  # one per date, in order
    where: str
    lat: float
    lon: float
    link: str
    checked: date
    what_helps: str | None = None
    who: str | None = None
    neighborhood: str | None = None


def _entries(path: Path, table: str) -> list[dict]:
    with path.open("rb") as f:
        return tomllib.load(f).get(table, [])


def _filters(entry: dict, tab: str) -> tuple[str, ...]:
    filters = tuple(entry.get("filters") or ())
    bad = [f for f in filters if f not in filter_keys(tab)]
    if bad or not filters:
        raise ValueError(f"{entry.get('id')}: unknown or missing filters {bad or filters} for {tab}")
    return filters


def _as_date(value: date | str) -> date:
    return value if isinstance(value, date) else date.fromisoformat(value)


def _date(entry: dict, key: str) -> date:
    return _as_date(entry[key])


def _dates(entry: dict, key: str) -> list[date]:
    return [_as_date(d) for d in entry.get(key) or ()]


def _time(entry: dict, key: str) -> time:
    try:
        return time.fromisoformat(entry[key])
    except (KeyError, ValueError) as error:
        raise ValueError(f"{entry.get('id')}: bad {key} {entry.get(key)!r}") from error


def _required(entry: dict, *keys: str) -> None:
    missing = [k for k in keys if entry.get(k) in (None, "")]
    if missing:
        raise ValueError(f"{entry.get('id')}: missing {', '.join(missing)}")


def load_standing(path: Path) -> list[StandingShift]:
    shifts = []
    for e in _entries(path, "shift"):
        _required(e, "id", "group", "title", "days", "where", "lat", "lon", "link", "checked")
        days = tuple(e["days"])
        bad = [d for d in days if d not in DAYS]
        if bad:
            raise ValueError(f"{e['id']}: unknown days {bad}")
        skip = frozenset(_dates(e, "skip"))
        off_days = sorted(d.isoformat() for d in skip if DAYS[d.weekday()] not in days)
        if off_days:
            raise ValueError(f"{e['id']}: skip dates {off_days} aren't on its days")
        shifts.append(StandingShift(
            id=e["id"], group=e["group"], title=e["title"], filters=_filters(e, "volunteer"), days=days,
            start=_time(e, "start"), end=_time(e, "end"), where=e["where"], lat=float(e["lat"]), lon=float(e["lon"]),
            who=e.get("who"), link=e["link"], checked=_date(e, "checked"),
            what_helps=e.get("what_helps"), neighborhood=e.get("neighborhood"), every=e.get("every"), skip=skip,
        ))
    return shifts


def load_groups(path: Path) -> list[Group]:
    groups = []
    for e in _entries(path, "group"):
        _required(e, "id", "title", "where", "lat", "lon", "link", "checked")
        ein = e.get("ein")
        groups.append(Group(
            id=e["id"], title=e["title"], filters=_filters(e, "donate"), where=e["where"],
            lat=float(e["lat"]), lon=float(e["lon"]), hours=e.get("hours"), takes=e.get("takes"), link=e["link"],
            ein=str(ein).replace("-", "") if ein else None, checked=_date(e, "checked"), neighborhood=e.get("neighborhood"),
            neighborhood_group=e.get("neighborhood_group") is True,
        ))
    return groups


def load_events(path: Path) -> list[DatedEvent]:
    """Dated events (one `date`, or `dates` for a listed repeat), each checked by hand from the group's own
    announcement. No file means none."""
    if not path.exists():
        return []
    events = []
    for e in _entries(path, "event"):
        _required(e, "id", "group", "title", "tab", "where", "lat", "lon", "link", "checked")
        if e["tab"] not in FILTERS:
            raise ValueError(f"{e['id']}: unknown tab {e['tab']!r}")
        if ("date" in e) == bool(e.get("dates")):
            raise ValueError(f"{e['id']}: give either date or dates, not both or neither")
        start, end = _time(e, "start"), _time(e, "end")
        if end <= start:
            raise ValueError(f"{e['id']}: ends before it starts")
        days = sorted(set([_date(e, "date")] if "date" in e else _dates(e, "dates")))
        occurrences = tuple(Occurrence(datetime.combine(d, start, NY), datetime.combine(d, end, NY)) for d in days)
        events.append(DatedEvent(
            id=e["id"], group=e["group"], title=e["title"], tab=e["tab"], filters=_filters(e, e["tab"]),
            occurrences=occurrences, where=e["where"], lat=float(e["lat"]), lon=float(e["lon"]), link=e["link"],
            checked=_date(e, "checked"), what_helps=e.get("what_helps"), who=e.get("who"),
            neighborhood=e.get("neighborhood"),
        ))
    return events


def event_listing(event: DatedEvent, now: datetime, days: int) -> Listing:
    """One listing for the event, with its dates that haven't ended and start within `days` of now."""
    ahead = tuple(o for o in event.occurrences if o.end > now and o.start < now + timedelta(days=days))
    return Listing(
        id=f"event-{event.id}", tab=event.tab, filters=event.filters, title=event.title, group=event.group,
        place=Place(event.lat, event.lon, "address", event.neighborhood),
        occurrences=ahead, what_helps=event.what_helps, who=event.who,
        link=event.link, source="registry", last_seen=event.checked, where=event.where,
    )


def stale(entries: list[StandingShift | Group], today: date) -> list[StandingShift | Group]:
    """Entries last checked more than 45 days ago: due for the monthly recheck."""
    return [e for e in entries if today - e.checked > STALE_AFTER]


def every(days: tuple[str, ...]) -> str:
    if set(days) == set(DAYS[:5]) and len(days) == 5:
        return "Every weekday"
    names = [DAY_NAMES[d] for d in DAYS if d in days]
    return "Every " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1])


def expand(shift: StandingShift, start: date, days: int) -> Listing:
    """One listing for the shift, with an occurrence on each matching day in the range.
    A skipped day in the range makes "Every ..." untrue, so then the card shows the next date instead."""
    occurrences, skipped = [], False
    for offset in range(days):
        day = start + timedelta(days=offset)
        if DAYS[day.weekday()] in shift.days:
            if day in shift.skip:
                skipped = True
            else:
                occurrences.append(Occurrence(datetime.combine(day, shift.start, NY), datetime.combine(day, shift.end, NY)))
    return Listing(
        id=f"standing-{shift.id}", tab="volunteer", filters=shift.filters, title=shift.title, group=shift.group,
        place=Place(shift.lat, shift.lon, "address", shift.neighborhood), occurrences=tuple(occurrences),
        what_helps=shift.what_helps, who=shift.who, link=shift.link, source="standing", last_seen=shift.checked,
        where=shift.where, every=None if skipped else shift.every or every(shift.days),
    )
