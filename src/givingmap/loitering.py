"""Reading Loitering NYC's daily events and its public list of neighborhood centers.

The events come from Loitering NYC's data repository, read with the gh sign-in of someone it is shared with. Its
name is a setting (LOITERING_REPO in .env), not part of this code. Neither file is ever committed here: both land
in data/, which git ignores.
"""

import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import duckdb
import httpx

from . import envfile
from .listing import NY, RawListing
from .place import load_neighborhoods

NEIGHBORHOODS_URL = "https://loiteringnyc.jaan.io/agents/neighborhoods.csv"
DESCRIPTION_LIMIT = 2500  # as in the classifier spike, whose costs were measured with it


def fetch(dest: Path, env: Path) -> Path:
    """Download events.parquet into dest with the gh CLI and return its path."""
    repo = envfile.value("LOITERING_REPO", env)
    if not repo:
        raise SystemExit(f"Not set: LOITERING_REPO. Put LOITERING_REPO=owner/name (Loitering NYC's data repository) in {env}")
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / "events.parquet"
    tmp = out.with_suffix(".parquet.part")
    with tmp.open("wb") as f:
        subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github.raw",
                        f"repos/{repo}/contents/data/events.parquet"], stdout=f, check=True)
    tmp.replace(out)
    return out


def fetch_neighborhoods(dest: Path, http: httpx.Client) -> Path:
    """Loitering NYC's public neighborhood centers into dest/neighborhoods.csv. A download that fails, or that
    doesn't read as that list, raises and leaves the last copy in place."""
    response = http.get(NEIGHBORHOODS_URL)
    response.raise_for_status()
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / "neighborhoods.csv"
    tmp = out.with_suffix(".csv.part")
    tmp.write_text(response.text, encoding="utf-8")
    try:
        if not load_neighborhoods(tmp):
            raise ValueError("no rows")
    except (KeyError, ValueError) as error:
        tmp.unlink()
        raise ValueError(f"Loitering's neighborhoods file didn't read as a list of neighborhoods ({error})") from None
    tmp.replace(out)
    return out


def newest_scrape(parquet: Path) -> datetime | None:
    """When Jaan's crawler last read a page: the newest scraped_at in his file. None when the file is missing or
    can't be read, which the morning's note names."""
    try:
        (newest,) = duckdb.connect().execute("select max(scraped_at) from read_parquet(?)", [str(parquet)]).fetchone()
    except duckdb.Error:
        return None
    return newest.astimezone(NY) if newest else None


def read_new(parquet: Path, seen: set[str], window_days: int = 28, *, now: datetime) -> list[RawListing]:
    """Dated rows starting from a day ago to window_days ahead, or still running, not in seen."""
    rows = duckdb.connect().execute(
        f"""
        select url, title, description, date_start, date_end, location, source_name, source_url, latitude, longitude
        from read_parquet(?)
        where url is not null and date_start is not null
          and ((date_start between ?::timestamptz - interval 1 day and ?::timestamptz + interval {int(window_days)} day)
               or (date_start < ?::timestamptz and date_end > ?::timestamptz))
        order by date_start, url
        """,
        [str(parquet), now, now, now, now],
    ).fetchall()
    return [
        RawListing(
            url=url,
            title=(title or "").strip(),
            description=(description or "")[:DESCRIPTION_LIMIT] or None,
            start=start.astimezone(NY),
            end=end.astimezone(NY) if end else None,
            location=(location or "").strip() or None,
            source=source or "loitering",
            page=event_page(url, description, source_url),
            pin=(lat, lon) if lat is not None and lon is not None else None,
        )
        for url, title, description, start, end, location, source, source_url, lat, lon in rows
        if url not in seen
    ]


LUMA_PAGE = re.compile(r"Get up-to-date information at: (https://\S+)")
SCHOOL_EVENT = re.compile(r"(\d+)@")  # an Edlio school feed's event: "#5997674@www.school.example.org"
SCHOOL_EVENT_PATH = "/apps/events2/event.jsp"
SCHOOL_EVENT_GONE = "No event found."  # what that page says, with a 200, once the school deletes the event


def is_feed(url: str) -> bool:
    """A calendar feed (.ics): opening it downloads a file instead of showing a page."""
    path = url.split("#")[0].split("?")[0].lower()
    return path.endswith((".ics", "/icalservlet")) or "/ics/" in path or "/ical/" in path


def event_page(url: str, description: str | None, source_url: str | None) -> str | None:
    """For a calendar feed: the event's page Luma names in the description, an Edlio school event's own page,
    else the calendar's own page."""
    if not is_feed(url):
        return None
    if found := LUMA_PAGE.search(description or ""):
        return found.group(1)
    if school := school_event_page(url):
        return school
    if source_url and source_url.startswith(("https://", "http://")) and not is_feed(source_url):
        return source_url
    return None


def school_event_page(url: str) -> str | None:
    """Edlio school sites number each event, and the feed's fragment carries that number: the event's own page is
    /apps/events2/event.jsp on the feed's own host (the fragment's host is never used)."""
    parts = urlsplit(url)
    if not parts.path.lower().endswith("/servlet/icalservlet"):
        return None
    event, calendar = SCHOOL_EVENT.match(parts.fragment), parse_qs(parts.query).get("id", [""])[0]
    if not event or not calendar.isdigit():
        return None
    return f"{parts.scheme}://{parts.netloc}{SCHOOL_EVENT_PATH}?eREC_ID={event.group(1)}&id={calendar}"
