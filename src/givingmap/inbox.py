"""The newsletter inbox (design 4d): approved newsletters, read once each, never changed.

The inbox is opened read-only and every message is fetched with BODY.PEEK[], so nothing is marked, moved or
deleted. Mail from a sender not in registry/newsletters.toml never reaches the AI, and neither does mail whose
From address Gmail couldn't verify (DMARC), since anyone can write any From line.

A listing from an email carries nothing the model wrote: its title is the subject, its description is the email
as the model read it, and its date, end and place are empty. So the gate checks every quote against the email
alone, and the date and place come from the decision only when the email says them.
"""

import base64
import email
import email.policy
import hashlib
import imaplib
import json
import re
import tomllib
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from . import envfile, jsonl
from .listing import NY, Decision, RawListing
from .netsafe import HOPS, Resolve, public_url
from .netsafe import resolve as _resolve
from .publish import current_pairs
from .sort.client import ModelClient
from .sort.prompts import NEWSLETTER_SYSTEM, newsletter_schema
from .sort.sorter import CALL_ERRORS, DECIDE_MODEL, Spend

DAYS_BACK = 14  # how far back a new inbox position, or a newly approved sender, is read
TEXT_LIMIT = 12_000
TRIES = 3  # a mail whose reading fails this many times is set aside, so it can't block the inbox

# Email services' own hosts. Only their click trackers are followed; any other page of theirs (archives,
# "view in browser", subscription settings) is never opened and never published.
MAIL_HOSTS = ("list-manage.com", "mailchi.mp", "campaign-archive.com", "rs6.net", "constantcontact.com",
              "createsend.com", "substack.com", "beehiiv.com", "mailerlite.com", "sendgrid.net", "mailgun.org",
              "klclick.com", "hubspotlinks.com", "acemlna.com", "convertkit-mail.com")
TRACKER_PATHS = ("/track/click", "/tn.jsp", "/ls/click", "/redirect/", "/c/", "/t/")
REFUSED_TEXT = re.compile(
    r"unsubscribe|opt[ -]?out|preferences|manage (your )?subscription|update (your )?profile|"
    r"view (this email|it|in (your )?browser|online)|web version|read online|forward (this )?(email )?to a friend",
    re.I)
REFUSED_PATH = re.compile(r"unsubscribe|optout|opt-out|preferences|/profile|/forward|manage[-_]?subscription", re.I)
KEEP_PARAMS = frozenset({"p", "page_id", "id", "event_id", "eventid"})


@dataclass(frozen=True)
class Mail:
    key: str  # from the Message-ID, so a mail is read once even when the inbox renumbers
    uidvalidity: int
    uid: int
    sender: str
    subject: str
    sent: datetime
    text: str
    links: tuple[tuple[str, str], ...]
    verified: bool = False  # Gmail checked the From address (DMARC passed)


@dataclass(frozen=True)
class Newsletter:
    sender: str  # an address, or @domain
    group: str
    approved: date


@dataclass(frozen=True)
class MailResult:
    pairs: list[tuple[RawListing, Decision]]
    no_link: int


@dataclass(frozen=True)
class InboxResult:
    read: int
    made: int
    no_link: int
    waiting: int
    error: str | None
    set_aside: tuple[str, ...] = ()  # approved mail whose reading failed TRIES times, as 'sender, "subject"'
    unopened: int = 0  # mail that couldn't be opened at all


def _content(part) -> str:
    """A body part's text, also when it names a charset Python doesn't know."""
    try:
        return part.get_content()
    except (LookupError, UnicodeError):
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def _verified(msg) -> bool:
    """Gmail's verdict on the From address, from the topmost Authentication-Results header, the one Gmail adds on
    arrival (a sender can write more of them below it)."""
    results = msg.get_all("Authentication-Results") or []
    server, _, verdicts = str(results[0]).partition(";") if results else ("", "", "")
    return server.strip().lower() == "mx.google.com" and re.search(r"\bdmarc=pass\b", verdicts, re.I) is not None


def parse(raw: bytes, uidvalidity: int, uid: int) -> Mail:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    html = msg.get_body(preferencelist=("html",))
    plain = msg.get_body(preferencelist=("plain",))
    links: list[tuple[str, str]] = []
    if html is not None:
        soup = BeautifulSoup(_content(html), "html.parser")
        for a in soup.find_all("a", href=True):
            if a["href"].startswith(("http://", "https://")):
                links.append((" ".join(a.get_text().split()) or a["href"], a["href"]))
        text = soup.get_text("\n")
    else:
        text = _content(plain) if plain is not None else ""
    text = "\n".join(line.strip() for line in text.splitlines() if line.strip())[:TEXT_LIMIT]
    message_id = (msg.get("Message-ID") or f"{uidvalidity}:{uid}").strip()
    try:
        sent = parsedate_to_datetime(msg.get("Date")).astimezone(NY)
    except (TypeError, ValueError):
        sent = datetime.now(NY)
    return Mail(key=hashlib.sha1(message_id.encode()).hexdigest()[:16], uidvalidity=uidvalidity, uid=uid,
                sender=parseaddr(msg.get("From", ""))[1].lower(), subject=str(msg.get("Subject", "")).strip(),
                sent=sent, text=text, links=tuple(links), verified=_verified(msg))


def mail_text(mail: Mail) -> str:
    """The email exactly as the model reads it, and as the gate checks quotes against."""
    links = "\n".join(f"[{i}] {text} ({urlsplit(href).hostname})" for i, (text, href) in enumerate(mail.links, 1))
    return f"From: {mail.sender}\nSubject: {mail.subject}\nSent: {mail.sent:%Y-%m-%d}\n\n{mail.text}\n\nLinks:\n{links}"


def connect(user: str, password: str) -> imaplib.IMAP4_SSL:
    imap = imaplib.IMAP4_SSL("imap.gmail.com")
    imap.login(user, password)
    return imap


def _since(now: datetime) -> str:
    return (now - timedelta(days=DAYS_BACK)).strftime("%d-%b-%Y")


def _search(imap, *criteria: str) -> list[int]:
    _, data = imap.uid("SEARCH", None, *criteria)
    return [int(u) for u in (data[0] or b"").split()]


def fetch_new(imap, after_uid: int | None, uidvalidity: int | None, backfill: tuple[str, ...],
              now: datetime) -> tuple[int, list[Mail], int]:
    """The inbox's UIDVALIDITY, the mail to look at, and how many couldn't be opened: above after_uid (or the last
    14 days when the inbox renumbered or no position is known), plus the last 14 days from each sender in
    backfill. Anyone can send mail here, so one that can't be opened is counted and passed over."""
    imap.select("INBOX", readonly=True)
    validity = int(imap.response("UIDVALIDITY")[1][0])
    if after_uid is None or uidvalidity != validity:
        uids = set(_search(imap, "SINCE", _since(now)))
    else:
        uids = {u for u in _search(imap, "UID", f"{after_uid + 1}:*") if u > after_uid}  # n:* always answers one
    for sender in backfill:
        uids |= set(_search(imap, "FROM", f'"{sender}"', "SINCE", _since(now)))
    mails, unopened = [], 0
    for uid in sorted(uids):
        _, data = imap.uid("FETCH", str(uid), "(BODY.PEEK[])")
        raw = next((part[1] for part in data if isinstance(part, tuple)), None)
        if raw is None:  # deleted between the search and the fetch
            continue
        try:
            mails.append(parse(raw, validity, uid))
        except Exception:
            unopened += 1
    return validity, mails, unopened


def load_newsletters(path: Path) -> list[Newsletter]:
    if not path.exists():
        return []
    rows = tomllib.loads(path.read_text(encoding="utf-8")).get("newsletter", [])
    return [Newsletter(r["sender"].lower(), r["group"], r["approved"]) for r in rows]


def approved(mail: Mail, newsletters: list[Newsletter]) -> Newsletter | None:
    for n in newsletters:
        if mail.sender == n.sender or (n.sender.startswith("@") and mail.sender.endswith(n.sender)):
            return n
    return None


def _on_mail_host(host: str | None) -> bool:
    return bool(host) and any(host == h or host.endswith("." + h) for h in MAIL_HOSTS)


def refused(text: str, href: str) -> bool:
    """A link never opened: unsubscribe, preferences, view-in-browser or forward links, and any page of an
    email service other than its click tracker. Decided from the link's words alone, before any request."""
    parts = urlsplit(href)
    if REFUSED_TEXT.search(text) or REFUSED_PATH.search(parts.path):
        return True
    return _on_mail_host(parts.hostname) and not parts.path.startswith(TRACKER_PATHS)


def _identifies(value: str, inbox: str) -> bool:
    needle = inbox.lower()
    texts = {value, unquote(value)}
    for t in list(texts):
        try:
            texts.add(base64.b64decode(t + "=" * (-len(t) % 4), validate=False).decode("utf-8", "ignore"))
        except ValueError:
            pass
    return any(needle in t.lower() for t in texts)


def _destination(href: str, http: httpx.Client, resolve: Resolve) -> str | None:
    """Where a link leads, following at most HOPS redirects by hand: each hop is checked before it is requested,
    so no refused page (unsubscribe, preferences) and no private or local address is ever opened on the way."""
    url = href
    for _ in range(HOPS + 1):
        if refused("", url) or not public_url(url, resolve):
            return None
        try:
            response = http.head(url, follow_redirects=False)
            if response.status_code >= 400:  # some sites refuse HEAD
                with http.stream("GET", url, follow_redirects=False) as response:
                    pass
        except httpx.HTTPError:
            return None
        if not response.is_redirect:
            return url
        url = urljoin(url, response.headers.get("location", ""))
    return None


def clean_link(href: str, http: httpx.Client, inbox: str, resolve: Resolve = _resolve) -> str | None:
    """Where the link the model picked leads, without tracking: None when that is an email service's page, a
    refused page, or anything still carrying the inbox's address."""
    final = _destination(href, http, resolve)
    if final is None:
        return None
    parts = urlsplit(final)
    if _on_mail_host(parts.hostname) or REFUSED_PATH.search(parts.path) or _identifies(parts.path, inbox):
        return None
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() in KEEP_PARAMS]
    if any(_identifies(v, inbox) for _, v in kept):
        return None
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept), ""))


def read_mail(mail: Mail, group: str, client: ModelClient, http: httpx.Client, spend: Spend, inbox: str,
              resolve: Resolve = _resolve) -> MailResult:
    """One Sonnet call for the whole email. Raises the call's error, so the mail is read again next run."""
    text = mail_text(mail)
    answer = client.ask(DECIDE_MODEL, NEWSLETTER_SYSTEM, text, newsletter_schema())
    spend.add(DECIDE_MODEL, answer.input_tokens, answer.output_tokens)
    if answer.refused or not answer.data:
        return MailResult([], 0)
    pairs, no_link = [], 0
    for n, item in enumerate(answer.data.get("items") or [], 1):
        item = dict(item)
        index = item.pop("link", None)
        try:
            decision = Decision.from_json(item)
        except ValueError:
            continue
        page = None
        if isinstance(index, int) and 1 <= index <= len(mail.links):
            link_text, href = mail.links[index - 1]
            if not refused(link_text, href):
                page = clean_link(href, http, inbox, resolve)
        if page is None:
            no_link += 1
            continue
        raw = RawListing(url=f"mail:{mail.key}#{n}", title=mail.subject, description=text, start=None, end=None,
                         location=None, source=f"newsletter:{group}", page=page)
        pairs.append((raw, decision))
    return MailResult(pairs, no_link)


def _cache(path: Path) -> dict[str, dict]:
    return {r["key"]: r for r in jsonl.records(path) if "key" in r}


def cached_pairs(root: Path, now: datetime) -> list[tuple[RawListing, Decision]]:
    """Every listing read from the inbox whose date hasn't passed, for the day's run."""
    records = _cache(root / "data" / "inbox.jsonl").values()
    return current_pairs((pair for r in records for pair in r.get("pairs", [])), now)


def update_inbox(root: Path, client: ModelClient, http: httpx.Client, spend: Spend, budget: float, now: datetime,
                 *, connect: Callable[[str, str], object] = connect, resolve: Resolve = _resolve) -> InboxResult:
    """Read new approved mail, oldest first, while the budget lasts. The inbox position moves only past mail
    whose result is saved, so mail cut off by the budget or a failed call is read next run."""
    env = root / ".env"
    password = envfile.value("GMAIL_APP_PASSWORD", env)
    if not password:
        return InboxResult(0, 0, 0, 0, None)
    user = envfile.value("GMAIL_USER", env)
    if not user:
        return InboxResult(0, 0, 0, 0, "GMAIL_USER is not set")
    state_path, cache_path = root / "data" / "state.json", root / "data" / "inbox.jsonl"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {"rejected": [], "kept": []}
    newsletters = load_newsletters(root / "registry" / "newsletters.toml")
    backfill = tuple(n.sender for n in newsletters if n.sender not in state.get("senders_backfilled", []))
    try:
        imap = connect(user, password)
        try:
            validity, mails, unopened = fetch_new(imap, state.get("inbox_uid"), state.get("inbox_uidvalidity"),
                                                  backfill, now)
        finally:
            imap.logout()
    except (imaplib.IMAP4.error, OSError) as error:
        return InboxResult(0, 0, 0, 0, f"the inbox could not be read: {error}"[:200])

    position = state.get("inbox_uid") if state.get("inbox_uidvalidity") == validity else None
    cache, tries = _cache(cache_path), state.setdefault("inbox_tries", {})
    unknown = {u["sender"]: u for u in state.get("unknown_senders", [])}
    read = made = no_link = waiting = 0
    set_aside: list[str] = []
    stopped = False  # after a failed call or a spent budget, the rest waits
    blocked = False  # the position can't move past mail that is waiting
    for mail in mails:
        newsletter = approved(mail, newsletters)
        if newsletter is None or not mail.verified:
            # An approved address Gmail couldn't verify waits with the strangers, marked, for Ava to look at.
            unknown[mail.sender] = {"sender": mail.sender, "subject": mail.subject, "sent": mail.sent.date().isoformat(),
                                    **({"unverified": True} if newsletter else {})}
            done = True
        elif mail.key in cache:
            done = True
        elif stopped or spend.dollars >= budget:
            stopped, done = True, False
        else:
            try:
                result = read_mail(mail, newsletter.group, client, http, spend, user, resolve)
                record = {"key": mail.key, "uid": mail.uid, "sender": mail.sender, "group": newsletter.group,
                          "subject": mail.subject, "sent": mail.sent.isoformat(), "no_link": result.no_link,
                          "pairs": [[raw.to_json(), d.to_json()] for raw, d in result.pairs]}
                read, made, no_link = read + 1, made + len(result.pairs), no_link + result.no_link
                done = True
            except Exception as error:  # one mail's failure never stops the morning
                tries[mail.key] = tries.get(mail.key, 0) + 1
                done = tries[mail.key] >= TRIES
                record = {"key": mail.key, "uid": mail.uid, "sender": mail.sender, "failed": str(error)[:200],
                          "pairs": []}
                if done:
                    set_aside.append(f'{mail.sender}, "{mail.subject}"')
                # A failed model call likely fails for the next mail too, so the rest wait for the next run.
                stopped = stopped or isinstance(error, CALL_ERRORS)
            if done:
                jsonl.append(cache_path, record)
                cache[mail.key] = record
        if not done:
            waiting += 1
        if position is None or mail.uid > position:
            blocked = blocked or not done
            if not blocked:
                position = mail.uid

    state["inbox_uidvalidity"] = validity
    if position is not None:
        state["inbox_uid"] = position
    if waiting == 0:
        state["senders_backfilled"] = sorted({*state.get("senders_backfilled", []), *backfill})
    state["unknown_senders"] = sorted(unknown.values(), key=lambda u: u["sent"], reverse=True)[:50]
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return InboxResult(read, made, no_link, waiting, None, tuple(set_aside), unopened)
