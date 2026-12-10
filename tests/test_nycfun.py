import json
from datetime import datetime

import httpx
import pytest

from givingmap import nycfun
from givingmap.listing import NY
from givingmap.loitering import DESCRIPTION_LIMIT

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=NY)


def event(**fields) -> dict:
    return {"name": "Coat drive", "date": "2026-12-11T15:00:00+00:00", "url": "https://a.org/coats",
            "venue": "Hall", "category": "community", "description": "Bring a coat to donate.", **fields}


def feed(tmp_path, *events, venue="Some source") -> object:
    path = tmp_path / nycfun.FILE
    path.write_text(json.dumps({"generated_at": "2026-12-10T01:00:00+00:00",
                                "venues": [{"venue": venue, "url": "https://x.org", "events": list(events)}]}))
    return path


def test_an_event_becomes_a_new_york_raw_listing(tmp_path):
    path = feed(tmp_path, event(end="2026-12-11T18:00:00+00:00", address="124 East 14 Street, New York, NY 10003",
                                venue="Time Out Market", lat="40.7338", lng="-73.9888"))
    (raw,) = nycfun.read_new(path, set(), now=NOW)
    assert raw.url == "https://a.org/coats" and raw.title == "Coat drive" and raw.source == "nycfunevents"
    assert raw.start == datetime(2026, 12, 11, 10, 0, tzinfo=NY) and raw.end == datetime(2026, 12, 11, 13, 0, tzinfo=NY)
    assert raw.location == "Time Out Market, 124 East 14 Street, New York, NY 10003"
    assert raw.pin == (40.7338, -73.9888) and raw.description == "Bring a coat to donate." and raw.page is None


def test_only_upcoming_or_running_events_not_yet_seen(tmp_path):
    path = feed(tmp_path,
                event(url="https://a.org/past", date="2026-12-01T15:00:00+00:00"),
                event(url="https://a.org/far", date="2027-02-01T15:00:00+00:00"),
                event(url="https://a.org/running", date="2026-12-05T15:00:00+00:00", end="2026-12-12T15:00:00+00:00"),
                event(url="https://a.org/seen"),
                event(url="https://a.org/undated", date=""),
                event(url="https://a.org/soon"))
    assert [r.url for r in nycfun.read_new(path, {"https://a.org/seen"}, now=NOW)] == [
        "https://a.org/running", "https://a.org/soon"]


def test_a_search_page_is_no_event_page_so_the_event_is_left_out(tmp_path):
    path = feed(tmp_path, event(url="https://www.google.com/search?q=Coat+drive"), event(url="ftp://a.org/x"))
    assert nycfun.read_new(path, set(), now=NOW) == []


def test_only_events_that_could_be_giving_are_read(tmp_path):
    """The file holds ~30,000 events a month, nearly all shows and parties: a word filter keeps the ~2% that could
    be a way to give, so the AI reads hundreds, not tens of thousands (measured 2026-12-10)."""
    path = feed(tmp_path,
                event(url="https://a.org/show", name="Jazz trio", description="An evening of standards."),
                event(url="https://a.org/benefit", name="Comedy night", description="All proceeds go to the pantry."),
                event(url="https://a.org/trail", name="Trail Work Thursdays: Volunteer Trail Care", description=None))
    assert [r.url for r in nycfun.read_new(path, set(), now=NOW)] == ["https://a.org/benefit", "https://a.org/trail"]


def test_a_venue_the_source_marks_unknown_is_no_place(tmp_path):
    """Then the 'venue' is the organizing group's name, which would put a pin wherever that name geocodes."""
    path = feed(tmp_path, event(venue="Campers' Group", address="Campers' Group", venue_unknown=True))
    (raw,) = nycfun.read_new(path, set(), now=NOW)
    assert raw.location is None


def test_each_date_of_a_series_is_read_once_with_its_longest_description(tmp_path):
    path = feed(tmp_path,
                event(description="Bring a coat."),
                event(description="Bring a coat to donate at the market."),
                event(date="2026-12-12T15:00:00+00:00"))
    raws = nycfun.read_new(path, set(), now=NOW)
    assert [(r.start.day, r.description) for r in raws] == [
        (11, "Bring a coat to donate at the market."), (12, "Bring a coat to donate.")]


def test_odd_fields_are_blank_not_guessed(tmp_path):
    long = "donate " * 1000
    path = feed(tmp_path, event(end="2026-12-11T15:00:00+00:00", lat="north", lng="-73.9", address="1 Main St\nNew York",
                                venue="1 Main St", description=long))
    (raw,) = nycfun.read_new(path, set(), now=NOW)
    assert raw.end == raw.start  # the source's own words, as Loitering's are; run reads "to the same time" as no end
    assert raw.pin is None and raw.location == "1 Main St, New York"
    assert len(raw.description) == DESCRIPTION_LIMIT


def ok(body: dict, etag='"v1"'):
    return httpx.Response(200, json=body, headers={"ETag": etag})


BODY = {"generated_at": "2026-12-10T01:00:00+00:00", "venues": []}


class Robots:
    def __init__(self, verdict="allowed"):
        self.verdict, self.asked = verdict, []

    def check(self, url):
        self.asked.append(url)
        return self.verdict


def test_fetch_saves_the_file_and_asks_only_for_changes_next_time(tmp_path):
    sent = []

    def answer(request):
        sent.append(request.headers.get("if-none-match"))
        return ok(BODY) if len(sent) == 1 else httpx.Response(304)

    http, robots = httpx.Client(transport=httpx.MockTransport(answer)), Robots()
    path = nycfun.fetch(tmp_path, http, robots)
    assert path == tmp_path / nycfun.FILE and json.loads(path.read_text()) == BODY
    assert nycfun.fetch(tmp_path, http, robots) == path and json.loads(path.read_text()) == BODY
    assert sent == [None, '"v1"'] and robots.asked == [nycfun.FEED, nycfun.FEED]


@pytest.mark.parametrize("response", [
    httpx.Response(503, text="down"),
    httpx.Response(200, text="<html>moved</html>"),
    httpx.Response(200, json={"venues": "none"}),
])
def test_a_bad_download_keeps_the_last_copy(tmp_path, response):
    (tmp_path / nycfun.FILE).write_text(json.dumps(BODY))
    with pytest.raises((httpx.HTTPError, ValueError)):
        nycfun.fetch(tmp_path, httpx.Client(transport=httpx.MockTransport(lambda request: response)), Robots())
    assert json.loads((tmp_path / nycfun.FILE).read_text()) == BODY
    assert sorted(p.name for p in tmp_path.iterdir()) == [nycfun.FILE]


@pytest.mark.parametrize("verdict", ["disallowed", "unreachable"])
def test_the_file_is_read_only_while_the_sites_robots_file_allows_it(tmp_path, verdict):
    def answer(request):
        raise AssertionError("asked for the file")

    with pytest.raises(ValueError, match=verdict):
        nycfun.fetch(tmp_path, httpx.Client(transport=httpx.MockTransport(answer)), Robots(verdict))


def test_a_time_without_an_offset_is_new_york_wall_time(tmp_path, monkeypatch):
    import time

    path = feed(tmp_path, event(url="https://a.org/naive", date="2026-12-11T10:00:00"),
                event(url="https://a.org/day", date="2026-12-12"))
    monkeypatch.setenv("TZ", "UTC")  # as on a computer that isn't set to New York's time
    time.tzset()
    try:
        starts = {r.url: r.start for r in nycfun.read_new(path, set(), now=NOW)}
    finally:
        monkeypatch.undo()
        time.tzset()
    assert starts == {"https://a.org/naive": datetime(2026, 12, 11, 10, 0, tzinfo=NY),
                      "https://a.org/day": datetime(2026, 12, 12, 0, 0, tzinfo=NY)}


def test_a_malformed_event_is_skipped_not_fatal(tmp_path):
    path = feed(tmp_path, None, "an event", event(url=None), event(url="https://a.org/n", name=123),
                event(url="https://a.org/d", description=["Bring coats"], name="Coat drive"),
                event(url="https://a.org/nan", lat="nan", lng="-73.9"))
    raws = {r.url: r for r in nycfun.read_new(path, set(), now=NOW)}
    assert sorted(raws) == ["https://a.org/d", "https://a.org/nan"]
    assert raws["https://a.org/d"].description is None and raws["https://a.org/nan"].pin is None


def test_a_new_copy_without_an_etag_forgets_the_old_one(tmp_path):
    (tmp_path / nycfun.FILE).write_text(json.dumps(BODY))
    (tmp_path / nycfun.ETAG).write_text('"old"')
    http = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=BODY)))
    nycfun.fetch(tmp_path, http, Robots())
    assert sorted(p.name for p in tmp_path.iterdir()) == [nycfun.FILE]
