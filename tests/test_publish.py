from dataclasses import replace
from datetime import datetime, timedelta

import httpx

from givingmap.listing import NY, Decision, Evidence, Place, RawListing
from givingmap.publish import gate

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=NY)
PLACE = Place(40.69, -73.97, "address", "Fort Greene")
RAW = RawListing("https://x.org/drive", "Winter coat drive", "Bring new or gently used coats to the lobby. Through Dec 10.",
                 datetime(2026, 12, 9, 10, tzinfo=NY), datetime(2026, 12, 9, 14, tzinfo=NY), "332 Myrtle Ave, Brooklyn", "calendars")
DECISION = Decision(kind="drive", in_nyc=True, runs_food_program=False, filters=("clothes",), title="Winter coat drive",
                    group=None, start=RAW.start, end=RAW.end, address="332 Myrtle Ave, Brooklyn", neighborhood=None,
                    what_helps="Bring coats", who_can_come=None,
                    evidence=Evidence("Bring new or gently  used COATS", "Through Dec 10", "332 Myrtle Ave"), confidence="high")


def verdict(raw=RAW, decision=DECISION, place=PLACE, ok=None, now=NOW):
    return gate(raw, decision, place, ok, now)


def test_a_good_listing_is_live():
    assert verdict().live and verdict().reason is None


def test_each_failure_is_held_with_its_reason():
    assert verdict(decision=replace(DECISION, in_nyc=False)).reason == "not in NYC"
    assert verdict(place=None).reason == "no place"
    assert verdict(ok="dead link").reason == "dead link"
    assert verdict(now=datetime(2026, 12, 9, 15, tzinfo=NY)).reason == "over"
    no_end = replace(RAW, end=None)
    assert verdict(raw=no_end, decision=replace(DECISION, end=None), now=datetime(2026, 12, 10, 0, 1, tzinfo=NY)).reason == "over"
    assert verdict(decision=replace(DECISION, evidence=Evidence("Bring coats", None, "332 Myrtle"))).reason == "unsupported date or place"
    assert verdict(decision=replace(DECISION, evidence=Evidence("Bring coats", "Dec 9", None))).reason == "unsupported date or place"
    assert verdict(decision=replace(DECISION, evidence=Evidence("Bring new or gently used coats", "Saturday at noon", "332 Myrtle"))).reason == "quote not in source"
    assert not verdict(ok="link unconfirmed").live


def test_an_ongoing_drive_is_live():
    raw = replace(RAW, start=NOW - timedelta(days=3), end=NOW + timedelta(days=2))
    assert verdict(raw=raw, decision=replace(DECISION, start=raw.start, end=raw.end)).live


def test_midnight_with_no_end_lasts_the_day():
    raw = replace(RAW, start=datetime(2026, 12, 8, 0, 0, tzinfo=NY), end=None)
    assert verdict(raw=raw, decision=replace(DECISION, start=None, end=None)).live


def test_a_start_time_with_no_end_lasts_its_day():
    # A weekend event listed by its first morning only used to leave the map the minute it began.
    raw = replace(RAW, end=None)  # starts Dec 9, 10 AM
    decision = replace(DECISION, end=None)
    for now in (datetime(2026, 12, 9, 11, tzinfo=NY), datetime(2026, 12, 9, 23, 59, tzinfo=NY)):
        assert verdict(raw=raw, decision=decision, now=now).live
    assert verdict(raw=raw, decision=decision, now=datetime(2026, 12, 10, 0, 1, tzinfo=NY)).reason == "over"


def test_quotes_with_ellipses_are_checked_piece_by_piece():
    ev = Evidence("Bring new … coats to the lobby", "Through Dec 10", "332 Myrtle Ave")
    assert verdict(decision=replace(DECISION, evidence=ev)).live


def test_link_state_tries_head_then_get():
    from givingmap.publish import link_state

    seen = []

    def handler(request):
        seen.append(request.method)
        if request.url.path == "/gone":
            return httpx.Response(404)
        if request.method == "HEAD":
            return httpx.Response(405)
        return httpx.Response(200, text="ok")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert link_state("https://x.org/page", client) == "ok" and seen == ["HEAD", "GET"]
    assert link_state("https://x.org/gone", client) == "dead"


def test_quotes_of_the_labelled_lines_the_model_saw_count():
    ev = Evidence("Bring new or gently used coats; to the lobby", "Starts: 2026-12-09T10:00 Ends: 2026-12-09T14:00", "Where: 332 Myrtle Ave")
    assert verdict(decision=replace(DECISION, evidence=ev)).live


def test_quoted_pieces_are_checked_one_by_one():
    ev = Evidence('"Bring new or gently used coats" and "to the lobby"', 'Title: "Winter coat drive"', "332 Myrtle Ave")
    assert verdict(decision=replace(DECISION, evidence=ev)).live
    made_up = Evidence('"Bring new coats" and "free pizza for everyone"', "Through Dec 10", "332 Myrtle Ave")
    assert verdict(decision=replace(DECISION, evidence=made_up)).reason == "quote not in source"


def test_a_midnight_start_whose_end_is_the_start_lasts_the_day():
    midnight = datetime(2026, 12, 8, 0, 0, tzinfo=NY)
    raw = replace(RAW, start=midnight, end=midnight)
    assert verdict(raw=raw, decision=replace(DECISION, start=None, end=None)).live


def _client(answers: dict[str, object]):
    """Answers per path: a status for both HEAD and GET, or an exception to raise."""
    def handler(request):
        answer = answers[request.url.path]
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_link_state_tells_a_refusal_from_a_dead_link():
    # A name that doesn't resolve is unconfirmed, not dead: an offline Mac or a flaky resolver says the same
    # thing as a domain that is gone, and the 7-day grace covers the blip.
    import socket

    from givingmap.publish import link_state

    no_name = httpx.ConnectError("[Errno 8] nodename nor servname provided")
    no_name.__cause__ = socket.gaierror(8, "nodename nor servname provided")
    client = _client({"/ok": 200, "/bot": 403, "/busy": 429, "/down": 503, "/gone": 404, "/removed": 410,
                      "/nobody": no_name, "/slow": httpx.ReadTimeout("timed out")})
    states = {p: link_state(f"https://x.org{p}", client) for p in ("/ok", "/bot", "/busy", "/down", "/gone", "/removed", "/nobody", "/slow")}
    assert states == {"/ok": "ok", "/bot": "unconfirmed", "/busy": "unconfirmed", "/down": "unconfirmed",
                      "/gone": "dead", "/removed": "dead", "/nobody": "unconfirmed", "/slow": "unconfirmed"}


def test_a_school_event_the_school_deleted_is_a_dead_link():
    # Edlio answers 200 for an event number it no longer has, with "No event found." in the page
    # (mhbx.org, 2026-12-08: the event had left the school's own feed). Other sites' words are never read.
    from givingmap.publish import link_state

    gone = "<html><body><h1>Event</h1><p>No event found.</p></body></html>"
    pages = {"6034799": gone, "6349123": "<html><body><h1>Club Holiday Show</h1><p>When: Mon, December 21</p></body></html>"}

    def handler(request):
        if request.url.path == "/apps/events2/event.jsp":
            return httpx.Response(200, text=pages[request.url.params["eREC_ID"]])
        return httpx.Response(200, text=gone)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert link_state("https://www.mhbx.org/apps/events2/event.jsp?eREC_ID=6034799&id=0", client) == "dead"
    assert link_state("https://www.ps60.org/apps/events2/event.jsp?eREC_ID=6349123&id=0", client) == "ok"
    assert link_state("https://blog.example/no-event-found", client) == "ok"


def test_link_problem_gives_a_refusing_site_seven_days():
    from datetime import date

    from givingmap.publish import link_problem

    today = date(2026, 12, 8)
    assert link_problem({"state": "ok", "checked": "2026-12-08", "last_ok": "2026-12-08"}, today) is None
    assert link_problem({"state": "unconfirmed", "checked": "2026-12-08", "last_ok": "2026-12-05"}, today) is None
    assert link_problem({"state": "unconfirmed", "checked": "2026-12-08", "last_ok": "2026-11-29"}, today) == "link unconfirmed"
    assert link_problem({"state": "unconfirmed", "checked": "2026-12-08", "last_ok": None}, today) == "link unconfirmed"
    assert link_problem({"state": "dead", "checked": "2026-12-08", "last_ok": "2026-12-07"}, today) == "dead link"


def test_the_gate_holds_a_listing_with_a_link_problem():
    assert verdict(ok="link unconfirmed").reason == "link unconfirmed"
    assert verdict(ok=None).live
