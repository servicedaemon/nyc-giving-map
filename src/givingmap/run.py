"""One run: read new listings, sort them with the AI, place, check, merge, and write the map's data."""

import hashlib
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from .listing import Decision, Listing, Occurrence, RawListing, listing_json, start_and_end
from . import nycfun
from .loitering import read_new
from .merge import merge
from .place import geocode, geosearch, load_neighborhoods, place_for
from .publish import gate, link_problem, link_state
from .registry import event_listing, expand, load_events, load_groups, load_standing, stale
from .venues import load_venues
from .sort.client import ModelClient
from .sort.sorter import DecisionCache, OverBudget, Spend, decide, screen_answers
from .taxonomy import taxonomy_json

CREDIT = "Some event data from Loitering NYC"
CREDIT_WITH_NYCFUN = "Some event data from Loitering NYC and NYC Fun Events"
GIVING_KINDS = {"volunteer", "fundraiser", "drive"}
WEEK = 7


@dataclass
class Summary:
    live_by_tab: dict[str, int]
    held_by_reason: dict[str, int]
    groups: int
    standing: int
    dollars: float
    live_next_7_days: dict[str, int] = field(default_factory=dict)
    screened: int = 0
    decided_now: int = 0
    errors: int = 0
    over_budget: bool = False
    skipped_decisions: int = 0

    @classmethod
    def from_json(cls, d: dict) -> "Summary":
        """A summary saved by an earlier day (last_published.json); fields it predates take their defaults."""
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


class Offline(RuntimeError):
    pass


def load_json(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def _listing(raw: RawListing, decision: Decision, place, now: datetime) -> Listing:
    occurrence = Occurrence(*start_and_end(raw, decision))
    return Listing(
        id=hashlib.sha1(raw.url.encode()).hexdigest()[:12], tab=decision.tab, filters=decision.filters,
        title=decision.title or raw.title, group=decision.group, place=place, occurrences=(occurrence,),
        what_helps=decision.what_helps, who=decision.who_can_come, link=raw.link, source=raw.source,
        last_seen=now.date(), where=decision.address or raw.location, series=raw.title,
    )


def _sort(raws, client, cache, state, *, offline, budget, max_new, spend, errors, summary) -> dict[str, Decision]:
    """Decisions for every listing: cached ones as they are, new ones screened by Haiku and decided by Sonnet."""
    decisions = {raw.url: d for raw in raws if (d := cache.get(raw)) is not None}
    if offline:
        return decisions
    rejected, kept = set(state["rejected"]), set(state["kept"])
    fresh = [raw for raw in raws if raw.url not in decisions]
    to_screen = [raw for raw in fresh if raw.url not in kept]
    if max_new is not None:
        to_screen = to_screen[:max_new]
    try:
        answers = screen_answers(to_screen, client, spend=spend, budget=budget, errors=errors)
    except OverBudget as stop:
        summary.over_budget, answers = True, stop.answers  # keep what was paid for
    summary.screened = sum(a is not None for a in answers.values())
    rejected |= {url for url, a in answers.items() if a is False}
    kept |= {url for url, a in answers.items() if a is True}
    state["rejected"], state["kept"] = sorted(rejected), sorted(kept)
    if not summary.over_budget:
        to_decide = [raw for raw in fresh if raw.url in kept]
        before = len(decisions)
        try:
            decisions |= decide(to_decide, client, cache, spend=spend, budget=budget, errors=errors)
            summary.decided_now = len(decisions) - before
        except OverBudget:
            summary.over_budget = True
    # Decisions bought before a stop are in the cache.
    return decisions | {raw.url: d for raw in fresh if raw.url not in decisions and (d := cache.get(raw)) is not None}


def _links(urls: list[str], http: httpx.Client, cache: dict, today: date, offline: bool) -> dict[str, str | None]:
    """Each link checked at most once a day, and its problem if any; offline, the last answer stands (or the
    link is trusted)."""
    day = today.isoformat()
    todo = [] if offline else [u for u in urls if cache.get(u, {}).get("checked") != day]
    with ThreadPoolExecutor(max_workers=8) as pool:
        for url, state in zip(todo, pool.map(lambda u: link_state(u, http), todo)):
            last_ok = day if state == "ok" else cache.get(url, {}).get("last_ok")
            cache[url] = {"state": state, "checked": day, "last_ok": last_ok}
    return {u: link_problem(cache[u], today) if u in cache else None for u in urls}


def run(*, data_dir: Path, site_dir: Path, registry_dir: Path, client: ModelClient, http: httpx.Client, now: datetime,
        budget: float = 10, window: int = 28, max_new: int | None = None, offline: bool = False,
        extra: list[tuple[RawListing, Decision]] = ()) -> Summary:
    """`extra` holds pairs already decided elsewhere (newsletters, entries): they skip screening and go through
    placing, the gate, link checks and merging like the rest."""
    summary = Summary({}, {}, 0, 0, 0.0)
    neighborhoods = load_neighborhoods(data_dir / "neighborhoods.csv")  # first, so a missing file costs no AI call
    spend, errors = Spend(), []
    state = load_json(data_dir / "state.json", {"rejected": [], "kept": []})
    raws = read_new(data_dir / "events.parquet", set(state["rejected"]), window, now=now)
    fun_file, credit = data_dir / nycfun.FILE, CREDIT  # fetched by the morning job
    if fun_file.exists():
        try:  # Loitering has the say on a link both list
            raws += nycfun.read_new(fun_file, {*state["rejected"], *(r.url for r in raws)}, window, now=now)
            credit = CREDIT_WITH_NYCFUN
        except (OSError, ValueError, KeyError, TypeError) as error:  # the map is built without it, and the note says so
            errors.append((nycfun.FEED, f"read: {type(error).__name__}: {error}"[:300]))
    cache = DecisionCache(data_dir / "decisions.jsonl")
    decisions = _sort(raws, client, cache, state, offline=offline, budget=budget, max_new=max_new,
                      spend=spend, errors=errors, summary=summary)
    save_json(data_dir / "state.json", state)
    for raw, d in extra:
        decisions[raw.url] = d
    raws = [*raws, *(raw for raw, _ in extra)]

    # Place and check.
    geocodes = load_json(data_dir / "geocodes.json", {})

    def fetch(text: str) -> dict:
        if offline:
            raise Offline(text)
        return geosearch(text, http)

    venues = load_venues(registry_dir / "venues.toml")
    held, leads, candidates = [], [], []
    for raw in raws:
        d = decisions.get(raw.url)
        if d is None:
            continue
        if d.runs_food_program or d.kind == "help_for_recipients":
            leads.append({"group": d.group, "title": d.title, "url": raw.url, "kind": d.kind, "in_nyc": d.in_nyc})
        if d.kind not in GIVING_KINDS:
            continue
        if not d.filters:
            held.append((raw, d, "no filter"))
            continue
        try:
            place = place_for(d, fetch, geocodes, neighborhoods, venues)
        except (Offline, httpx.HTTPError):
            place = None
        verdict = gate(raw, d, place, None, now)  # the link is checked once the rest passes
        if verdict.live:
            candidates.append((raw, d, place))
        else:
            held.append((raw, d, verdict.reason))
    venues_not_found = []  # a typo in venues.toml would otherwise only show as listings held for no place
    for listed in dict.fromkeys(venues.values()):
        try:
            if geocode(listed, fetch, geocodes) is None:
                venues_not_found.append(listed)
        except (Offline, httpx.HTTPError):
            pass
    if not offline:
        save_json(data_dir / "geocodes.json", geocodes)

    link_cache = load_json(data_dir / "links.json", {})
    problems = _links([raw.link for raw, _, _ in candidates], http, link_cache, now.date(), offline)
    if not offline:
        save_json(data_dir / "links.json", link_cache)
    dated = []
    for raw, d, place in candidates:
        verdict = gate(raw, d, place, problems[raw.link], now)
        if verdict.live:
            dated.append(_listing(raw, d, place, now))
        else:
            held.append((raw, d, verdict.reason))

    # Standing shifts and groups, from the curated registry.
    shifts = load_standing(registry_dir / "standing.toml")
    standing = [l for l in (expand(s, now.date(), window) for s in shifts) if l.occurrences]
    # Dated events from the registry: shown until they end, and like standing shifts never link-checked.
    events = [event_listing(e) for e in load_events(registry_dir / "events.toml")
              if e.end > now and e.start < now + timedelta(days=window)]
    groups = load_groups(registry_dir / "groups.toml")
    checks = {c["id"]: c for c in load_json(data_dir / "group-checks.json", {}).get("groups", [])}
    listings = merge(dated + standing + events)

    site_data = site_dir / "data"
    save_json(site_data / "listings.json", {
        "built": now.isoformat(timespec="minutes"),
        "credit": credit,
        "listings": [listing_json(l) for l in listings],
        "groups": [_group_json(g, checks.get(g.id)) for g in groups if (checks.get(g.id) or {}).get("link_state") != "dead"],
    })
    save_json(site_data / "taxonomy.json", taxonomy_json())

    summary.live_by_tab = dict(Counter(l.tab for l in listings))
    week_end = now + timedelta(days=WEEK)
    summary.live_next_7_days = dict(Counter(l.tab for l in listings if any(o.start < week_end and (o.end or o.start) >= now for o in l.occurrences)))
    summary.held_by_reason = dict(Counter(reason for _, _, reason in held))
    summary.groups = len(groups)
    summary.standing = len(shifts)
    summary.dollars = round(spend.dollars, 4)
    summary.errors = len(errors)
    summary.skipped_decisions = cache.skipped
    save_json(data_dir / "health.json", {
        "built": now.isoformat(timespec="minutes"),
        "summary": summary.__dict__,
        # address and pin are what suggest-venues needs to look up a venue nothing could place.
        "held": [{"url": raw.url, "title": d.title or raw.title, "reason": reason, "address": d.address,
                  "pin": list(raw.pin) if raw.pin else None} for raw, d, reason in held],
        "errors": [{"url": u, "error": e} for u, e in errors],
        "food_program_leads": leads,
        "stale_registry": [e.id for e in stale([*shifts, *groups], now.date())],
        "venues_not_found": venues_not_found,
    })
    return summary


def _group_json(g, check: dict | None) -> dict:
    return {
        "id": g.id, "tab": "donate", "filters": list(g.filters), "title": g.title, "where": g.where,
        "neighborhood": g.neighborhood, "lat": g.lat, "lon": g.lon, "hours": g.hours, "takes": g.takes,
        "link": g.link, "registered": (check or {}).get("registered"), "neighborhood_group": g.neighborhood_group,
        "checked": g.checked.isoformat(),
    }

