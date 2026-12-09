"""The map site's functions, as the daily job and the Mac call them: publish the day's listings, read and settle
visitors' reports and entries, read the visitor counts.

Every call carries PUBLISH_SECRET. A failed call raises SiteError, whose text is built only from the method, the
path and the status, never from the request, the answer or an underlying error, so the secret can't leak into a
log or the morning's note.
"""

from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import envfile


class SiteError(RuntimeError):
    pass


class MapSite:
    def __init__(self, base_url: str, secret: str, http: httpx.Client):
        self.base_url, self.secret, self.http = base_url.rstrip("/"), secret, http

    def _call(self, method: str, path: str, *, headers: dict | None = None, **kw):
        """The function's JSON answer. A redirect counts as a failure: it means something other than the map's
        functions answered (a proxy's page, a renamed site)."""
        try:
            response = self.http.request(method, self.base_url + path,
                                         headers={"Authorization": f"Bearer {self.secret}", **(headers or {})}, **kw)
        except httpx.HTTPError as error:
            raise SiteError(f"{method} {path} didn't answer ({type(error).__name__})") from None
        if response.status_code == 401:
            raise SiteError(f"{method} {path} was refused (401): PUBLISH_SECRET doesn't match the site's")
        if response.status_code >= 300:
            raise SiteError(f"{method} {path} answered {response.status_code}")
        try:
            return response.json()
        except ValueError:
            raise SiteError(f"{method} {path} answered something other than JSON") from None

    @staticmethod
    def _count(answer, key: str, method: str, path: str) -> int:
        if isinstance(answer, dict) and isinstance(answer.get(key), int):
            return answer[key]
        raise SiteError(f"{method} {path} answered without a count of what it {key}")

    def _list(self, path: str) -> list[dict]:
        answer = self._call("GET", path)
        if isinstance(answer, list) and all(isinstance(r, dict) and isinstance(r.get("id"), str) for r in answer):
            return answer
        raise SiteError(f"GET {path} answered something other than a list of records")

    def _settle(self, path: str, action: str, ids: list[str]) -> int:
        if not ids:
            return 0
        return self._count(self._call("POST", path, json={"action": action, "ids": ids}), "changed", "POST", path)

    def publish(self, doc_path: Path) -> int:
        """Store the day's listings.json on the site; returns how many listings and groups it holds."""
        answer = self._call("POST", "/api/publish", content=doc_path.read_bytes(),
                            headers={"Content-Type": "application/json"})
        return self._count(answer, "stored", "POST", "/api/publish")

    def reports(self) -> list[dict]:
        return self._list("/api/reports")

    def ack(self, ids: list[str]) -> None:
        self._settle("/api/reports", "ack", ids)

    def restore(self, ids: list[str]) -> int:
        """Bring reported listings back; returns how many reports there were to restore."""
        return self._settle("/api/reports", "restore", ids)

    def entries(self) -> list[dict]:
        return self._list("/api/entries")

    def mark_read(self, ids: list[str]) -> None:
        self._settle("/api/entries", "read", ids)

    def visitors(self, since: date) -> dict[str, dict]:
        """Each New York day's visitor counts from `since` on, keyed "YYYY-MM-DD" (see netlify/lib/counts.mjs)."""
        path = f"/api/visitors?since={since.isoformat()}"
        answer = self._call("GET", path)
        if isinstance(answer, dict) and all(_is_day(k) and _is_counts(v) for k, v in answer.items()):
            return answer
        raise SiteError(f"GET {path} answered something other than days of counts")


COUNTS = ("visits", "people", "peopleNewThisMonth", "opened", "openers", "openersNewThisMonth", "out")


def _is_day(text: str) -> bool:
    try:
        return len(text) == 10 and date.fromisoformat(text) is not None
    except ValueError:
        return False


def _is_counts(day) -> bool:
    """A day's totals as netlify/lib/counts.mjs writes them, so the note can trust every field."""
    def whole(n):
        return isinstance(n, int) and not isinstance(n, bool)
    listings = day.get("listings") if isinstance(day, dict) else None
    return (isinstance(listings, dict) and all(whole(day.get(k)) for k in COUNTS)
            and all(isinstance(l, dict) and isinstance(l.get("title"), str) and whole(l.get("opened")) and whole(l.get("out"))
                    for l in listings.values()))


def site_from_env(env: Path, http: httpx.Client) -> MapSite:
    """MAP_SITE_URL and PUBLISH_SECRET from the environment, else from the .env file."""
    settings = {name: envfile.value(name, env) for name in ("MAP_SITE_URL", "PUBLISH_SECRET")}
    missing = [name for name, value in settings.items() if not value]
    if missing:
        raise SystemExit(f"Not set: {', '.join(missing)}. Put {missing[0]}=... in {env}")
    url = urlsplit(settings["MAP_SITE_URL"])
    if not (url.scheme == "https" or (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1"))):
        raise SystemExit("MAP_SITE_URL must start with https:// (http:// only for the site on this Mac), "
                         "so PUBLISH_SECRET never travels in the clear.")
    return MapSite(settings["MAP_SITE_URL"], settings["PUBLISH_SECRET"], http)
