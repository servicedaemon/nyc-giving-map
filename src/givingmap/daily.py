"""The morning's job: read the newsletters and the entries people sent, build the day's map, publish it unless
it collapsed, and write the health note. It composes the other modules and re-implements none of them.

Writes out/health.md (the note), out/problems.txt (one line per problem, empty when nothing broke) and
out/unnoted.json (the ids of reports the note names, acknowledged only after the note has gone out). On the first run
of a month it also writes that month's page of new groups to confirm, kept in data/reports/ and copied to
out/groups-page.md for the job to post.
"""

import json
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Callable

import httpx

from . import ledger, leads
from .checks import check_groups as check_all_groups
from .checks import write_checks
from .entries import cached_pairs as entry_pairs
from .entries import read_entries
from .health import MONTH_GUARD, RUN_BUDGET, collapse, note, problems, visitors_since
from .inbox import cached_pairs as mail_pairs
from .inbox import update_inbox
from .loitering import newest_scrape
from .mapsite import MapSite, SiteError
from .registry import load_groups
from .run import Summary, load_json, run, save_json
from .sort.client import ModelClient
from .sort.sorter import Spend


@dataclass(frozen=True)
class DailyResult:
    published: bool
    problems: list[str]
    note: str
    unnoted: list[str]


def _members(doc: dict) -> list[list[str]]:
    return [l.get("members") or [l["id"]] for l in doc.get("listings", [])]


def _changes(today: list[list[str]], last: list[list[str]] | None) -> tuple[int, int]:
    """Listings added and gone since the last published day, matched by member so a re-merged series is the
    same listing."""
    if last is None:
        return len(today), 0
    before, now = {m for ms in last for m in ms}, {m for ms in today for m in ms}
    return sum(not set(ms) & before for ms in today), sum(not set(ms) & now for ms in last)


def _monthly_page(root: Path, now: datetime) -> None:
    month, state_path = now.strftime("%Y-%m"), root / "data" / "state.json"
    copy = root / "out" / "groups-page.md"
    state = load_json(state_path, {})
    if state.get("groups_page") == month:
        copy.unlink(missing_ok=True)
        return
    text = leads.month_page(root, now.date())
    kept = root / "data" / "reports" / f"groups-to-confirm-{month}.md"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(text, encoding="utf-8")
    copy.write_text(text, encoding="utf-8")
    save_json(state_path, {**state, "groups_page": month})


def daily(*, root: Path, site: MapSite, client: ModelClient, http: httpx.Client, now: datetime,
          check_groups: Callable = check_all_groups) -> DailyResult:
    data, out = root / "data", root / "out"
    month = now.strftime("%Y-%m")
    budget = min(RUN_BUDGET, max(0.0, MONTH_GUARD - ledger.month_total(data / "spend.json", month)))
    monday = now.weekday() == 0
    site_errors: list[str] = []
    groups = load_groups(root / "registry" / "groups.toml")
    if monday:
        write_checks(check_groups(groups, http), data / "group-checks.json", now.date())

    spend = Spend()  # the inbox's and the entries' dollars; the run counts its own
    inbox = update_inbox(root, client, http, spend, budget, now)
    try:
        sent = site.entries()
    except SiteError as error:
        sent, site_errors = [], [*site_errors, str(error)]
    entries = read_entries(root, sent, client, http, spend, budget, monday=monday, now=now)
    leads.record(data / leads.LEADS_FILE, [r.lead for r in entries.results if r.lead], now.date())
    try:
        site.mark_read([r.id for r in entries.results])  # each of these has its result in data/entries.jsonl
    except SiteError as error:
        site_errors.append(str(error))

    last = load_json(data / "last_published.json", None)
    last_summary = Summary.from_json(last["summary"]) if last else None
    newest = newest_scrape(data / "events.parquet")
    published, added, gone = False, 0, 0
    if newest is None:
        unpublished = "there was no run"
        # What the map still shows, with nothing spent on a run.
        today = replace(last_summary, held_by_reason={}, dollars=0.0, screened=0, decided_now=0, errors=0,
                        over_budget=False, skipped_decisions=0) if last_summary else Summary({}, {}, 0, 0, 0.0)
    else:
        today = run(data_dir=data, site_dir=root / "site", registry_dir=root / "registry", client=client, http=http,
                    now=now, budget=max(0.0, budget - spend.dollars),
                    extra=[*mail_pairs(root, now), *entry_pairs(root, now)])
        doc_path = root / "site" / "data" / "listings.json"
        members = _members(json.loads(doc_path.read_text(encoding="utf-8")))
        added, gone = _changes(members, last["listings"] if last else None)
        unpublished = collapse(today, last_summary)
        if unpublished is None:
            try:
                site.publish(doc_path)
                published = True
                save_json(data / "last_published.json", {"published": now.isoformat(timespec="minutes"),
                                                          "summary": today.__dict__, "listings": members})
            except SiteError as error:
                unpublished = f"publishing failed ({error})"

    try:
        reports = site.reports()
    except SiteError as error:
        reports, site_errors = [], [*site_errors, str(error)]
    unnoted = [r for r in reports if not r.get("noted")]
    try:
        visitors = site.visitors(visitors_since(now.date()))
    except SiteError:
        visitors = None  # the note says so; unread counts aren't a problem with the map
    today = replace(today, dollars=round(today.dollars + spend.dollars, 4))
    month_dollars = ledger.record(data / "spend.json", month, today.dollars)

    health = load_json(data / "health.json", {})
    leads.record(data / leads.LEADS_FILE, health.get("food_program_leads", []), now.date())
    checks = load_json(data / "group-checks.json", {}).get("groups", [])
    titles = {g.id: g.title for g in groups}
    dead = [titles.get(c["id"], c["id"]) for c in checks if c.get("link_state") == "dead"]
    found = problems(today, last_summary, newest_scrape=newest, now=now, month_dollars=month_dollars, reports=unnoted,
                     unpublished=unpublished, monday=monday, stale_registry=health.get("stale_registry", []),
                     venues_not_found=health.get("venues_not_found", []), dead_groups=dead,
                     inbox_error=inbox.error, site_errors=site_errors, newsletters_set_aside=list(inbox.set_aside))
    text = note(today, found, added=added, gone=gone, hidden_by_reports=sum(r.get("status") == "hidden" for r in reports),
                reports=unnoted, month_dollars=month_dollars, inbox=inbox, entries=entries, visitors=visitors,
                day=now.date())

    out.mkdir(parents=True, exist_ok=True)
    (out / "health.md").write_text(text, encoding="utf-8")
    (out / "problems.txt").write_text("".join(f"{p}\n" for p in found), encoding="utf-8")
    ids = [r["id"] for r in unnoted]
    (out / "unnoted.json").write_text(json.dumps(ids) + "\n", encoding="utf-8")
    _monthly_page(root, now)
    return DailyResult(published, found, text, ids)
