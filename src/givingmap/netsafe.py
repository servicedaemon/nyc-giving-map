"""Which addresses the map may request for a link someone else chose (a visitor's entry, a page's redirect).

Those requests run on Ava's Mac and on GitHub's servers, so a link to a private or local address is never
requested. The name is resolved here and again by httpx when it connects; a site that changes its DNS answer
between the two could slip one request through. Accepted: the requests are plain GETs, and what comes back only
reaches the AI and the map's private cache, never the person who sent the link.
"""

import ipaddress
import socket
from typing import Callable
from urllib.parse import urlsplit

Resolve = Callable[[str], list[str]]
LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")
HOPS = 5


def resolve(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def public_url(url: str, resolve: Resolve = resolve) -> bool:
    """An http(s) link whose host is, and resolves only to, public internet addresses."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:  # "http://[bad" and other links no one can request
        return False
    if parts.scheme not in ("http", "https") or not host or host == "localhost" or host.endswith(LOCAL_SUFFIXES):
        return False
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addresses = [ipaddress.ip_address(a.split("%")[0]) for a in resolve(host)]
        except (OSError, ValueError):
            return False
    return bool(addresses) and all(a.is_global for a in addresses)
