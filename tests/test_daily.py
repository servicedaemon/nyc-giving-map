import json
from datetime import datetime

import duckdb
import httpx

from givingmap import daily as daily_module
from givingmap.checks import GroupCheck
from givingmap.daily import daily
from givingmap.listing import NY
from givingmap.mapsite import MapSite
from test_run import NOW, FakeClient, handler, setup  # NOW is a Tuesday

MONDAY = datetime(2026, 12, 7, 12, 0, tzinfo=NY)
SECRET = "s3cret-value-never-shown"


def make_root(tmp_path):
    """Stage 1's run fixture, with the scrape time Jaan's file carries."""
    data, _, _ = setup(tmp_path)
    parquet = data / "events.parquet"
    duckdb.connect().execute(f"copy (select *, timestamptz '2026-12-07 04:00:00-05' as scraped_at "
                             f"from read_parquet('{parquet}')) to '{data / 'e.parquet'}' (format parquet)")
    (data / "e.parquet").replace(parquet)
    return tmp_path


class Site:
    """The map site's functions, as far as daily sees them."""

    def __init__(self, reports=(), entries=(), status=200, visitors=None):
        self.reports, self.entries, self.status = list(reports), list(entries), status
        self.visitors = {} if visitors is None else visitors  # False: the visitor counts fail to answer
        self.published, self.posts, self.visitors_since = None, [], None

    def __call__(self, request):
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "unauthorized"})
        path = request.url.path
        if path == "/api/visitors":
            self.visitors_since = request.url.params.get("since")
            return httpx.Response(500) if self.visitors is False else httpx.Response(200, json=self.visitors)
        if request.method == "GET":
            return httpx.Response(200, json=self.reports if path == "/api/reports" else self.entries)
        body = json.loads(request.content)
        if path == "/api/publish":
            self.published = body
            return httpx.Response(200, json={"stored": len(body["listings"]) + len(body["groups"])})
        self.posts.append((path, body))
        return httpx.Response(200, json={"changed": len(body["ids"])})


def go(root, site, client=None, now=NOW, **kw):
    return daily(root=root, site=MapSite("https://map.example", SECRET, httpx.Client(transport=httpx.MockTransport(site))),
                 client=client or FakeClient(), http=httpx.Client(transport=httpx.MockTransport(handler)), now=now, **kw)


def test_a_healthy_day_publishes_and_names_no_problem(tmp_path):
    root, site = make_root(tmp_path), Site()
    result = go(root, site)
    assert result.published and result.problems == [] and result.unnoted == []
    assert sorted(l["tab"] for l in site.published["listings"]) == ["donate", "fundraisers", "volunteer", "volunteer"]
    assert "Nothing broke." in result.note
    assert (root / "out" / "health.md").read_text() == result.note
    assert (root / "out" / "problems.txt").read_text() == ""
    assert json.loads((root / "out" / "unnoted.json").read_text()) == []
    last = json.loads((root / "data" / "last_published.json").read_text())
    assert last["summary"]["live_next_7_days"] == {"volunteer": 2, "donate": 1, "fundraisers": 1}
    assert json.loads((root / "data" / "spend.json").read_text())["2026-12"] > 0


def test_a_collapse_publishes_nothing_and_keeps_the_last_published_day(tmp_path):
    root, site = make_root(tmp_path), Site()
    last = {"published": "2026-12-07T05:00-05:00", "summary": {"live_by_tab": {"volunteer": 40}, "held_by_reason": {},
            "groups": 1, "standing": 1, "dollars": 0.5, "live_next_7_days": {"volunteer": 40}}, "listings": [["x"]]}
    (root / "data" / "last_published.json").write_text(json.dumps(last))
    result = go(root, site)
    assert not result.published and site.published is None
    assert json.loads((root / "data" / "last_published.json").read_text()) == last
    assert any("under half" in p for p in result.problems)
    assert (root / "out" / "problems.txt").read_text().strip()


def test_a_missing_parquet_publishes_nothing_and_names_the_file(tmp_path):
    root, site = make_root(tmp_path), Site()
    (root / "data" / "events.parquet").unlink()
    client = FakeClient()
    result = go(root, site, client)
    assert not result.published and site.published is None and client.calls == 0
    assert any("events.parquet" in p for p in result.problems)


def test_a_month_at_the_guard_spends_nothing(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    (root / "data" / "spend.json").write_text('{"2026-12": 40.0}')
    entry = {"id": "e1", "link": "https://church.example/coats", "note": None, "at": "2026-12-08T09:00:00Z", "status": "new"}
    site, client, budgets = Site(entries=[entry]), FakeClient(), []
    real = daily_module.update_inbox

    def inbox_spy(root, client, http, spend, budget, now):
        budgets.append(budget)
        return real(root, client, http, spend, budget, now)

    monkeypatch.setattr(daily_module, "update_inbox", inbox_spy)
    result = go(root, site, client)
    assert budgets == [0] and client.calls == 0
    assert site.posts == []  # the entry is still new on the site
    assert any("$40" in p for p in result.problems)


def test_an_unnoted_report_is_named_and_a_noted_one_is_not(tmp_path):
    reports = [
        {"id": "r1", "status": "hidden", "reason": "date", "label": "Wrong date or time", "title": "Coat drive",
         "members": ["r1"], "at": "2026-12-08T03:00:00Z", "noted": False},
        {"id": "r2", "status": "hidden", "reason": "place", "label": "Wrong place", "title": "Old pantry night",
         "members": ["r2"], "at": "2026-12-01T03:00:00Z", "noted": True},
    ]
    root = make_root(tmp_path)
    result = go(root, Site(reports=reports))
    assert any("Coat drive" in p for p in result.problems) and not any("Old pantry night" in p for p in result.problems)
    assert "Coat drive" in result.note and "Old pantry night" not in result.note
    assert "Hidden by reports: 2." in result.note
    assert result.unnoted == ["r1"]
    assert json.loads((root / "out" / "unnoted.json").read_text()) == ["r1"]


def test_a_refusing_site_is_a_problem_that_never_shows_the_secret(tmp_path):
    root = make_root(tmp_path)
    result = go(root, Site(status=401))
    assert not result.published
    assert any("401" in p for p in result.problems)
    for text in (result.note, "\n".join(result.problems), (root / "out" / "problems.txt").read_text()):
        assert SECRET not in text


def test_group_checks_run_on_mondays_only(tmp_path):
    checked = []

    def check_groups(groups, http):
        checked.append([g.id for g in groups])
        return [GroupCheck("a-fridge", "dead", None, None)]

    root, site = make_root(tmp_path), Site()
    go(root, site, check_groups=check_groups)
    assert checked == []
    result = go(root, site, now=MONDAY, check_groups=check_groups)
    assert checked == [["a-fridge"]]
    assert site.published["groups"] == []
    assert any("A community fridge" in p for p in result.problems)


def test_the_groups_page_is_written_on_the_first_run_of_a_month_only(tmp_path):
    root, site = make_root(tmp_path), Site()
    go(root, site, now=datetime(2026, 12, 1, 12, 0, tzinfo=NY))
    month_page = root / "data" / "reports" / "groups-to-confirm-2026-12.md"
    assert month_page.exists() and (root / "out" / "groups-page.md").read_text() == month_page.read_text()
    assert month_page.read_text().startswith("# New groups to confirm, December 2026")
    go(root, site, now=datetime(2026, 12, 2, 12, 0, tzinfo=NY))
    assert not (root / "out" / "groups-page.md").exists()


def test_the_note_counts_yesterdays_visitors_from_the_first_of_the_month(tmp_path):
    root = make_root(tmp_path)
    site = Site(visitors={"2026-12-07": {"visits": 4, "people": 3, "peopleNewThisMonth": 3, "opened": 2, "openers": 1,
                                         "openersNewThisMonth": 1, "out": 1, "listings": {}}})
    result = go(root, site)
    assert site.visitors_since == "2026-12-01"
    assert "- Yesterday: 4 visits from 3 people" in result.note


def test_unread_visitor_counts_are_said_in_the_note_but_are_not_a_problem(tmp_path):
    result = go(make_root(tmp_path), Site(visitors=False))
    assert "- Visitor counts couldn't be read today." in result.note
    assert result.problems == []
