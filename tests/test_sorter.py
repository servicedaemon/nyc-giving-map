from dataclasses import replace
from datetime import datetime

import pytest

from givingmap.listing import NY, RawListing
from givingmap.sort.client import Answer
from givingmap.sort.sorter import DecisionCache, OverBudget, Spend, decide, screen

SONNET, HAIKU = "claude-sonnet-5-5", "claude-haiku-5-5"


def raw(n: int, description: str = "Help pack food") -> RawListing:
    return RawListing(f"https://a.org/{n}", f"Pantry shift {n}", description, datetime(2026, 12, 9, 10, tzinfo=NY), None, "1 Main St, Brooklyn", "calendars")


DECISION = {
    "kind": "volunteer", "in_nyc": True, "runs_food_program": True, "filters": ["feed_people"],
    "title": "Pantry shift", "group": "A pantry", "start": "2026-12-09T10:00", "end": None,
    "address": "1 Main St, Brooklyn", "neighborhood": None, "what_helps": "Pack food.", "who_can_come": "Anyone.",
    "evidence": {"kind": "Help pack food", "date": "2026-12-09", "place": "1 Main St"}, "confidence": "high",
}


class FakeClient:
    def __init__(self, answers=None, refuse=False):
        self.calls: list[tuple[str, str]] = []
        self.answers = answers or {}
        self.refuse = refuse

    def ask(self, model, system, user, schema):
        self.calls.append((model, user))
        if self.refuse:
            return Answer(None, 100, 0, refused=True)
        if model == HAIKU:
            return Answer({"maybe_giving": any(k in user for k, v in self.answers.items() if v)}, 100, 5, refused=False)
        return Answer(DECISION, 2000, 250, refused=False)


def test_screen_keeps_exactly_the_maybes():
    client = FakeClient(answers={"Pantry shift 1\n": True, "Pantry shift 3\n": True})
    kept = screen([raw(1), raw(2), raw(3)], client)
    assert [r.url for r in kept] == ["https://a.org/1", "https://a.org/3"]
    assert all(m == HAIKU for m, _ in client.calls)


def test_decide_reads_each_listing_once(tmp_path):
    client = FakeClient()
    cache = DecisionCache(tmp_path / "decisions.jsonl")
    raws = [raw(1), raw(2), raw(3)]
    first = decide(raws, client, cache)
    assert set(first) == {r.url for r in raws} and first["https://a.org/1"].kind == "volunteer"
    again = decide(raws, client, DecisionCache(tmp_path / "decisions.jsonl"))  # a second run, cache from disk
    assert len(client.calls) == 3 and again == first
    assert all(m == SONNET for m, _ in client.calls)


def test_an_edited_description_is_decided_again(tmp_path):
    client = FakeClient()
    cache = DecisionCache(tmp_path / "d.jsonl")
    decide([raw(1)], client, cache)
    decide([raw(1, description="Help pack food and drive the van")], client, cache)
    assert len(client.calls) == 2


def test_a_refusal_is_cached_as_not_giving(tmp_path):
    client = FakeClient(refuse=True)
    cache = DecisionCache(tmp_path / "d.jsonl")
    d = decide([raw(1)], client, cache)["https://a.org/1"]
    assert d.kind == "not_giving" and d.confidence == "low"
    decide([raw(1)], client, DecisionCache(tmp_path / "d.jsonl"))
    assert len(client.calls) == 1


def test_spend_totals_and_guards():
    spend = Spend()
    spend.add(SONNET, 1_000_000, 0)
    assert spend.dollars == pytest.approx(2.00)
    spend.check(2.50)
    with pytest.raises(OverBudget):
        spend.check(1.50)
    spend.add(HAIKU, 1_000_000, 1_000_000)
    assert spend.dollars == pytest.approx(2.60)


def test_decide_stops_at_the_budget(tmp_path):
    client = FakeClient()
    spend = Spend()
    spend.add(SONNET, 1_000_000, 0)
    with pytest.raises(OverBudget):
        decide([raw(1)], client, DecisionCache(tmp_path / "d.jsonl"), spend=spend, budget=1.50)
    assert client.calls == []


def _cache_with_two(tmp_path, middle: str):
    from givingmap.listing import Decision

    path = tmp_path / "decisions.jsonl"
    cache = DecisionCache(path)
    for n in (1, 2):
        cache.put(raw(n), Decision.from_json(DECISION), Answer(DECISION, 1, 1, False))
    first, second = path.read_text().splitlines()
    path.write_text(f"{first}\n{middle}\n{second}\n")
    return DecisionCache(path)


def test_cache_skips_a_torn_line(tmp_path):
    cache = _cache_with_two(tmp_path, '{"key": "x", "dec')
    assert cache.get(raw(1)) is not None and cache.get(raw(2)) is not None
    assert cache.skipped == 1


def test_cache_skips_a_record_with_an_unknown_filter(tmp_path):
    import json

    stale = json.dumps({"key": "https://a.org/9#h", "url": "https://a.org/9", "decision": {**DECISION, "filters": ["made_up"]}})
    cache = _cache_with_two(tmp_path, stale)
    assert cache.skipped == 1 and cache.get(raw(2)) is not None
