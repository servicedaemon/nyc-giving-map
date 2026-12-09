"""A site's robots file, read once per site per run (RFC 9309).

A 4xx answer allows everything; a 5xx answer or no answer allows nothing, and says so, so the caller can try
again later.
"""

from typing import Literal
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from .netsafe import HOPS, Resolve, public_url
from .netsafe import resolve as _resolve

Verdict = Literal["allowed", "disallowed", "unreachable"]


class RobotsCache:
    def __init__(self, http: httpx.Client, agent: str, *, resolve: Resolve = _resolve):
        self._http, self._agent, self._resolve = http, agent, resolve
        self._rules: dict[str, RobotFileParser | None] = {}

    def check(self, url: str) -> Verdict:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._rules:
            self._rules[origin] = self._load(origin)
        rules = self._rules[origin]
        if rules is None:
            return "unreachable"
        return "allowed" if rules.can_fetch(self._agent, url) else "disallowed"

    def _load(self, origin: str) -> RobotFileParser | None:
        url = f"{origin}/robots.txt"
        for _ in range(HOPS + 1):  # each redirect is checked before it is followed
            if not public_url(url, self._resolve):
                return None
            try:
                response = self._http.get(url, follow_redirects=False)
            except httpx.HTTPError:
                return None
            if not response.is_redirect:
                break
            url = urljoin(url, response.headers.get("location", ""))
        else:
            return None
        if response.status_code >= 500:
            return None
        rules = RobotFileParser()
        if response.status_code >= 400:
            rules.allow_all = True
        else:
            rules.parse(response.text.splitlines())
        rules.modified()
        return rules
