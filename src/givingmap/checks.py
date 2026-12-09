"""Record and link checks for donation groups: `uv run python -m givingmap check-groups`.

A group with an EIN is looked up in ProPublica's Nonprofit Explorer (IRS records). A group
with no EIN is a neighborhood group: its card says so plainly instead of hiding it.
"""

import json
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import httpx

from .publish import LinkState, link_state
from .registry import Group

PROPUBLICA = "https://projects.propublica.org/nonprofits/api/v2/organizations/{ein}.json"


@dataclass(frozen=True)
class GroupCheck:
    id: str
    link_state: LinkState  # a group is hidden only when its link is dead
    registered: bool | None  # None: no EIN given, a neighborhood group
    revoked: bool | None  # False when the IRS lists its exemption as current; None when unknown
    name_on_record: str | None = None


def _record(ein: str, http: httpx.Client) -> tuple[bool, bool | None, str | None]:
    response = http.get(PROPUBLICA.format(ein=ein))
    if response.status_code == 404:
        return False, None, None
    response.raise_for_status()
    org = response.json().get("organization") or {}
    # Status 1 is an unconditional exemption in the IRS master file; revoked groups drop out of it.
    revoked = False if org.get("exempt_organization_status_code") == 1 else None
    return True, revoked, org.get("name")


def check_groups(groups: list[Group], http: httpx.Client) -> list[GroupCheck]:
    checks = []
    for g in groups:
        registered = revoked = name = None
        if g.ein:
            registered, revoked, name = _record(g.ein, http)
        checks.append(GroupCheck(g.id, link_state(g.link, http), registered, revoked, name))
    return checks


def write_checks(checks: list[GroupCheck], path: Path, today: date) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"checked": today.isoformat(), "groups": [asdict(c) for c in checks]}, indent=1) + "\n")
