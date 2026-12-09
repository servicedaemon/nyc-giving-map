"""Groups that run food programs or help people directly, gathered from the day's leads, for Ava to confirm once a
month. Nothing here reaches the map: the page is a list a person reads. No AI.

Leads come from two places: the run's food_program_leads in data/health.json, and entries read as groups. Each is
kept once, by its link, in data/group-leads.jsonl, so the month's page can name every listing that mentioned a group.
"""

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from . import jsonl
from .registry import Group, StandingShift, load_groups, load_standing
from .run import load_json

LEADS_FILE = "group-leads.jsonl"
WINDOW = timedelta(days=31)  # a month's page names what was seen in the month before it
# Words that say what kind of place a group is, not which one, so "The Riverside Church" and "Riverside Food
# Pantry" are one group.
COMMON = frozenset({"the", "of", "in", "at", "and", "church", "nyc", "new", "york", "city", "inc", "food", "pantry"})


@dataclass(frozen=True)
class Cluster:
    name: str
    spellings: list[str]
    listings: list[dict]


def group_key(name: str) -> frozenset[str]:
    text = re.sub(r"\([^)]*\)", " ", name.lower()).replace("'", "").replace("’", "")
    words = frozenset(re.findall(r"[a-z0-9]+", text))
    return (words - COMMON) or words


def _related(a: frozenset[str], b: frozenset[str]) -> bool:
    return bool(a) and bool(b) and (a <= b or b <= a)


def clusters(leads: list[dict]) -> list[Cluster]:
    """Spellings whose keys contain one another are one group, and so is anything joined through them: "All Souls"
    joins "All Souls Church" and "All Souls Monday Night Hospitality"."""
    spellings = sorted({l["group"] for l in leads})
    parent = {s: s for s in spellings}

    def root(s: str) -> str:
        while parent[s] != s:
            parent[s] = parent[parent[s]]
            s = parent[s]
        return s

    keys = {s: group_key(s) for s in spellings}
    for i, a in enumerate(spellings):
        for b in spellings[i + 1:]:
            if _related(keys[a], keys[b]):
                parent[root(a)] = root(b)

    members: dict[str, list[str]] = {}
    for s in spellings:
        members.setdefault(root(s), []).append(s)
    found = []
    for names in members.values():
        listings = [l for l in leads if l["group"] in names]
        counts = Counter(l["group"] for l in listings)
        name = min(names, key=lambda s: (-counts[s], len(s), s))
        found.append(Cluster(name, names, listings))
    return found


def _same_group(listed: frozenset[str], found: frozenset[str]) -> bool:
    """A one-word name ("The Door" is {door}) matches only itself, so "Open Door Pantry" isn't filed under it."""
    return listed == found if len(listed) == 1 or len(found) == 1 else _related(listed, found)


def on_lists(cluster: Cluster, groups: list[Group], shifts: list[StandingShift]) -> list[str]:
    keys = [group_key(s) for s in cluster.spellings]
    hit = lambda names: any(_same_group(group_key(n), k) for n in names for k in keys)
    return [label for label, names in (("Donate list", [g.title for g in groups]),
                                       ("Weekly shifts", [s.group for s in shifts])) if hit(names)]


def record(path: Path, leads: list[dict], today: date) -> int:
    """Adds each lead in NYC with a group's name whose link isn't kept yet; returns how many were added."""
    kept = {r.get("url") for r in jsonl.records(path)}
    added = 0
    for lead in leads:
        if lead.get("in_nyc") is not True or not lead.get("group") or lead["url"] in kept:
            continue
        jsonl.append(path, {"seen": today.isoformat(), "group": lead["group"], "title": lead["title"],
                            "url": lead["url"], "kind": lead["kind"]})
        kept.add(lead["url"])
        added += 1
    return added


def _kind(kind: str) -> str:
    return "sent in through the map" if kind == "entry" else kind.replace("_", " ")


def page(found: list[Cluster], groups: list[Group], shifts: list[StandingShift], month: str, *,
         waiting: list[dict] = ()) -> str:
    title = datetime.strptime(month, "%Y-%m").strftime("%B %Y")
    lists = {c.name: on_lists(c, groups, shifts) for c in found}
    new = sorted((c for c in found if not lists[c.name]), key=lambda c: c.name.casefold())
    known = sorted((c for c in found if lists[c.name]), key=lambda c: c.name.casefold())
    lines = [f"# New groups to confirm, {title}", "",
             "Nothing here goes on the map until you confirm it. Before adding a group, Claude checks the group's "
             "own page first.", "", "## Not on either list yet", ""]
    for c in new:
        lines.append(f"### {c.name}")
        others = [s for s in c.spellings if s != c.name]
        if others:
            lines.append(f"Also written as: {', '.join(others)}")
        lines += [f"- [{l['title']}]({l['url']}), {_kind(l['kind'])}, first seen {l['seen']}"
                  for l in sorted(c.listings, key=lambda l: (l["seen"], l["title"]))]
        lines.append("")
    if not new:
        lines += ["None this month.", ""]
    lines += ["## Already on a list", ""]
    lines += [f"- {c.name} ({', '.join(lists[c.name])})" for c in known] or ["None this month."]
    lines += ["", "## Newsletters waiting for your OK", ""]
    lines += [f"- {w['sender']}: \"{w['subject']}\", {w['sent']}"
              + (" (an approved address, but Gmail couldn't verify the mail came from it)" if w.get("unverified") else "")
              for w in waiting] or ["None."]
    return "\n".join(lines) + "\n"


def month_page(root: Path, today: date) -> str:
    """The page for the month `today` is in, from the leads seen in the WINDOW before it."""
    since = (today - WINDOW).isoformat()
    leads = [l for l in jsonl.records(root / "data" / LEADS_FILE) if l.get("seen", "") >= since and l.get("group")]
    registry = root / "registry"
    state = load_json(root / "data" / "state.json", {})
    return page(clusters(leads), load_groups(registry / "groups.toml"), load_standing(registry / "standing.toml"),
                today.strftime("%Y-%m"), waiting=state.get("unknown_senders", []))
