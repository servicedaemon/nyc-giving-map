import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from givingmap.listing import NY, Decision, RawListing, real_end

SPIKE = Path(__file__).parent / "fixtures" / "spike" / "results" / "claude-sonnet-5-5.jsonl"


def first_answer() -> dict:
    if not SPIKE.exists():
        pytest.skip("needs the classifier spike's saved answers in tests/fixtures/spike/, which quote Loitering NYC's "
                    "listings and so stay out of git")
    record = json.loads(SPIKE.read_text(encoding="utf-8").splitlines()[0])
    return {**record["answer"], "in_nyc": True, "neighborhood": None}


def test_accepts_a_spike_answer():
    d = Decision.from_json(first_answer())
    assert d.kind == "not_giving" and d.in_nyc and d.neighborhood is None
    assert d.start == datetime(2026, 12, 12, 20, 0, tzinfo=ZoneInfo("America/New_York"))
    assert d.evidence.kind


def test_rejects_unknown_kind_and_filter():
    with pytest.raises(ValueError):
        Decision.from_json({**first_answer(), "kind": "party"})
    with pytest.raises(ValueError):
        Decision.from_json({**first_answer(), "kind": "volunteer", "filters": ["knitting"]})


def test_filters_dropped_for_non_giving_and_other_tabs():
    assert Decision.from_json({**first_answer(), "kind": "not_giving", "filters": ["feed_people"]}).filters == ()
    d = Decision.from_json({**first_answer(), "kind": "volunteer", "filters": ["feed_people", "give_blood"]})
    assert d.filters == ("feed_people",)


def test_content_hash_changes_with_description():
    raw = RawListing("https://x.org/e", "Coat drive", "Bring coats", datetime(2026, 12, 9, 10, tzinfo=NY), None, "1 Main St", "loitering")
    assert raw.content_hash() == replace(raw).content_hash()
    assert raw.content_hash() != replace(raw, description="Bring coats and hats").content_hash()


def test_an_end_no_later_than_the_start_is_no_end():
    start = first_answer()["start"]
    assert start and Decision.from_json({**first_answer(), "end": start}).end is None


def test_real_end():
    t, later = datetime(2026, 12, 11, 13, 30, tzinfo=NY), datetime(2026, 12, 11, 15, 0, tzinfo=NY)
    assert real_end(t, t) is None and real_end(later, t) is None
    assert real_end(t, later) == later and real_end(None, t) == t and real_end(t, None) is None


def test_a_whole_day_is_a_day_with_no_time():
    day = datetime(2026, 12, 16, 0, 0, tzinfo=NY)
    assert real_end(day, datetime(2026, 12, 17, 0, 0, tzinfo=NY)) is None  # midnight to midnight
    assert real_end(day, datetime(2026, 12, 16, 23, 59, tzinfo=NY)) is None  # 12 AM to 11:59 PM
    assert real_end(day, datetime(2026, 12, 18, 0, 0, tzinfo=NY)) == datetime(2026, 12, 17, 23, 59, tzinfo=NY)  # two whole days
    evening = datetime(2026, 12, 16, 20, 0, tzinfo=NY)
    assert real_end(evening, datetime(2026, 12, 17, 0, 0, tzinfo=NY)) == datetime(2026, 12, 17, 0, 0, tzinfo=NY)


def test_a_listing_is_its_own_member_and_json_carries_members():
    from datetime import date

    from givingmap.listing import Listing, Occurrence, Place, listing_json

    one = Listing(id="abc", tab="volunteer", filters=("help_neighbors",), title="T", group=None,
                  place=Place(40.7, -73.9, "address", None), occurrences=(Occurrence(datetime(2026, 12, 9, 10, tzinfo=NY), None),),
                  what_helps=None, who=None, link="https://x.org", source="calendars", last_seen=date(2026, 12, 8))
    assert one.members == ("abc",)
    assert listing_json(one)["members"] == ["abc"]


def test_a_standing_shift_has_its_own_id():
    from datetime import date, time

    from givingmap.registry import StandingShift, expand

    shift = StandingShift(id="kitchen", group="K", title="Cook", filters=("feed_people",), days=("sun",), start=time(9, 30),
                          end=time(14, 30), where="1 Main St", lat=40.7, lon=-73.9, who=None, link="https://k.org",
                          checked=date(2026, 12, 8))
    assert expand(shift, date(2026, 12, 8), 14).members == ("standing-kitchen",)
