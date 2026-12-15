import json
from datetime import datetime

import duckdb
import httpx

from givingmap.listing import NY
from givingmap.run import run
from givingmap.sort.client import Answer

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=NY)
HOODS_CSV = "neighborhood,lat,lon,events\nBushwick,40.6944,-73.9213,12\n"

ROWS = [
    ("https://a.org/pack", "Pantry packing shift", "Volunteers needed to pack food boxes at our pantry.", "2026-12-09 10:00:00-05", "2026-12-09 13:00:00-05", "332 Myrtle Ave, Brooklyn"),
    ("https://a.org/coats", "Winter coat drive", "Bring new coats to the lobby.", "2026-12-10 09:00:00-05", "2026-12-10 17:00:00-05", "281 E 7th St, New York"),
    ("https://a.org/concert", "Benefit concert for the fridge", "All ticket money goes to the community fridge.", "2026-12-11 19:00:00-05", None, "Tompkins Square Park"),
    ("https://a.org/stars", "Stargazing night", "Look at the moon.", "2026-12-12 20:00:00-05", None, "Floyd Bennett Field"),
]

DECISIONS = {
    "https://a.org/pack": ("volunteer", ["feed_people"], "Volunteers needed", "2026-12-09", "332 Myrtle Ave", "332 Myrtle Ave, Brooklyn"),
    "https://a.org/coats": ("drive", ["clothes"], "Bring new coats", "2026-12-10", "281 E 7th St", "281 E 7th St, New York"),
    "https://a.org/concert": ("fundraiser", ["benefit_shows"], "ticket money goes to", "2026-12-11", "Tompkins Square Park", "Tompkins Square Park"),
    "https://a.org/hall": ("drive", ["toys"], "Bring a new toy", "2026-12-13", "CBE Social Hall", "CBE Social Hall"),
    "https://a.org/hoboken": ("drive", ["toys"], "Bring a new toy", "2026-12-13", "Elysian Hall", "Elysian Hall"),
}

# Rows with the source's own pin: one in Park Slope, one across the river in Hoboken.
PINNED = [
    ("https://a.org/hall", "Toy drive at the hall", "Bring a new toy to CBE Social Hall.", "2026-12-13 10:00:00-05", None, "CBE Social Hall", 40.67103, -73.97442),
    ("https://a.org/hoboken", "Toy drive in Hoboken", "Bring a new toy to Elysian Hall.", "2026-12-13 10:00:00-05", None, "Elysian Hall", 40.7440, -74.0324),
]

LABELS = {
    "332 Myrtle Ave, Brooklyn": ("332 MYRTLE AVENUE, Brooklyn, NY, USA", -73.973, 40.693),
    "281 E 7th St, New York": ("281 EAST 7 STREET, New York, NY, USA", -73.9766, 40.7235),
    "Tompkins Square Park": ("TOMPKINS SQUARE PARK, New York, NY, USA", -73.9817, 40.7264),
}

STANDING = '''
[[shift]]
id = "kitchen-sunday"
group = "A kitchen"
title = "Cook and pack meals"
filters = ["feed_people"]
days = ["sun"]
start = "09:30"
end = "14:30"
where = "1 Main St"
lat = 40.72
lon = -73.98
link = "https://kitchen.example.org"
checked = "2026-12-08"
'''

GROUPS = '''
[[group]]
id = "a-fridge"
title = "A community fridge"
filters = ["food"]
where = "1 Main St"
lat = 40.69
lon = -73.97
hours = "Open all day"
takes = "Fresh food, sealed and labeled."
link = "https://fridge.example.org"
checked = "2026-12-08"
'''


class FakeClient:
    def __init__(self):
        self.calls = 0

    def ask(self, model, system, user, schema):
        self.calls += 1
        url = next(line[6:] for line in user.splitlines() if line.startswith("Link: "))
        if model == "claude-haiku-5-5":
            return Answer({"maybe_giving": url in DECISIONS}, 100, 5, False)
        kind, filters, ev_kind, ev_date, ev_place, address = DECISIONS[url]
        return Answer({"kind": kind, "in_nyc": True, "runs_food_program": kind == "volunteer", "filters": filters,
                       "title": url.rsplit("/", 1)[1].title(), "group": None, "start": None, "end": None, "address": address,
                       "neighborhood": None, "what_helps": "Help out.", "who_can_come": "Anyone.",
                       "evidence": {"kind": ev_kind, "date": ev_date, "place": ev_place}, "confidence": "high"}, 2000, 250, False)


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.host == "geosearch.planninglabs.nyc" and request.url.path.endswith("/reverse"):
        brooklyn = request.url.params["point.lat"].startswith("40.67")
        props = {"borough": "Brooklyn", "neighbourhood": "Park Slope", "distance": 0.01} if brooklyn else {"borough": None, "distance": 3.2}
        return httpx.Response(200, json={"features": [{"properties": props}]})
    if request.url.host == "geosearch.planninglabs.nyc":
        if request.url.params["text"] not in LABELS:
            return httpx.Response(200, json={"features": []})
        label, lon, lat = LABELS[request.url.params["text"]]
        borough = "Brooklyn" if ", Brooklyn," in label else "Manhattan"
        return httpx.Response(200, json={"features": [{"geometry": {"coordinates": [lon, lat]},
                                                       "properties": {"label": label, "neighbourhood": "Somewhere", "borough": borough}}]})
    return httpx.Response(200, text="ok")


def setup(tmp_path, pinned=()):
    data, site, registry = tmp_path / "data", tmp_path / "site", tmp_path / "registry"
    data.mkdir(), registry.mkdir()
    (registry / "standing.toml").write_text(STANDING)
    (registry / "groups.toml").write_text(GROUPS)
    con = duckdb.connect()
    con.execute("create table e (title varchar, url varchar, source_url varchar, source_name varchar, date_start timestamptz, date_end timestamptz, description varchar, location varchar, latitude double, longitude double)")
    for url, title, desc, start, end, where, *pin in [*ROWS, *pinned]:
        con.execute("insert into e values (?, ?, null, 'calendars', ?, ?, ?, ?, ?, ?)", [title, url, start, end, desc, where, *(pin or (None, None))])
    con.execute(f"copy e to '{data / 'events.parquet'}' (format parquet)")
    (data / "neighborhoods.csv").write_text(HOODS_CSV)
    return data, site, registry


def test_run_reads_neighborhoods_from_its_data_folder_before_asking_anyone(tmp_path):
    import pytest

    data, site, registry = setup(tmp_path)
    (data / "neighborhoods.csv").unlink()
    client = FakeClient()
    with pytest.raises(SystemExit, match="neighborhoods.csv"):
        run(data_dir=data, site_dir=site, registry_dir=registry, client=client,
            http=httpx.Client(transport=httpx.MockTransport(handler)), now=NOW)
    assert client.calls == 0


def test_run_writes_the_map_and_reads_each_listing_once(tmp_path):
    data, site, registry = setup(tmp_path)
    client, http = FakeClient(), httpx.Client(transport=httpx.MockTransport(handler))
    kw = dict(data_dir=data, site_dir=site, registry_dir=registry, client=client, http=http, now=NOW)

    summary = run(**kw)
    out = json.loads((site / "data" / "listings.json").read_text())
    assert out["credit"] == "Some event data from Loitering NYC"
    tabs = sorted(l["tab"] for l in out["listings"])
    assert tabs == ["donate", "fundraisers", "volunteer", "volunteer"]
    assert [g["id"] for g in out["groups"]] == ["a-fridge"]
    assert summary.live_by_tab == {"volunteer": 2, "fundraisers": 1, "donate": 1}
    assert summary.groups == 1 and summary.standing == 1
    assert client.calls == 4 + 3  # Haiku reads all four, Sonnet the three it kept
    assert json.loads((site / "data" / "taxonomy.json").read_text())["tabs"][0]["key"] == "volunteer"
    assert (data / "health.json").exists()

    first = (site / "data" / "listings.json").read_text()
    run(**kw)
    assert client.calls == 7
    assert (site / "data" / "listings.json").read_text() == first


def test_offline_uses_only_cached_decisions(tmp_path):
    data, site, registry = setup(tmp_path)
    http = httpx.Client(transport=httpx.MockTransport(handler))
    run(data_dir=data, site_dir=site, registry_dir=registry, client=FakeClient(), http=http, now=NOW)
    first = (site / "data" / "listings.json").read_text()

    class NoNetwork:
        def ask(self, *a):
            raise AssertionError("AI called offline")

    def refuse(request):
        raise AssertionError(f"network used offline: {request.url}")

    run(data_dir=data, site_dir=site, registry_dir=registry, client=NoNetwork(), http=httpx.Client(transport=httpx.MockTransport(refuse)), now=NOW, offline=True)
    assert (site / "data" / "listings.json").read_text() == first


def test_screening_stopped_by_the_budget_keeps_the_answers_it_paid_for(tmp_path, monkeypatch):
    from givingmap.sort import sorter
    monkeypatch.setattr(sorter, "WORKERS", 1)  # one at a time, so exactly one answer is bought before the guard
    data, site, registry = setup(tmp_path)
    client, http = FakeClient(), httpx.Client(transport=httpx.MockTransport(handler))
    kw = dict(data_dir=data, site_dir=site, registry_dir=registry, client=client, http=http, now=NOW)

    summary = run(**kw, budget=0.000001)
    assert summary.over_budget and client.calls == 1
    state = json.loads((data / "state.json").read_text())
    assert len(state["kept"]) + len(state["rejected"]) == 1

    run(**kw)
    assert client.calls == 1 + 3 + 3  # the answer already paid for is not bought again


def test_a_venue_only_listing_is_held_with_its_name_and_its_calendars_pin_not_placed_on_it(tmp_path):
    data, site, registry = setup(tmp_path, PINNED)
    http = httpx.Client(transport=httpx.MockTransport(handler))
    run(data_dir=data, site_dir=site, registry_dir=registry, client=FakeClient(), http=http, now=NOW)
    out = {l["link"] for l in json.loads((site / "data" / "listings.json").read_text())["listings"]}
    assert not out & {"https://a.org/hall", "https://a.org/hoboken"}
    held = {h["url"]: h for h in json.loads((data / "health.json").read_text())["held"]}
    hall = held["https://a.org/hall"]
    assert (hall["reason"], hall["address"], hall["pin"]) == ("no place", "CBE Social Hall", [40.67103, -73.97442])


def test_a_venue_on_the_list_is_placed_at_its_address(tmp_path):
    data, site, registry = setup(tmp_path, PINNED)
    (registry / "venues.toml").write_text('[[venue]]\nname = "CBE Social Hall"\naddress = "274 Garfield Place, Brooklyn, NY 11215"\nsource = "test"\n')
    LABELS["274 Garfield Place, Brooklyn, NY 11215"] = ("274 GARFIELD PLACE, Brooklyn, NY, USA", -73.9744, 40.6710)
    try:
        http = httpx.Client(transport=httpx.MockTransport(handler))
        run(data_dir=data, site_dir=site, registry_dir=registry, client=FakeClient(), http=http, now=NOW)
    finally:
        del LABELS["274 Garfield Place, Brooklyn, NY 11215"]
    out = {l["link"]: l for l in json.loads((site / "data" / "listings.json").read_text())["listings"]}
    assert (out["https://a.org/hall"]["lat"], out["https://a.org/hall"]["lon"]) == (40.6710, -73.9744)


def test_a_venue_on_the_list_whose_address_cant_be_found_is_named_in_health(tmp_path):
    data, site, registry = setup(tmp_path)
    (registry / "venues.toml").write_text('[[venue]]\nname = "Typo Hall"\naddress = "274 Garfeld Plaec, Brooklyn"\nsource = "test"\n')
    http = httpx.Client(transport=httpx.MockTransport(handler))
    run(data_dir=data, site_dir=site, registry_dir=registry, client=FakeClient(), http=http, now=NOW)
    assert json.loads((data / "health.json").read_text())["venues_not_found"] == ["274 Garfeld Plaec, Brooklyn"]


def test_extra_pairs_skip_screening_and_go_through_the_gate(tmp_path):
    from givingmap.listing import Decision, RawListing

    data, site, registry = setup(tmp_path)
    client, http = FakeClient(), httpx.Client(transport=httpx.MockTransport(handler))
    raw = RawListing(url="mail:abc#1", title="Two drives this week", source="newsletter:Bed-Stuy Neighbors",
                     description="Our coat drive is on Saturday, December 12 at 332 Myrtle Ave, Brooklyn. Bring coats.",
                     start=None, end=None, location=None, page="https://a.org/from-the-newsletter")
    decision = Decision.from_json({
        "kind": "drive", "in_nyc": True, "runs_food_program": False, "filters": ["clothes"], "title": "Coat drive",
        "group": None, "start": "2026-12-12T10:00", "end": None, "address": "332 Myrtle Ave, Brooklyn", "neighborhood": None,
        "what_helps": "Bring coats.", "who_can_come": "Anyone.", "confidence": "high",
        "evidence": {"kind": "Bring coats", "date": "Saturday, December 12", "place": "332 Myrtle Ave, Brooklyn"}})
    run(data_dir=data, site_dir=site, registry_dir=registry, client=client, http=http, now=NOW, extra=[(raw, decision)])
    links = [l["link"] for l in json.loads((site / "data" / "listings.json").read_text())["listings"]]
    assert "https://a.org/from-the-newsletter" in links
    assert client.calls == 4 + 3  # the newsletter's pair costs no call


def test_run_reports_skipped_decisions(tmp_path):
    data, site, registry = setup(tmp_path)
    (data / "decisions.jsonl").write_text('{"key": "x", "dec\n')
    summary = run(data_dir=data, site_dir=site, registry_dir=registry, client=FakeClient(),
                  http=httpx.Client(transport=httpx.MockTransport(handler)), now=NOW)
    assert summary.skipped_decisions == 1


def test_a_link_that_now_refuses_the_bot_stays_live_for_a_week(tmp_path):
    data, site, registry = setup(tmp_path)
    (data / "links.json").write_text(json.dumps({"https://a.org/pack": {"state": "ok", "checked": "2026-12-07", "last_ok": "2026-12-07"}}))

    def refusing(request):
        return httpx.Response(403) if request.url.host == "a.org" and request.url.path == "/pack" else handler(request)

    run(data_dir=data, site_dir=site, registry_dir=registry, client=FakeClient(), http=httpx.Client(transport=httpx.MockTransport(refusing)), now=NOW)
    links = [l["link"] for l in json.loads((site / "data" / "listings.json").read_text())["listings"]]
    assert "https://a.org/pack" in links
    assert json.loads((data / "links.json").read_text())["https://a.org/pack"] == {"state": "unconfirmed", "checked": "2026-12-08", "last_ok": "2026-12-07"}


def test_groups_are_hidden_only_for_a_dead_link(tmp_path):
    data, site, registry = setup(tmp_path)
    kw = dict(data_dir=data, site_dir=site, registry_dir=registry, client=FakeClient(), http=httpx.Client(transport=httpx.MockTransport(handler)), now=NOW)
    for state, shown in (("unconfirmed", 1), ("dead", 0)):
        (data / "group-checks.json").write_text(json.dumps({"groups": [{"id": "a-fridge", "link_state": state}]}))
        run(**kw)
        assert len(json.loads((site / "data" / "listings.json").read_text())["groups"]) == shown


def test_nyc_fun_events_adds_what_loitering_lacks_and_is_credited(tmp_path):
    from givingmap import nycfun

    data, site, registry = setup(tmp_path)
    DECISIONS["https://b.org/toys"] = ("drive", ["toys"], "Bring a new toy", "2026-12-10", "281 E 7th St", "281 E 7th St, New York")
    events = [
        {"name": "Toy drive at the library", "date": "2026-12-10T15:00:00+00:00", "url": "https://b.org/toys",
         "venue": "Library", "address": "281 E 7th St, New York", "category": "community",
         "description": "Bring a new toy to donate."},
        # Loitering has this one already: it is read once, from Loitering.
        {"name": "Winter coat drive", "date": "2026-12-10T14:00:00+00:00", "url": "https://a.org/coats",
         "venue": "Lobby", "category": "community", "description": "Bring new coats."},
    ]
    (data / nycfun.FILE).write_text(json.dumps({"venues": [{"venue": "x", "events": events}]}))
    client = FakeClient()
    try:
        run(data_dir=data, site_dir=site, registry_dir=registry, client=client,
            http=httpx.Client(transport=httpx.MockTransport(handler)), now=NOW)
    finally:
        del DECISIONS["https://b.org/toys"]
    out = json.loads((site / "data" / "listings.json").read_text())
    assert out["credit"] == "Some event data from Loitering NYC and NYC Fun Events"
    assert "Toys" in [l["title"] for l in out["listings"]]
    assert client.calls == (4 + 1) + (3 + 1)  # Haiku reads the toy drive too, Sonnet keeps it; the coats once


def test_an_unreadable_nyc_fun_events_file_is_noted_and_the_map_still_built(tmp_path):
    from givingmap import nycfun

    data, site, registry = setup(tmp_path)
    (data / nycfun.FILE).write_text("{not json")
    summary = run(data_dir=data, site_dir=site, registry_dir=registry, client=FakeClient(),
                  http=httpx.Client(transport=httpx.MockTransport(handler)), now=NOW)
    out = json.loads((site / "data" / "listings.json").read_text())
    assert len(out["listings"]) == 4 and out["credit"] == "Some event data from Loitering NYC"
    assert summary.errors == 1


def test_a_dated_event_from_the_registry_is_on_the_map_until_it_ends_and_its_link_is_never_fetched(tmp_path):
    data, site, registry = setup(tmp_path)
    (registry / "events.toml").write_text(
        '[[event]]\nid = "toys"\ngroup = "A group"\ntitle = "Toy drive"\ntab = "donate"\nfilters = ["toys"]\n'
        'date = "2026-12-12"\nstart = "09:00"\nend = "12:00"\nwhere = "A market, Brooklyn"\nlat = 40.69\nlon = -73.99\n'
        'link = "https://events.example/toys"\nchecked = "2026-12-08"\n')
    hosts = []

    def recording(request):
        hosts.append(request.url.host)
        return handler(request)

    kw = dict(data_dir=data, site_dir=site, registry_dir=registry, client=FakeClient(),
              http=httpx.Client(transport=httpx.MockTransport(recording)))
    run(**kw, now=NOW)
    listings = json.loads((site / "data" / "listings.json").read_text())["listings"]
    [toys] = [l for l in listings if l["link"] == "https://events.example/toys"]
    assert toys["tab"] == "donate" and toys["occurrences"] == [{"start": "2026-12-12T09:00", "end": "2026-12-12T12:00"}]
    assert "events.example" not in hosts  # like a standing shift, a hand-checked event is never link-checked
    run(**kw, now=datetime(2026, 12, 12, 12, 30, tzinfo=NY))
    links = [l["link"] for l in json.loads((site / "data" / "listings.json").read_text())["listings"]]
    assert "https://events.example/toys" not in links
