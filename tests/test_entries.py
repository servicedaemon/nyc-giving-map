import json
from datetime import datetime

import httpx

from givingmap import entries, netsafe
from givingmap.listing import NY, Place
from givingmap.publish import gate
from givingmap.sort.client import Answer
from givingmap.sort.prompts import listing_text
from givingmap.sort.sorter import Spend

TUESDAY = datetime(2026, 12, 8, 12, 0, tzinfo=NY)
MONDAY = datetime(2026, 12, 14, 12, 0, tzinfo=NY)

EVENT_PAGE = """<html><head><title>Coat drive | St. Mark's</title>
<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Event", "name": "Coat drive",
 "startDate": "2026-12-12T10:00:00-05:00", "endDate": "2026-12-12T14:00:00-05:00",
 "location": {"@type": "Place", "name": "St. Mark's Hall",
              "address": {"@type": "PostalAddress", "streetAddress": "281 E 7th St", "addressLocality": "New York"}}}
</script></head>
<body><nav>Home | Events</nav><h1>Coat drive</h1>
<p>Saturday, December 12, 10am to 2pm at St. Mark's Hall, 281 E 7th St. Bring new or gently used coats.</p></body></html>"""

PANTRY_PAGE = """<html><head><title>Harlem Pantry</title></head><body>
<p>We take food donations Monday to Friday, 9 to 5, at 101 W 125th St. Canned goods and rice help most.</p></body></html>"""


def site(pages: dict[str, httpx.Response], seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/robots.txt":
            return {"blocked.example": httpx.Response(200, text="User-agent: *\nDisallow: /\n"),
                    "down.example": httpx.Response(503)}.get(request.url.host, httpx.Response(404))
        return pages.get(str(request.url), httpx.Response(404))
    return httpx.Client(transport=httpx.MockTransport(handler))


def decision(kind="drive", filters=("clothes",), start="2026-12-12T10:00", end="2026-12-12T14:00",
             address="281 E 7th St, New York", ev=("Bring new or gently used coats", "Saturday, December 12", "281 E 7th St"),
             food=False):
    return {"kind": kind, "in_nyc": True, "runs_food_program": food, "filters": list(filters), "title": "Coat drive",
            "group": "St. Mark's", "start": start, "end": end, "address": address, "neighborhood": None,
            "what_helps": "Bring a coat.", "who_can_come": "Anyone.",
            "evidence": {"kind": ev[0], "date": ev[1], "place": ev[2]}, "confidence": "high"}


class Model:
    def __init__(self, answer=None):
        self.answer, self.users = answer or decision(), []

    def ask(self, model, system, user, schema):
        self.users.append(user)
        return Answer(self.answer, 2000, 250, False)


def entry(link, note=None, at="2026-12-08T09:00:00Z", id=None):
    return {"id": id or link.rsplit("/", 1)[-1] or "x", "link": link, "note": note, "at": at, "status": "new"}


PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731


def read(tmp_path, items, model, http, now=TUESDAY, budget=4.0, monday=False):
    return entries.read_entries(tmp_path, items, model, http, Spend(), budget, monday=monday, now=now, resolve=PUBLIC)


def test_a_page_with_event_data_becomes_a_listing_from_the_page_alone(tmp_path):
    http = site({"https://church.example/drive": httpx.Response(200, html=EVENT_PAGE)}, [])
    result = read(tmp_path, [entry("https://church.example/drive")], Model(), http)
    (r,) = result.results
    assert r.kind == "listing" and r.id == "drive"
    raw, d = r.pair
    assert raw.title == "Coat drive | St. Mark's" and raw.source == "entry"
    assert raw.start == datetime(2026, 12, 12, 10, 0, tzinfo=NY) and raw.location == "St. Mark's Hall, 281 E 7th St, New York"
    assert "Bring new or gently used coats" in raw.description
    assert gate(raw, d, Place(40.7235, -73.9766, "address", "East Village"), None, TUESDAY).live
    assert [p[0].url for p in entries.cached_pairs(tmp_path, datetime(2026, 12, 9, 12, 0, tzinfo=NY))] == ["https://church.example/drive"]


def test_a_listing_from_an_entry_goes_live_in_a_run(tmp_path):
    from test_run import FakeClient, handler, setup

    from givingmap.run import run

    http = site({"https://church.example/drive": httpx.Response(200, html=EVENT_PAGE)}, [])
    read(tmp_path, [entry("https://church.example/drive")], Model(), http)
    (tmp_path / "map").mkdir()
    data, site_dir, registry = setup(tmp_path / "map")
    run(data_dir=data, site_dir=site_dir, registry_dir=registry, client=FakeClient(), now=TUESDAY,
        http=httpx.Client(transport=httpx.MockTransport(handler)), extra=entries.cached_pairs(tmp_path, TUESDAY))
    links = [l["link"] for l in json.loads((site_dir / "data" / "listings.json").read_text())["listings"]]
    assert "https://church.example/drive" in links


def test_the_visitors_line_is_never_evidence(tmp_path):
    note = "Coat drive at our church, through Dec 20"
    answer = decision(end="2026-12-20T17:00", ev=("Bring new or gently used coats", "through Dec 20", "281 E 7th St"))
    model = Model(answer)
    http = site({"https://church.example/drive": httpx.Response(200, html=EVENT_PAGE)}, [])
    (r,) = read(tmp_path, [entry("https://church.example/drive", note)], model, http).results
    raw, d = r.pair
    assert note in model.users[0]
    assert "Dec 20" not in (raw.description or "") and "Dec 20" not in listing_text(raw)
    assert gate(raw, d, Place(40.7235, -73.9766, "address", "East Village"), None, TUESDAY).reason == "quote not in source"


def test_a_site_that_disallows_the_map_is_not_read(tmp_path):
    seen = []
    (r,) = read(tmp_path, [entry("https://blocked.example/drive")], Model(), site({}, seen)).results
    assert (r.kind, r.reason, r.retry) == ("held", "page can't be read", False)
    assert seen == ["https://blocked.example/robots.txt"]


def test_a_site_that_is_down_is_tried_again_on_monday(tmp_path):
    model = Model()
    (r,) = read(tmp_path, [entry("https://down.example/drive")], model, site({}, [])).results
    assert (r.kind, r.retry) == ("held", True) and model.users == []
    assert read(tmp_path, [], model, site({}, []), now=TUESDAY).results == []
    back_up = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(404) if request.url.path == "/robots.txt" else httpx.Response(200, html=EVENT_PAGE)))
    (again,) = read(tmp_path, [], model, back_up, now=MONDAY, monday=True).results
    assert again.kind == "listing" and len(model.users) == 1


def test_a_year_round_drop_off_is_a_group(tmp_path):
    answer = decision(kind="help_for_recipients", filters=(), start=None, end=None, address="101 W 125th St", food=True,
                      ev=("We take food donations", None, "101 W 125th St"))
    http = site({"https://pantry.example/give": httpx.Response(200, html=PANTRY_PAGE)}, [])
    (r,) = read(tmp_path, [entry("https://pantry.example/give")], Model(answer), http).results
    assert r.kind == "group" and r.pair is None
    assert r.lead == {"group": "St. Mark's", "title": "Coat drive", "url": "https://pantry.example/give", "kind": "entry", "in_nyc": True}


def test_twenty_entries_a_run_and_the_rest_wait(tmp_path):
    pages = {f"https://church.example/e{i}": httpx.Response(200, html=EVENT_PAGE) for i in range(21)}
    items = [entry(f"https://church.example/e{i}", at=f"2026-12-08T09:{i:02d}:00Z") for i in range(21)]
    model = Model()
    result = read(tmp_path, items[::-1], model, site(pages, []))
    assert len(result.results) == 20 and result.waiting == 1 and len(model.users) == 20
    assert "e20" not in {r.id for r in result.results}  # the newest waits


def test_the_same_link_twice_is_read_once(tmp_path):
    http = site({"https://church.example/drive": httpx.Response(200, html=EVENT_PAGE)}, [])
    model = Model()
    result = read(tmp_path, [entry("https://church.example/drive", id="a"), entry("https://church.example/drive", id="b")], model, http)
    assert len(model.users) == 1 and {r.id for r in result.results} == {"a", "b"}


def test_a_spent_budget_reads_nothing(tmp_path):
    model = Model()
    result = read(tmp_path, [entry("https://church.example/drive")], model, site({}, []), budget=0)
    assert result.results == [] and result.waiting == 1 and model.users == []


def test_private_addresses_are_never_requested(tmp_path):
    seen = []
    redirect = {"https://hop.example/x": httpx.Response(302, headers={"Location": "http://192.168.1.5/admin"})}
    items = [entry("http://127.0.0.1:8080/x", id="loop"), entry("http://localhost/x", id="local"), entry("https://hop.example/x", id="hop")]
    results = read(tmp_path, items, Model(), site(redirect, seen)).results
    assert {(r.id, r.kind, r.reason) for r in results} == {(i, "held", "page can't be read") for i in ("loop", "local", "hop")}
    assert not [u for u in seen if "127.0.0.1" in u or "localhost" in u or "192.168" in u]


def test_a_name_that_resolves_to_a_private_address_is_refused():
    assert netsafe.public_url("https://sneaky.example/x", lambda host: ["10.0.0.7"]) is False
    assert netsafe.public_url("https://church.example/x", PUBLIC) is True
    assert netsafe.public_url("ftp://church.example/x", PUBLIC) is False


def test_a_broken_link_or_odd_event_data_never_stops_the_morning():
    assert netsafe.public_url("http://[bad/x", PUBLIC) is False  # urlsplit raises on it
    for odd in ('["2026-12-12T10:00:00-05:00"]', "20261212", '{"@value": "2026-12-12"}'):
        page = EVENT_PAGE.replace('"2026-12-12T10:00:00-05:00"', odd, 1)
        assert entries.page_facts(page)[2] is None


class Failing(Model):
    def __init__(self, error):
        super().__init__()
        self.error = error

    def ask(self, model, system, user, schema):
        self.users.append(user)
        raise self.error


def test_an_entry_that_fails_three_runs_is_held_so_the_ones_behind_it_are_read(tmp_path):
    pages = {f"https://church.example/{n}": httpx.Response(200, html=EVENT_PAGE) for n in ("bad", "good")}
    items = [entry("https://church.example/bad", at="2026-12-08T09:00:00Z"),
             entry("https://church.example/good", at="2026-12-08T09:05:00Z")]
    for _ in range(2):
        result = read(tmp_path, items, Failing(ValueError("the answer didn't fit")), site(pages, []))
        assert result.results == [] and result.waiting == 2
    result = read(tmp_path, items, Failing(ValueError("the answer didn't fit")), site(pages, []))
    assert [(r.id, r.kind, r.reason) for r in result.results] == [("bad", "held", entries.FAILED)]
    result = read(tmp_path, items, Model(), site(pages, []))
    assert {r.id: r.kind for r in result.results} == {"bad": "held", "good": "listing"}


def test_an_unexpected_error_on_one_entry_is_counted_and_the_next_is_read(tmp_path):
    pages = {f"https://church.example/{n}": httpx.Response(200, html=EVENT_PAGE) for n in ("a", "b")}
    model = Failing(RuntimeError("something nobody planned for"))
    result = read(tmp_path, [entry("https://church.example/a"), entry("https://church.example/b")], model, site(pages, []))
    assert result.results == [] and result.waiting == 2 and len(model.users) == 2
