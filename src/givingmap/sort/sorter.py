"""Haiku screens, Sonnet decides; every decision is cached so a listing is read once."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic

from ..listing import Decision, Evidence, RawListing
from .client import Answer, AnswerError, ModelClient
from .prompts import DECIDE_SCHEMA, DECIDE_SYSTEM, SCREEN_SCHEMA, SCREEN_SYSTEM, listing_text

SCREEN_MODEL = "claude-haiku-5-5"
DECIDE_MODEL = "claude-sonnet-5-5"
WORKERS = 6

# Dollars per million tokens (read, written).
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.00, 10.00)}

CALL_ERRORS = (anthropic.APIError, AnswerError, ValueError)


class OverBudget(RuntimeError):
    """The budget is spent. `answers` holds what was bought before the guard stopped the work."""

    def __init__(self, message: str, answers: dict | None = None) -> None:
        super().__init__(message)
        self.answers = answers or {}


class Spend:
    """Dollars spent this run, from token counts."""

    def __init__(self) -> None:
        self._dollars = 0.0
        self._lock = threading.Lock()

    def add(self, model: str, input_tokens: int, output_tokens: int) -> None:
        read, written = PRICES[model]
        with self._lock:
            self._dollars += (input_tokens * read + output_tokens * written) / 1_000_000

    @property
    def dollars(self) -> float:
        return self._dollars

    def check(self, budget: float | None) -> None:
        if budget is not None and self._dollars >= budget:
            raise OverBudget(f"spent ${self._dollars:.2f} of a ${budget:.2f} budget")


def _key(raw: RawListing) -> str:
    return f"{raw.url}#{raw.content_hash()}"


class DecisionCache:
    """Decisions in a JSONL file, keyed by URL plus content hash."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._decisions: dict[str, Decision] = {}
        # A line torn by an interrupted run, or a record from an older taxonomy, is skipped and counted: that
        # listing is decided again, which an unattended run can afford and a crash can't.
        self.skipped = 0
        for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else ():
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                self._decisions[record["key"]] = Decision.from_json(record["decision"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                self.skipped += 1

    def get(self, raw: RawListing) -> Decision | None:
        return self._decisions.get(_key(raw))

    def put(self, raw: RawListing, decision: Decision, answer: Answer) -> None:
        record = {"key": _key(raw), "url": raw.url, "decision": decision.to_json(), "refused": answer.refused,
                  "input_tokens": answer.input_tokens, "output_tokens": answer.output_tokens}
        with self._lock:
            self._decisions[record["key"]] = decision
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _refused(raw: RawListing) -> Decision:
    """A listing no model would read: kept off the map, and not asked again."""
    return Decision(kind="not_giving", in_nyc=False, runs_food_program=False, filters=(), title=raw.title, group=None,
                    start=None, end=None, address=None, neighborhood=None, what_helps=None, who_can_come=None,
                    evidence=Evidence("", None, None), confidence="low")


def _each(items, work):
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return list(pool.map(work, items))


def screen_answers(raws: list[RawListing], client: ModelClient, *, spend: Spend | None = None,
                   budget: float | None = None, errors: list | None = None) -> dict[str, bool | None]:
    """Haiku's answer per URL: True (maybe giving), False, or None when the call failed.

    When the budget runs out, raises OverBudget carrying the answers already paid for.
    """
    spend = spend or Spend()
    stopped: list[OverBudget] = []

    def one(raw: RawListing) -> bool | None:
        try:
            spend.check(budget)
        except OverBudget as stop:
            stopped.append(stop)
            return None
        try:
            answer = client.ask(SCREEN_MODEL, SCREEN_SYSTEM, listing_text(raw), SCREEN_SCHEMA)
        except CALL_ERRORS as error:
            if errors is not None:
                errors.append((raw.url, f"screen: {type(error).__name__}: {error}"[:300]))
            return None
        spend.add(SCREEN_MODEL, answer.input_tokens, answer.output_tokens)
        if answer.refused:
            return True  # unsure, so Sonnet reads it
        return bool(answer.data and answer.data.get("maybe_giving"))

    answers = {raw.url: result for raw, result in zip(raws, _each(raws, one))}
    if stopped:
        raise OverBudget(str(stopped[0]), {url: a for url, a in answers.items() if a is not None})
    return answers


def screen(raws: list[RawListing], client: ModelClient, **kwargs) -> list[RawListing]:
    """The listings Haiku marks as maybe a way to give."""
    answers = screen_answers(raws, client, **kwargs)
    return [raw for raw in raws if answers[raw.url] is True]


def decide(raws: list[RawListing], client: ModelClient, cache: DecisionCache, *, spend: Spend | None = None,
           budget: float | None = None, errors: list | None = None) -> dict[str, Decision]:
    """Sonnet's decision per URL, from the cache when the listing hasn't changed."""
    spend = spend or Spend()

    def one(raw: RawListing) -> Decision | None:
        cached = cache.get(raw)
        if cached is not None:
            return cached
        spend.check(budget)
        try:
            answer = client.ask(DECIDE_MODEL, DECIDE_SYSTEM, listing_text(raw), DECIDE_SCHEMA)
            spend.add(DECIDE_MODEL, answer.input_tokens, answer.output_tokens)
            decision = _refused(raw) if answer.refused else Decision.from_json(answer.data or {})
        except CALL_ERRORS as error:
            if errors is not None:
                errors.append((raw.url, f"decide: {type(error).__name__}: {error}"[:300]))
            return None
        cache.put(raw, decision, answer)
        return decision

    return {raw.url: d for raw, d in zip(raws, _each(raws, one)) if d is not None}
