"""The morning's health note, and the guards that keep a bad morning from emptying the map.

Everything here is a pure function of what the day's run found. The note goes on the run's page every morning,
and to Ava only when `problems` is not empty.
"""

from datetime import date, datetime, timedelta

from .entries import EntriesResult
from .inbox import TRIES, InboxResult
from .run import Summary
from .taxonomy import TABS

RUN_BUDGET = 4.0  # AI dollars a run may spend
MONTH_GUARD = 40.0  # at this month's total the run uses no AI; the AI account's own monthly cap is the hard stop
STALE_HOURS = 36  # Loitering's newest scrape older than this is named
ERROR_LIMIT = 10  # AI or source errors in one run worth her attention
COLLAPSE_FLOOR = 10  # a last published day with fewer listings than this can't be halved meaningfully

LABELS = {t.key: t.label for t in TABS}


def _week(s: Summary) -> int:
    return sum(s.live_next_7_days.values())


def collapse(today: Summary, last: Summary | None) -> str | None:
    """Why today's build must not replace the last published one, if it mustn't: nothing in the next 7 days, or
    under half of the last published day's listings when that day had at least 10."""
    if _week(today) == 0:
        return "today's build has no listings in the next 7 days"
    if last is not None and _week(last) >= COLLAPSE_FLOOR and _week(today) < _week(last) / 2:
        return (f"today's build has under half the listings of the last published day "
                f"({_week(today)} against {_week(last)} in the next 7 days)")
    return None


def _report_line(r: dict) -> str:
    what = "hidden" if r.get("status") == "hidden" else "recorded, not hidden (10 hides already today, or brought back before)"
    return f'Reported ({r.get("label") or r.get("reason")}): "{r.get("title")}" ({r.get("id")}), {what}.'


def problems(today: Summary, last: Summary | None, *, newest_scrape: datetime | None, now: datetime,
             month_dollars: float, reports: list[dict], unpublished: str | None, monday: bool,
             stale_registry: list[str], venues_not_found: list[str], dead_groups: list[str],
             inbox_error: str | None, site_errors: list[str] = (), newsletters_set_aside: list[str] = ()) -> list[str]:
    """One plain sentence for each thing Ava should know about this morning."""
    out = []
    if newest_scrape is None:
        out.append("Loitering's file (events.parquet) could not be read, so no new events came in today.")
    elif now - newest_scrape > timedelta(hours=STALE_HOURS):
        hours = int((now - newest_scrape).total_seconds() // 3600)
        out.append(f"Loitering's file is {hours} hours old (newest scrape {newest_scrape:%b %-d, %-I:%M %p}).")
    if unpublished:
        out.append(f"The map kept yesterday's listings: {unpublished}.")
    if today.errors >= ERROR_LIMIT:
        out.append(f"{today.errors} errors calling the AI or reading sources (see the run's log).")
    if today.over_budget:
        out.append(f"The run's AI budget (${RUN_BUDGET:.0f}) ran out; the rest of the new listings wait for tomorrow.")
    if month_dollars >= MONTH_GUARD:
        out.append(f"This month's AI spending reached ${MONTH_GUARD:.0f} (${month_dollars:.2f}): no AI until next month.")
    if inbox_error:
        out.append(f"The newsletter inbox wasn't read: {inbox_error}.")
    out += [f"A newsletter was set aside after its reading failed {TRIES} times: {m}." for m in newsletters_set_aside]
    out += [f"The map site: {e}." for e in site_errors]
    out += [f"Donate list: the link for {g} is dead, so it is off the map." for g in dead_groups]
    out += [f"Venue list: {v} could not be found." for v in venues_not_found]
    out += [_report_line(r) for r in reports]
    if monday:
        out += [f"Due for its monthly recheck: {e}." for e in stale_registry]
    return out


def _tabs(counts: dict[str, int]) -> str:
    return ", ".join(f"{LABELS.get(k, k)} {n}" for k, n in counts.items()) or "none"


def note(today: Summary, problems: list[str], *, added: int, gone: int, hidden_by_reports: int, reports: list[dict],
         month_dollars: float, inbox: InboxResult | None, entries: EntriesResult | None,
         visitors: dict[str, dict] | None, day: date) -> str:
    """The morning's note in Markdown. `visitors` is None when the counts couldn't be read."""
    lines = [f"# Giving map, {day:%A, %B} {day.day}", ""]
    lines += [f"- {p}" for p in problems] if problems else ["Nothing broke."]
    lines += ["", "## The map", "",
              f"- In the next 7 days: {_tabs(today.live_next_7_days)}.",
              f"- Since the last published day: {added} added, {gone} gone.",
              f"- Hidden by reports: {hidden_by_reports}.",
              f"- Donate list: {today.groups} groups. Weekly shifts: {today.standing}.",
              f"- Held: {', '.join(f'{r} {n}' for r, n in today.held_by_reason.items()) or 'none'}."]
    if inbox is not None:
        lines.append(f"- Newsletters: {inbox.read} newsletters read, {inbox.made} listings made from them, "
                     f"{inbox.no_link} items without a usable link, {inbox.waiting} waiting"
                     + (f", {inbox.unopened} emails that couldn't be opened." if inbox.unopened else "."))
    if entries is not None:
        kinds = {k: sum(r.kind == k for r in entries.results) for k in ("listing", "group", "held")}
        held = sorted({r.reason for r in entries.results if r.kind == "held" and r.reason})
        lines.append(f"- Entries people added: {kinds['listing']} listings, {kinds['group']} groups for the monthly page, "
                     f"{kinds['held']} held{' (' + '; '.join(held) + ')' if held else ''}, {entries.waiting} waiting.")
    lines.append(f"- AI: ${today.dollars:.2f} today, ${month_dollars:.2f} this month. Decisions skipped: {today.skipped_decisions}.")
    lines += ["", "## Visitors", "", *visitor_lines(visitors, day)]
    if reports:
        lines += ["", "## Reports", ""]
        lines += [f'- "{r.get("title")}": {r.get("label") or r.get("reason")}. Id {r.get("id")}. To bring it back, '
                  f'ask Claude, or run `uv run python -m givingmap restore {r.get("id")}`.' for r in reports]
    return "\n".join(lines) + "\n"


def _n(count: int, one: str, many: str | None = None) -> str:
    return f"{count} {one if count == 1 else many or one + 's'}"


def _day_line(label: str, counts: dict) -> str:
    return (f"- {label}: {_n(counts['visits'], 'visit')} from {_n(counts['people'], 'person', 'people')} (one per browser). "
            f"{_n(counts['openers'], 'person', 'people')} opened a listing ({_n(counts['opened'], 'open')} in all), "
            f"and {_n(counts['out'], 'click')} went out to a listing's own page.")


def visitors_since(day: date) -> date:
    """The first day visitor_lines needs counts from: the first of yesterday's month."""
    return (day - timedelta(days=1)).replace(day=1)


def visitor_lines(days: dict[str, dict] | None, day: date, *, today_so_far: bool = False) -> list[str]:
    """Yesterday's counts, the month's totals so far and the listings clicked through most (today's too, when asked
    during the day). People are browsers: each counts once a day and once a month (netlify/lib/counts.mjs). `days`
    comes checked by MapSite.visitors, or is None when it couldn't be read."""
    if days is None:
        return ["- Visitor counts couldn't be read today."]
    lines = []
    if today_so_far and days.get(day.isoformat(), {}).get("visits"):
        lines.append(_day_line("Today so far", days[day.isoformat()]))
    yesterday = day - timedelta(days=1)
    counts = days.get(yesterday.isoformat())
    lines.append(_day_line("Yesterday", counts) if counts and counts["visits"] else "- Yesterday: no visits counted.")
    month = [d for k, d in days.items() if k.startswith(yesterday.strftime("%Y-%m"))]
    label = f"{yesterday:%B} so far" if yesterday.month == day.month else f"All of {yesterday:%B}"
    lines.append(f"- {label}: {_n(sum(d['peopleNewThisMonth'] for d in month), 'person', 'people')}, "
                 f"{_n(sum(d['visits'] for d in month), 'visit')}, {_n(sum(d['out'] for d in month), 'click')} out.")
    top = sorted(((l["out"], l["title"]) for l in (counts or {}).get("listings", {}).values() if l["out"] > 0),
                 key=lambda pair: (-pair[0], pair[1]))[:3]
    if top:
        lines.append("- Clicked through most yesterday: " + ", ".join(f'"{title}" {n}' for n, title in top) + ".")
    return lines
