"""Hand-curated standing shifts (registry/standing.toml) and donation groups (registry/groups.toml).

Every entry is checked from the group's own page; `checked` is the date it was.
Entries are validated when loaded: a typo stops the run with the entry's id.
"""

import tomllib
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .listing import NY, Listing, Occurrence, Place
from .taxonomy import filter_keys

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


def _entries(path: Path, table: str) -> list[dict]:
    with path.open("rb") as f:
        return tomllib.load(f).get(table, [])


def _filters(entry: dict, tab: str) -> tuple[str, ...]:
    filters = tuple(entry.get("filters") or ())
    bad = [f for f in filters if f not in filter_keys(tab)]
    if bad or not filters:
        raise ValueError(f"{entry.get('id')}: unknown or missing filters {bad or filters} for {tab}")
    return filters


def _date(entry: dict, key: str) -> date:
    value = entry[key]
    return value if isinstance(value, date) else date.fromisoformat(value)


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
        shifts.append(StandingShift(
            id=e["id"], group=e["group"], title=e["title"], filters=_filters(e, "volunteer"), days=days,
            start=_time(e, "start"), end=_time(e, "end"), where=e["where"], lat=float(e["lat"]), lon=float(e["lon"]),
            who=e.get("who"), link=e["link"], checked=_date(e, "checked"),
            what_helps=e.get("what_helps"), neighborhood=e.get("neighborhood"), every=e.get("every"),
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


def stale(entries: list[StandingShift | Group], today: date) -> list[StandingShift | Group]:
    """Entries last checked more than 45 days ago: due for the monthly recheck."""
    return [e for e in entries if today - e.checked > STALE_AFTER]


def every(days: tuple[str, ...]) -> str:
    if set(days) == set(DAYS[:5]) and len(days) == 5:
        return "Every weekday"
    names = [DAY_NAMES[d] for d in DAYS if d in days]
    return "Every " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1])


def expand(shift: StandingShift, start: date, days: int) -> Listing:
    """One listing for the shift, with an occurrence on each matching day in the range."""
    occurrences = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        if DAYS[day.weekday()] in shift.days:
            occurrences.append(Occurrence(datetime.combine(day, shift.start, NY), datetime.combine(day, shift.end, NY)))
    return Listing(
        id=f"standing-{shift.id}", tab="volunteer", filters=shift.filters, title=shift.title, group=shift.group,
        place=Place(shift.lat, shift.lon, "address", shift.neighborhood), occurrences=tuple(occurrences),
        what_helps=shift.what_helps, who=shift.who, link=shift.link, source="standing", last_seen=shift.checked,
        where=shift.where, every=shift.every or every(shift.days),
    )
