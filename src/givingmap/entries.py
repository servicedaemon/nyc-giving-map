"""Entries visitors add (design 4e): a link and an optional line, read and checked like everything else.

The page is the only source. The visitor's line points Sonnet at the right part of the page but is never in the
listing's text, so the gate's quote check reads only the page. A dated shift, fundraiser or drive goes through
the day's run; a group taking donations all year goes to the monthly page of new groups; anything else is held,
and a page that didn't answer is tried again on Mondays.

Visitors' links are fetched from Ava's Mac and from GitHub's servers, so a link to a private or local address
is never requested, at any hop.
"""

import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from . import jsonl
from .listing import Decision, RawListing, ny_datetime
from .netsafe import HOPS, Resolve, public_url
from .netsafe import resolve as _resolve
from .loitering import DESCRIPTION_LIMIT
from .publish import current_pairs
from .robots import RobotsCache
from .run import GIVING_KINDS
from .sort.client import ModelClient
from .sort.prompts import DECIDE_SCHEMA, DECIDE_SYSTEM, entry_text
from .sort.sorter import CALL_ERRORS, DECIDE_MODEL, Spend

ENTRIES_PER_RUN = 20
RETRIES = 4  # Monday reads of a page that didn't answer
ROBOTS_AGENT = "NYCGivingMap"
PAGE_BYTES = 2_000_000
UNREADABLE = "page can't be read"
FAILED = "reading it failed 3 times"
TRIES = 3  # runs in which reading one entry may fail before it is held, so it can't block the ones behind it
NOT_GIVING = "not a way to give"


@dataclass(frozen=True)
class EntryResult:
    id: str
    kind: Literal["listing", "group", "held"]
    pair: tuple[RawListing, Decision] | None
    lead: dict | None
    reason: str | None
    retry: bool


@dataclass(frozen=True)
class EntriesResult:
    results: list[EntryResult]  # every entry settled this run, read now or answered from the cache
    waiting: int


class PageError(Exception):
    def __init__(self, retry: bool):
        super().__init__(UNREADABLE)
        self.retry = retry


def fetch_page(url: str, http: httpx.Client, robots: RobotsCache, resolve: Resolve) -> tuple[str, str]:
    """The page's final address and its HTML, following at most HOPS redirects, each checked before it is
    requested."""
    for _ in range(HOPS + 1):
        if not public_url(url, resolve):
            raise PageError(retry=False)
        verdict = robots.check(url)
        if verdict != "allowed":
            raise PageError(retry=verdict == "unreachable")
        try:
            with http.stream("GET", url, follow_redirects=False) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                if response.status_code >= 400:
                    raise PageError(retry=response.status_code not in (404, 410))
                if "html" not in response.headers.get("content-type", ""):
                    raise PageError(retry=False)
                body = b""
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > PAGE_BYTES:
                        break
                return url, body[:PAGE_BYTES].decode(response.encoding or "utf-8", "replace")
        except httpx.HTTPError:
            raise PageError(retry=True) from None
    raise PageError(retry=False)


def _events(node):
    """schema.org Event objects anywhere in a JSON-LD tree."""
    if isinstance(node, list):
        for item in node:
            yield from _events(item)
    elif isinstance(node, dict):
        kinds = node.get("@type")
        kinds = kinds if isinstance(kinds, list) else [kinds]
        if any(isinstance(k, str) and k.endswith("Event") for k in kinds):
            yield node
        yield from _events(node.get("@graph"))


def _place(location) -> str | None:
    if isinstance(location, list):
        location = location[0] if location else None
    if isinstance(location, str):
        return location.strip() or None
    if not isinstance(location, dict):
        return None
    address = location.get("address")
    if isinstance(address, dict):
        address = ", ".join(str(address[k]).strip() for k in ("streetAddress", "addressLocality") if address.get(k))
    parts = [str(p).strip() for p in (location.get("name"), address) if p and str(p).strip()]
    return ", ".join(dict.fromkeys(parts)) or None


def page_facts(html: str) -> tuple[str | None, str | None, datetime | None, datetime | None, str | None]:
    """The page's title, its text (cut as stage 1 cuts descriptions), and the start, end and place from its own
    schema.org Event data when it has some."""
    soup = BeautifulSoup(html, "html.parser")
    start = end = place = None
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            event = next(_events(json.loads(script.string or "")), None)
        except json.JSONDecodeError:
            continue
        if event:
            start, end, place = ny_datetime(event.get("startDate")), ny_datetime(event.get("endDate")), _place(event.get("location"))
            break
    title = " ".join(soup.title.get_text().split()) if soup.title else None
    for tag in soup(["script", "style", "noscript", "nav", "header", "footer", "title"]):
        tag.decompose()
    text = "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())
    return title or None, text[:DESCRIPTION_LIMIT] or None, start, end, place


def read_entry(entry: dict, client: ModelClient, http: httpx.Client, robots: RobotsCache, spend: Spend,
               resolve: Resolve = _resolve) -> EntryResult:
    """One entry. A failed model call raises, so the entry waits for the next run."""
    link = entry["link"]
    try:
        final, html = fetch_page(link, http, robots, resolve)
    except PageError as error:
        return EntryResult(entry["id"], "held", None, None, UNREADABLE, error.retry)
    title, text, start, end, place = page_facts(html)
    raw = RawListing(url=link, title=title or link, description=text, start=start, end=end, location=place,
                     source="entry", page=final if final != link else None)
    answer = client.ask(DECIDE_MODEL, DECIDE_SYSTEM, entry_text(raw, entry.get("note")), DECIDE_SCHEMA)
    spend.add(DECIDE_MODEL, answer.input_tokens, answer.output_tokens)
    if answer.refused or not answer.data:
        return EntryResult(entry["id"], "held", None, None, NOT_GIVING, False)
    decision = Decision.from_json(answer.data)
    if decision.kind in GIVING_KINDS and (raw.start or decision.start):
        return EntryResult(entry["id"], "listing", (raw, decision), None, None, False)
    if decision.kind != "not_giving" or decision.runs_food_program:
        lead = {"group": decision.group or raw.title, "title": decision.title, "url": link, "kind": "entry",
                "in_nyc": decision.in_nyc}
        return EntryResult(entry["id"], "group", None, lead, None, False)
    return EntryResult(entry["id"], "held", None, None, NOT_GIVING, False)


def _record(entry: dict, result: EntryResult, tries: int, now: datetime) -> dict:
    return {"link": entry["link"], "entry": entry, "kind": result.kind, "reason": result.reason, "retry": result.retry,
            "tries": tries, "lead": result.lead, "read": now.isoformat(timespec="minutes"),
            "pair": [result.pair[0].to_json(), result.pair[1].to_json()] if result.pair else None}


def _from_record(record: dict, entry_id: str) -> EntryResult:
    pair = record.get("pair")
    return EntryResult(entry_id, record["kind"],
                       (RawListing.from_json(pair[0]), Decision.from_json(pair[1])) if pair else None,
                       record.get("lead"), record.get("reason"), record.get("retry", False))


def read_entries(root: Path, entries: list[dict], client: ModelClient, http: httpx.Client, spend: Spend, budget: float,
                 *, monday: bool, now: datetime, resolve: Resolve = _resolve) -> EntriesResult:
    """New entries oldest first, at most ENTRIES_PER_RUN read, while the budget lasts; on Mondays, pages that
    didn't answer before are read again. A link already read is answered from data/entries.jsonl."""
    path = root / "data" / "entries.jsonl"
    records = jsonl.records(path)
    cache = {r["link"]: r for r in records if "link" in r and "kind" in r}
    failures = Counter(r["link"] for r in records if "link" in r and "failed" in r)
    todo = sorted((e for e in entries if e.get("status", "new") == "new"), key=lambda e: e.get("at", ""))
    retries = {r["link"] for r in cache.values() if r["kind"] == "held" and r.get("retry") and r.get("tries", 0) < RETRIES}
    if monday:
        todo += [cache[link]["entry"] for link in sorted(retries)]
    robots = RobotsCache(http, ROBOTS_AGENT, resolve=resolve)
    results, waiting, read, stopped = [], 0, 0, False
    for entry in todo:
        link = entry["link"]
        retry_now = monday and link in retries
        if link in cache and not retry_now:
            results.append(_from_record(cache[link], entry["id"]))
            continue
        if stopped or read >= ENTRIES_PER_RUN or spend.dollars >= budget:
            waiting += 1
            continue
        try:
            result = read_entry(entry, client, http, robots, spend, resolve)
        except Exception as error:  # a visitor's page is public input: one entry's failure never stops the morning
            jsonl.append(path, {"link": link, "failed": type(error).__name__, "at": now.isoformat(timespec="minutes")})
            failures[link] += 1
            if failures[link] < TRIES:
                # A failed model call likely fails for the next entry too, so the rest wait for the next run.
                stopped = stopped or isinstance(error, CALL_ERRORS)
                waiting += 1
                continue
            result = EntryResult(entry["id"], "held", None, None, FAILED, False)
        read += 1
        retries.discard(link)
        record = _record(entry, result, cache.get(link, {}).get("tries", 0) + 1, now)
        jsonl.append(path, record)
        cache[link] = record
        results.append(result)
    return EntriesResult(results, waiting)


def cached_pairs(root: Path, now: datetime) -> list[tuple[RawListing, Decision]]:
    """Every entry read as a listing whose date hasn't passed, for the day's run."""
    records = {r["link"]: r for r in jsonl.records(root / "data" / "entries.jsonl") if "link" in r}
    return current_pairs((r["pair"] for r in records.values() if r.get("pair")), now)
