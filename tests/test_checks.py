from datetime import date

import httpx

from givingmap.checks import check_groups
from givingmap.registry import Group


def group(id, ein=None, link="https://g.org/"):
    return Group(id=id, title="G", filters=("food",), where="1 Main St", lat=40.7, lon=-73.9, hours=None, takes=None,
                 link=link, ein=ein, checked=date(2026, 12, 8))


def client(status_for_ein: dict[str, int]):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "projects.propublica.org":
            ein = request.url.path.rsplit("/", 1)[1].removesuffix(".json")
            status = status_for_ein.get(ein, 404)
            body = {"organization": {"ein": int(ein), "name": "X", "subsection_code": 3}} if status == 200 else {}
            return httpx.Response(status, json=body)
        return httpx.Response(404 if "dead" in request.url.path else 403 if "refuses" in request.url.path else 200)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_registered_unregistered_and_neighborhood_groups():
    checks = {c.id: c for c in check_groups([group("food-bank", "133179546"), group("gone", "999999999"), group("fridge")], client({"133179546": 200}))}
    assert checks["food-bank"].registered is True and checks["food-bank"].link_state == "ok"
    assert checks["gone"].registered is False
    assert checks["fridge"].registered is None and checks["fridge"].revoked is None


def test_dead_links_are_flagged():
    [c] = check_groups([group("x", link="https://g.org/dead")], client({}))
    assert c.link_state == "dead"


def test_a_group_site_that_refuses_bots_is_unconfirmed_not_dead():
    [c] = check_groups([group("x", link="https://g.org/refuses")], client({}))
    assert c.link_state == "unconfirmed"
