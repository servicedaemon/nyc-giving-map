from dataclasses import replace
from datetime import datetime

import duckdb
import httpx
import pytest

from givingmap.listing import NY
from givingmap import loitering
from givingmap.loitering import event_page, is_feed, read_new
from givingmap.place import load_neighborhoods

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=NY)

ROWS = [
    # url, title, start, end
    ("https://a.org/tomorrow", "Pantry shift", "2026-12-09 10:00:00-05", "2026-12-09 13:00:00-05"),
    ("https://a.org/multi", "Coat drive", "2026-12-05 08:00:00-05", "2026-12-10 16:00:00-05"),
    ("https://a.org/past", "Old cleanup", "2026-12-01 10:00:00-05", "2026-12-01 12:00:00-05"),
    ("https://a.org/far", "Spring gala", "2027-01-17 19:00:00-05", None),
    ("https://a.org/seen", "Toy drive", "2026-12-10 10:00:00-05", None),
    ("https://a.org/undated", "Always open", None, None),
    ("https://a.org/same", "Food distribution", "2026-12-11 13:30:00-05", "2026-12-11 13:30:00-05"),
]

LUMA = "https://api.lu.ma/ics/get?entity=calendar&id=cal-Example1#evt-Example2@events.lu.ma"
GOOGLE = "https://calendar.google.com/calendar/ical/calendar%40academy.example.org/public/basic.ics#exampleevent1"
SERVLET = "https://www.school.example.org/servlet/ICalServlet?id=0#5997674@www.school.example.org"
FEEDS = [
    # Calendar feeds: opening the url downloads a calendar file, so the visitor gets the page instead.
    (LUMA, "https://luma.com/example-calendar", "Get up-to-date information at: https://luma.com/abc12345 Address: New York"),
    (GOOGLE, "https://academy.example.org/calendar", "Pie sale ends, at the academy."),
    (SERVLET, "https://www.school.example.org/calendar", "Gift cards due"),
]


@pytest.fixture
def parquet(tmp_path):
    path = tmp_path / "loitering_small.parquet"
    con = duckdb.connect()
    con.execute(
        "create table e (title varchar, url varchar, source_url varchar, source_name varchar, date_start timestamptz, "
        "date_end timestamptz, description varchar, location varchar, cost varchar, latitude double, longitude double)"
    )
    for url, title, start, end in ROWS:
        con.execute("insert into e values (?, ?, 'https://a.org/calendar', 'calendars', ?, ?, 'Some words', '1 Main St, Brooklyn', null, 40.69, -73.97)",
                    [title, url, start, end])
    for url, source_url, description in FEEDS:
        con.execute("insert into e values ('Feed event', ?, ?, 'calendars', '2026-12-10 10:00:00-05', null, ?, null, null, null, null)",
                    [url, source_url, description])
    con.execute(f"copy e to '{path}' (format parquet)")
    return path


def test_reads_upcoming_and_ongoing_only(parquet):
    got = read_new(parquet, seen={"https://a.org/seen"}, window_days=28, now=NOW)
    assert sorted(r.url for r in got if r.title != "Feed event") == ["https://a.org/multi", "https://a.org/same", "https://a.org/tomorrow"]


def test_rows_become_new_york_raw_listings(parquet):
    got = {r.url: r for r in read_new(parquet, seen=set(), now=NOW)}
    tomorrow = got["https://a.org/tomorrow"]
    assert tomorrow.start == datetime(2026, 12, 9, 10, 0, tzinfo=NY) and tomorrow.start.tzinfo == NY
    assert tomorrow.title == "Pantry shift" and tomorrow.location == "1 Main St, Brooklyn" and tomorrow.source == "calendars"
    assert got["https://a.org/seen"].end is None


def test_a_calendar_feed_links_to_its_page_and_keeps_its_url_as_identity(parquet):
    got = {r.url: r for r in read_new(parquet, seen=set(), now=NOW)}
    assert got[LUMA].link == "https://luma.com/abc12345"
    assert got[GOOGLE].link == "https://academy.example.org/calendar"
    assert got[SERVLET].link == "https://www.school.example.org/apps/events2/event.jsp?eREC_ID=5997674&id=0"
    assert got["https://a.org/tomorrow"].link == "https://a.org/tomorrow"


def test_a_school_calendar_feed_links_to_the_events_own_page():
    # Edlio school sites: the feed's event number is the record its event page shows (checked on three NYC school sites,
    # 2026-12-08). Only the digits are taken, and the host is the feed's own.
    assert event_page(SERVLET, None, "https://www.school.example.org/apps/events/") == \
        "https://www.school.example.org/apps/events2/event.jsp?eREC_ID=5997674&id=0"
    assert event_page("https://www.bths.edu/servlet/ICalServlet?id=0#6042205@www.bths.edu", None, None) == \
        "https://www.bths.edu/apps/events2/event.jsp?eREC_ID=6042205&id=0"
    assert event_page("https://x.org/servlet/ICalServlet?id=0#61@evil.example", None, None) == \
        "https://x.org/apps/events2/event.jsp?eREC_ID=61&id=0"


def test_a_school_feed_without_an_event_number_falls_back_to_the_calendar():
    calendar = "https://www.school.example.org/apps/events/"
    assert event_page("https://www.school.example.org/servlet/ICalServlet?id=0", None, calendar) == calendar
    assert event_page("https://www.school.example.org/servlet/ICalServlet?id=0#abc@www.school.example.org", None, calendar) == calendar
    assert event_page("https://www.school.example.org/servlet/ICalServlet?id=x#5@www.school.example.org", None, calendar) == calendar


def test_pages_with_ical_inside_a_word_are_not_feeds():
    assert not is_feed("https://ecc.org/event/practical-spirituality-workshop/2026-12-09/")
    assert not is_feed("https://ecc.org/event/a-clinical-exploration/2026-12-13/")


def test_a_raw_listing_keeps_the_sources_own_end_so_its_fingerprint_stays(parquet):
    same = {r.url: r for r in read_new(parquet, seen=set(), now=NOW)}["https://a.org/same"]
    assert same.end == same.start  # run reads "1:30 to 1:30" as no end (listing.real_end)


def test_a_raw_listing_carries_the_sources_pin_outside_its_fingerprint(parquet):
    got = {r.url: r for r in read_new(parquet, seen=set(), now=NOW)}
    tomorrow = got["https://a.org/tomorrow"]
    assert tomorrow.pin == (40.69, -73.97)
    assert got[LUMA].pin is None
    assert tomorrow.content_hash() == replace(tomorrow, pin=None).content_hash()  # a moved pin re-asks no one


HOODS_CSV = "neighborhood,lat,lon,events\nBushwick,40.6944,-73.9213,12\nFort Greene,40.6897,-73.9744,3\n"


def test_neighborhoods_come_from_loiterings_public_file(tmp_path):
    asked = []

    def answer(request):
        asked.append(str(request.url))
        return httpx.Response(200, text=HOODS_CSV)

    path = loitering.fetch_neighborhoods(tmp_path, httpx.Client(transport=httpx.MockTransport(answer)))
    assert asked == [loitering.NEIGHBORHOODS_URL]
    assert path == tmp_path / "neighborhoods.csv"
    assert load_neighborhoods(path) == {"Bushwick": (40.6944, -73.9213), "Fort Greene": (40.6897, -73.9744)}


@pytest.mark.parametrize("response", [
    httpx.Response(503, text="down"),
    httpx.Response(200, text="<html><body>moved</body></html>\n<p>see here</p>\n"),
    httpx.Response(200, text="neighborhood,lat,lon,events\n"),
    httpx.Response(200, text="neighborhood,lat,lon,events\nBushwick,north,-73.92,1\n"),
])
def test_a_bad_neighborhoods_download_keeps_the_last_copy(tmp_path, response):
    (tmp_path / "neighborhoods.csv").write_text(HOODS_CSV)
    with pytest.raises((httpx.HTTPError, ValueError)):
        loitering.fetch_neighborhoods(tmp_path, httpx.Client(transport=httpx.MockTransport(lambda request: response)))
    assert (tmp_path / "neighborhoods.csv").read_text() == HOODS_CSV
    assert [p.name for p in tmp_path.iterdir()] == ["neighborhoods.csv"]


def test_the_events_repository_is_named_in_settings_not_in_the_code(tmp_path, monkeypatch):
    calls = []

    def gh(args, stdout, check):
        calls.append(args)
        stdout.write(b"PAR1")

    monkeypatch.setattr(loitering.subprocess, "run", gh)
    monkeypatch.delenv("LOITERING_REPO", raising=False)
    (tmp_path / ".env").write_text("LOITERING_REPO=someone/calendar-data\n")
    path = loitering.fetch(tmp_path / "data", tmp_path / ".env")
    assert calls[0][-1] == "repos/someone/calendar-data/contents/data/events.parquet"
    assert path.read_bytes() == b"PAR1"


def test_fetching_events_without_the_repository_setting_says_what_to_set(tmp_path, monkeypatch):
    monkeypatch.delenv("LOITERING_REPO", raising=False)
    with pytest.raises(SystemExit, match="LOITERING_REPO"):
        loitering.fetch(tmp_path / "data", tmp_path / ".env")
