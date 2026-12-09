import json
from datetime import date

import httpx
import pytest

from givingmap.mapsite import MapSite, SiteError, site_from_env
from givingmap.sort.client import load_key

SECRET = "s3cret-value-never-shown"


def site(handler) -> MapSite:
    return MapSite("https://map.example/", SECRET, httpx.Client(transport=httpx.MockTransport(handler)))


def test_publish_posts_the_file_with_the_secret(tmp_path):
    seen = {}

    def handler(request):
        seen.update(method=request.method, path=request.url.path, auth=request.headers["authorization"],
                    type=request.headers["content-type"], body=json.loads(request.content))
        return httpx.Response(200, json={"stored": 3})

    doc = tmp_path / "listings.json"
    doc.write_text(json.dumps({"listings": [], "groups": []}))
    assert site(handler).publish(doc) == 3
    assert seen == {"method": "POST", "path": "/api/publish", "auth": f"Bearer {SECRET}", "type": "application/json",
                    "body": {"listings": [], "groups": []}}


def test_reports_entries_and_what_can_be_done_to_them():
    calls = []

    def handler(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        if request.method == "GET":
            return httpx.Response(200, json=[{"id": "a"}])
        return httpx.Response(200, json={"changed": len(body["ids"])})

    s = site(handler)
    assert s.reports() == [{"id": "a"}]
    assert s.entries() == [{"id": "a"}]
    s.ack(["a"])
    assert s.restore(["a", "b"]) == 2
    s.mark_read(["e1"])
    s.ack([])  # nothing to say: no call
    assert calls == [("GET", "/api/reports", None), ("GET", "/api/entries", None),
                     ("POST", "/api/reports", {"action": "ack", "ids": ["a"]}),
                     ("POST", "/api/reports", {"action": "restore", "ids": ["a", "b"]}),
                     ("POST", "/api/entries", {"action": "read", "ids": ["e1"]})]


def test_a_refusal_an_error_or_an_outage_is_a_site_error_without_the_secret():
    answers = [httpx.Response(401, json={"error": "unauthorized"}), httpx.Response(500, text=f"echo {SECRET}")]
    for answer in answers:
        with pytest.raises(SiteError) as caught:
            site(lambda request, a=answer: a).reports()
        assert SECRET not in str(caught.value)
    with pytest.raises(SiteError, match="401"):
        site(lambda request: answers[0]).reports()

    def down(request):
        raise httpx.ConnectError(f"refused, Authorization: Bearer {SECRET}", request=request)

    with pytest.raises(SiteError) as caught:
        site(down).entries()
    assert SECRET not in str(caught.value)


def test_settings_come_from_the_environment_first_then_the_env_file(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=from-file\nMAP_SITE_URL=https://file.example\nPUBLISH_SECRET=file-secret\n")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("MAP_SITE_URL", raising=False)
    monkeypatch.delenv("PUBLISH_SECRET", raising=False)
    assert load_key(env) == "from-file"
    s = site_from_env(env, httpx.Client())
    assert (s.base_url, s.secret) == ("https://file.example", "file-secret")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-env")
    monkeypatch.setenv("MAP_SITE_URL", "https://env.example")
    assert load_key(env) == "from-env"
    assert site_from_env(env, httpx.Client()).base_url == "https://env.example"


def test_a_missing_setting_names_itself_not_a_value(tmp_path, monkeypatch):
    monkeypatch.delenv("MAP_SITE_URL", raising=False)
    monkeypatch.delenv("PUBLISH_SECRET", raising=False)
    env = tmp_path / ".env"
    env.write_text("PUBLISH_SECRET=file-secret\n")
    with pytest.raises(SystemExit, match="MAP_SITE_URL") as caught:
        site_from_env(env, httpx.Client())
    assert "file-secret" not in str(caught.value)


@pytest.mark.parametrize("answer", [httpx.Response(200, text="<html>a proxy's page</html>"),
                                    httpx.Response(301, headers={"Location": "https://elsewhere.example/"}),
                                    httpx.Response(200, json={"something": "else"})])
def test_an_answer_that_isnt_the_functions_is_a_site_error(tmp_path, answer):
    doc = tmp_path / "listings.json"
    doc.write_text('{"listings": [], "groups": []}')
    with pytest.raises(SiteError) as caught:
        site(lambda request: answer).publish(doc)
    assert SECRET not in str(caught.value) and "/api/publish" in str(caught.value)
    with pytest.raises(SiteError):
        site(lambda request: answer).reports()  # none of the three is a list of reports


def test_the_secret_only_travels_over_https_except_to_this_mac(tmp_path, monkeypatch):
    monkeypatch.setenv("PUBLISH_SECRET", SECRET)
    for url in ("http://nyc-giving-map.netlify.app", "ftp://map.example"):
        monkeypatch.setenv("MAP_SITE_URL", url)
        with pytest.raises(SystemExit) as caught:
            site_from_env(tmp_path / ".env", httpx.Client())
        assert SECRET not in str(caught.value) and "https" in str(caught.value)
    for url in ("https://nyc-giving-map.netlify.app", "http://localhost:43286", "http://127.0.0.1:43286"):
        monkeypatch.setenv("MAP_SITE_URL", url)
        assert site_from_env(tmp_path / ".env", httpx.Client()).base_url == url


DAY = {"visits": 3, "people": 2, "peopleNewThisMonth": 1, "opened": 1, "openers": 1, "openersNewThisMonth": 1, "out": 0,
       "listings": {"a": {"title": "Pantry shift", "opened": 1, "out": 0}}}


def test_visitors_asks_for_the_days_from_a_date_on():
    seen = {}

    def handler(request):
        seen.update(method=request.method, path=request.url.path, since=request.url.params.get("since"),
                    auth=request.headers["authorization"])
        return httpx.Response(200, json={"2026-12-07": DAY})

    assert site(handler).visitors(date(2026, 12, 1)) == {"2026-12-07": DAY}
    assert seen == {"method": "GET", "path": "/api/visitors", "since": "2026-12-01", "auth": f"Bearer {SECRET}"}


def test_visitors_refuses_an_answer_that_is_not_days_of_counts():
    for answer in ([], {"2026-12-07": 3}, {"yesterday": DAY}, {"2026-12-07": {"visits": 3}},
                   {"2026-12-07": {**DAY, "people": "2"}}, {"2026-12-07": {**DAY, "listings": []}}):
        with pytest.raises(SiteError):
            site(lambda request, a=answer: httpx.Response(200, json=a)).visitors(date(2026, 12, 1))
