import base64
import json
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
import pytest

from givingmap import inbox
from givingmap.listing import NY, Place
from givingmap.publish import gate
from givingmap.sort.client import Answer, AnswerError
from givingmap.sort.prompts import listing_text
from givingmap.sort.sorter import Spend

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=NY)
MAIL = Path(__file__).parent / "fixtures" / "mail"
INBOX = "inbox@example.org"
BEDSTUY = "news@bedstuyneighbors.example"
B64_INBOX = base64.b64encode(INBOX.encode()).decode()
PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731


def eml(name: str, message_id: str | None = None) -> bytes:
    raw = (MAIL / name).read_bytes()
    if message_id:
        raw = b"\n".join(f"Message-ID: <{message_id}>".encode() if line.startswith(b"Message-ID:") else line
                         for line in raw.split(b"\n"))
    return raw


class FakeImap:
    """Records every command. Knows SEARCH (UID range, SINCE, FROM) and UID FETCH."""

    def __init__(self, mails: dict[int, bytes], uidvalidity: int = 7):
        self.mails, self.uidvalidity, self.calls = mails, uidvalidity, []

    def select(self, mailbox="INBOX", readonly=False):
        self.calls.append(("select", mailbox, readonly))
        return "OK", [str(len(self.mails)).encode()]

    def response(self, code):
        return code, [str(self.uidvalidity).encode()]

    def uid(self, command, *args):
        self.calls.append(("uid", command.upper(), args))
        if command.upper() == "SEARCH":
            found = sorted(self.mails)
            words = [a for a in args if a is not None]
            for i, w in enumerate(words):
                if w == "UID":
                    low = int(words[i + 1].split(":")[0])
                    found = [u for u in found if u >= low] or [max(self.mails)]  # IMAP's n:* quirk
                if w == "SINCE":
                    since = datetime.strptime(words[i + 1], "%d-%b-%Y").date()
                    found = [u for u in found if self._date(u) >= since]
                if w == "FROM":
                    who = words[i + 1].strip('"').encode()
                    found = [u for u in found if who in self.mails[u].split(b"\n", 1)[0]]
            return "OK", [" ".join(map(str, found)).encode()]
        if command.upper() == "FETCH":
            uid = int(args[0])
            return "OK", [(f"1 (UID {uid} BODY[] {{{len(self.mails[uid])}}}".encode(), self.mails[uid]), b")"]
        raise AssertionError(f"unexpected UID {command}")

    def _date(self, uid):
        line = next(l for l in self.mails[uid].split(b"\n") if l.startswith(b"Date:"))
        return parsedate_to_datetime(line[5:].decode().strip()).date()

    def store(self, *a):
        self.calls.append(("store", a))

    def copy(self, *a):
        self.calls.append(("copy", a))

    def expunge(self, *a):
        self.calls.append(("expunge", a))

    def logout(self):
        self.calls.append(("logout",))


def item(title, kind, filters, start, address, ev, link, end=None):
    kind_quote, date_quote, place_quote = ev
    return {"kind": kind, "in_nyc": True, "runs_food_program": False, "filters": filters, "title": title,
            "group": "Bed-Stuy Neighbors", "start": start, "end": end, "address": address, "neighborhood": None,
            "what_helps": "Bring a coat.", "who_can_come": "Anyone.",
            "evidence": {"kind": kind_quote, "date": date_quote, "place": place_quote}, "confidence": "high",
            "link": link}


COAT = item("Coat drive", "drive", ["clothes"], "2026-12-12T10:00", "332 Myrtle Ave, Brooklyn",
            ("Bring new or gently used coats", "Saturday, December 12, 10am to 2pm", "332 Myrtle Ave, Brooklyn"), 1,
            end="2026-12-12T14:00")
TOYS = item("Toy drive", "drive", ["toys"], "2026-12-13T00:00", "281 E 7th St",
            ("bring a new toy", "by Sunday, December 13", "281 E 7th St"), 2)


class Model:
    """Answers each call from a script: a dict of items, or an exception to raise."""

    def __init__(self, *script):
        self.script, self.calls = list(script), []

    def ask(self, model, system, user, schema):
        self.calls.append((model, system, user))
        step = self.script.pop(0) if self.script else {"items": []}
        if isinstance(step, Exception):
            raise step
        return Answer(step, 3000, 400, False)


def web(requested: list):
    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        url = request.url
        if url.host.endswith("list-manage.com") and url.path == "/track/click":
            to = {"def456": "https://bedstuyneighbors.example/coats?utm_source=newsletter&mc_cid=1&mc_eid=abc&e=f00ba4",
                  "ghi789": "https://bedstuyneighbors.us1.list-manage.com/subscribe?u=abc123"}[url.params["id"]]
            return httpx.Response(302, headers={"Location": to})
        return httpx.Response(200, text="ok")
    return httpx.Client(transport=httpx.MockTransport(handler))


def drives_mail() -> inbox.Mail:
    return inbox.parse(eml("drives.eml"), 7, 1)


def test_parse_reads_html_text_and_numbered_links():
    mail = drives_mail()
    assert mail.sender == BEDSTUY and mail.subject == "Two drives this week"
    assert "Our coat drive is on Saturday, December 12" in mail.text and "Plain part" not in mail.text
    assert [text for text, _ in mail.links][:2] == ["Coat drive details", "Toy drive"]


def test_fetch_is_read_only():
    imap = FakeImap({1: eml("drives.eml"), 2: eml("stranger.eml")})
    validity, mails, _ = inbox.fetch_new(imap, None, None, (), NOW)
    assert validity == 7 and [m.uid for m in mails] == [1, 2]
    assert ("select", "INBOX", True) in imap.calls
    fetches = [c for c in imap.calls if c[:2] == ("uid", "FETCH")]
    assert fetches and all(c[2][1] == "(BODY.PEEK[])" for c in fetches)
    assert not [c for c in imap.calls if c[0] in ("store", "copy", "expunge") or c[1:2] in (("STORE",), ("COPY",), ("MOVE",), ("EXPUNGE",))]


def test_fetch_reads_above_the_last_uid_and_ignores_the_star_quirk():
    imap = FakeImap({1: eml("drives.eml"), 2: eml("stranger.eml")})
    _, mails, _ = inbox.fetch_new(imap, 2, 7, (), NOW)
    assert mails == []


def test_a_changed_uidvalidity_rereads_14_days():
    imap = FakeImap({1: eml("drives.eml")}, uidvalidity=9)
    _, mails, _ = inbox.fetch_new(imap, 40, 3, (), NOW)
    assert [m.uid for m in mails] == [1]
    assert ("uid", "SEARCH", (None, "SINCE", "24-Nov-2026")) in imap.calls


def test_two_drives_become_two_pairs_from_the_email_alone():
    result = inbox.read_mail(drives_mail(), "Bed-Stuy Neighbors", Model({"items": [COAT, TOYS]}), web([]), Spend(), INBOX, resolve=PUBLIC)
    assert len(result.pairs) == 2
    for raw, _ in result.pairs:
        assert raw.start is None and raw.end is None and raw.location is None
        assert raw.title == "Two drives this week" and raw.source == "newsletter:Bed-Stuy Neighbors"
        assert "Our coat drive is on Saturday, December 12" in raw.description
        assert raw.url.startswith("mail:")
    assert [raw.page for raw, _ in result.pairs] == ["https://bedstuyneighbors.example/coats", "https://bedstuyneighbors.example/toys"]
    assert len({raw.url for raw, _ in result.pairs}) == 2


def test_the_gate_reads_only_the_email():
    guessed = dict(COAT, end=None, start="2026-12-19T10:00",
                   evidence={"kind": "Bring new or gently used coats", "date": "December 19", "place": "332 Myrtle Ave, Brooklyn"})
    result = inbox.read_mail(drives_mail(), "Bed-Stuy Neighbors", Model({"items": [COAT, guessed]}), web([]), Spend(), INBOX, resolve=PUBLIC)
    place = Place(40.693, -73.973, "address", "Bedford-Stuyvesant")
    (good_raw, good), (bad_raw, bad) = result.pairs
    assert gate(good_raw, good, place, None, NOW).live
    assert gate(bad_raw, bad, place, None, NOW).reason == "quote not in source"
    assert "December 19" not in listing_text(bad_raw)


def test_refused_links_are_never_requested():
    requested = []
    unsub, view, prefs = (dict(TOYS, link=n) for n in (5, 4, 6))
    result = inbox.read_mail(drives_mail(), "Bed-Stuy Neighbors", Model({"items": [unsub, view, prefs]}), web(requested), Spend(), INBOX, resolve=PUBLIC)
    assert result.pairs == [] and result.no_link == 3
    assert requested == []


def test_a_link_that_ends_on_the_mail_service_is_not_used():
    result = inbox.read_mail(drives_mail(), "Bed-Stuy Neighbors", Model({"items": [dict(TOYS, link=3)]}), web([]), Spend(), INBOX, resolve=PUBLIC)
    assert result.pairs == [] and result.no_link == 1


@pytest.mark.parametrize("href, text, expected", [
    ("https://x.us1.list-manage.com/unsubscribe?u=1", "Click here", True),
    ("https://org.example/news", "Unsubscribe", True),
    ("https://org.example/news", "View this email in your browser", True),
    ("https://mailchi.mp/org/issue-4", "Read online", True),
    ("https://x.us1.list-manage.com/track/click?u=1&id=2", "Coat drive", False),
    ("https://org.example/coats", "Coat drive", False),
])
def test_refused(href, text, expected):
    assert inbox.refused(text, href) is expected


def test_clean_link_refuses_a_kept_parameter_carrying_the_inbox():
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    assert inbox.clean_link(f"https://org.example/e?id={B64_INBOX}", http, INBOX, resolve=PUBLIC) is None
    assert inbox.clean_link("https://org.example/e?id=42&utm_medium=email", http, INBOX, resolve=PUBLIC) == "https://org.example/e?id=42"


def test_an_item_without_a_link_never_reaches_the_run():
    result = inbox.read_mail(drives_mail(), "Bed-Stuy Neighbors", Model({"items": [dict(COAT, link=None), dict(COAT, link=99)]}),
                             web([]), Spend(), INBOX, resolve=PUBLIC)
    assert result.pairs == [] and result.no_link == 2


def make_root(tmp_path, approved=(BEDSTUY,), monkeypatch=None):
    (tmp_path / "data").mkdir()
    (tmp_path / "registry").mkdir()
    rows = "".join(f'[[newsletter]]\nsender = "{s}"\ngroup = "Group {i}"\napproved = 2026-12-08\n\n' for i, s in enumerate(approved))
    (tmp_path / "registry" / "newsletters.toml").write_text(rows)
    if monkeypatch:
        monkeypatch.setenv("GMAIL_USER", INBOX)
        monkeypatch.setenv("GMAIL_APP_PASSWORD", "not-a-real-password")
    return tmp_path


def update(root, imap, model, budget=4.0):
    return inbox.update_inbox(root, model, web([]), Spend(), budget, NOW, connect=lambda user, password: imap, resolve=PUBLIC)


def state(root):
    return json.loads((root / "data" / "state.json").read_text())


def test_nothing_happens_without_an_app_password(tmp_path, monkeypatch):
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    root = make_root(tmp_path)
    result = inbox.update_inbox(root, Model(), web([]), Spend(), 4.0, NOW, connect=lambda u, p: 1 / 0)
    assert result == inbox.InboxResult(0, 0, 0, 0, None)


def test_only_approved_senders_reach_the_model(tmp_path, monkeypatch):
    root = make_root(tmp_path, monkeypatch=monkeypatch)
    model = Model({"items": [COAT, TOYS]})
    result = update(root, FakeImap({1: eml("drives.eml"), 2: eml("stranger.eml")}), model)
    assert len(model.calls) == 1 and "Our coat drive" in model.calls[0][2]
    assert result.read == 1 and result.made == 2 and result.error is None
    assert [s["sender"] for s in state(root)["unknown_senders"]] == ["deals@shop.example"]
    assert state(root)["inbox_uid"] == 2
    assert len(inbox.cached_pairs(root, NOW)) == 2


def test_a_second_run_calls_nothing(tmp_path, monkeypatch):
    root = make_root(tmp_path, monkeypatch=monkeypatch)
    imap, model = FakeImap({1: eml("drives.eml")}), Model({"items": [COAT]})
    update(root, imap, model)
    update(root, imap, model)
    assert len(model.calls) == 1


def test_mail_already_read_is_not_read_again_after_a_uidvalidity_change(tmp_path, monkeypatch):
    root = make_root(tmp_path, monkeypatch=monkeypatch)
    model = Model({"items": [COAT]})
    update(root, FakeImap({1: eml("drives.eml")}, uidvalidity=7), model)
    update(root, FakeImap({30: eml("drives.eml")}, uidvalidity=8), model)
    assert len(model.calls) == 1 and state(root)["inbox_uid"] == 30


def test_a_sender_approved_later_has_its_last_14_days_read_once(tmp_path, monkeypatch):
    root = make_root(tmp_path, approved=(), monkeypatch=monkeypatch)
    imap, model = FakeImap({1: eml("drives.eml"), 2: eml("stranger.eml")}), Model({"items": [COAT]})
    update(root, imap, model)
    assert model.calls == [] and state(root)["inbox_uid"] == 2
    (root / "registry" / "newsletters.toml").write_text(f'[[newsletter]]\nsender = "{BEDSTUY}"\ngroup = "Bed-Stuy Neighbors"\napproved = 2026-12-08\n')
    update(root, imap, model)
    update(root, imap, model)
    assert len(model.calls) == 1
    assert sum(1 for c in imap.calls if c[:2] == ("uid", "SEARCH") and "FROM" in c[2]) == 1


def test_a_budget_of_zero_reads_nothing_and_keeps_the_place(tmp_path, monkeypatch):
    root = make_root(tmp_path, monkeypatch=monkeypatch)
    model = Model({"items": [COAT]})
    result = update(root, FakeImap({1: eml("drives.eml")}), model, budget=0)
    assert model.calls == [] and result.waiting == 1
    assert state(root).get("inbox_uid") is None


def test_a_failed_call_keeps_the_place_at_the_last_mail_read(tmp_path, monkeypatch):
    root = make_root(tmp_path, approved=(BEDSTUY, "hello@harlempantry.example"), monkeypatch=monkeypatch)
    mails = {1: eml("drives.eml"), 2: eml("pantry.eml"), 3: eml("pantry.eml", "friday@harlempantry.example")}
    model = Model({"items": [COAT]}, AnswerError("stopped early: max_tokens"), {"items": []})
    result = update(root, FakeImap(mails), model)
    assert state(root)["inbox_uid"] == 1 and result.waiting == 2 and len(model.calls) == 2


def test_a_login_failure_is_an_error_not_a_crash(tmp_path, monkeypatch):
    import imaplib

    def refuse(user, password):
        raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")

    root = make_root(tmp_path, monkeypatch=monkeypatch)
    result = inbox.update_inbox(root, Model(), web([]), Spend(), 4.0, NOW, connect=refuse)
    assert "AUTHENTICATIONFAILED" in result.error and "not-a-real-password" not in result.error


def test_a_mail_in_a_charset_no_one_knows_is_still_opened():
    raw = (b"From: Deals <deals@shop.example>\nSubject: Hi\nDate: Mon, 07 Dec 2026 09:00:00 -0500\n"
           b"Message-ID: <x@shop.example>\nContent-Type: text/html; charset=\"x-nonsense\"\n\n<p>Coats wanted</p>\n")
    assert "Coats wanted" in inbox.parse(raw, 7, 9).text


class GappyImap(FakeImap):
    """Mail 2 is deleted between the search and the fetch."""

    def uid(self, command, *args):
        if command.upper() == "FETCH" and args[0] == "2":
            return "OK", [b")"]
        return super().uid(command, *args)


def test_a_mail_that_vanishes_or_cannot_be_opened_never_stops_the_morning(tmp_path, monkeypatch):
    root = make_root(tmp_path, monkeypatch=monkeypatch)
    real = inbox.parse
    monkeypatch.setattr(inbox, "parse", lambda raw, v, uid: (_ for _ in ()).throw(LookupError("odd")) if uid == 3 else real(raw, v, uid))
    result = update(root, GappyImap({1: eml("drives.eml"), 2: eml("pantry.eml"), 3: eml("stranger.eml")}), Model({"items": [COAT]}))
    assert result.read == 1 and result.unopened == 1 and result.error is None


def test_a_newsletter_that_fails_three_runs_is_set_aside_and_named(tmp_path, monkeypatch):
    root = make_root(tmp_path, monkeypatch=monkeypatch)
    imap = FakeImap({1: eml("drives.eml")})
    for _ in range(2):
        assert update(root, imap, Model(RuntimeError("nobody planned for this"))).set_aside == ()
    result = update(root, imap, Model(RuntimeError("nobody planned for this")))
    assert result.set_aside == (f'{BEDSTUY}, "Two drives this week"',) and state(root)["inbox_uid"] == 1


def test_each_redirect_hop_is_checked_before_it_is_requested():
    requested = []
    hops = {"/a": "http://127.0.0.1:43286/api/entries", "/b": "https://org.example/unsubscribe?u=1",
            "/c": "https://org.example/coats"}

    def handler(request):
        requested.append(str(request.url))
        if request.url.host == "click.example":
            return httpx.Response(302, headers={"Location": hops[request.url.path]})
        return httpx.Response(405 if request.method == "HEAD" else 200)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    assert inbox.clean_link("https://click.example/a", http, INBOX, resolve=PUBLIC) is None
    assert inbox.clean_link("https://click.example/b", http, INBOX, resolve=PUBLIC) is None
    assert inbox.clean_link("https://click.example/c", http, INBOX, resolve=PUBLIC) == "https://org.example/coats"
    assert not any("127.0.0.1" in u or "unsubscribe" in u for u in requested)


def test_an_approved_address_gmail_could_not_verify_is_not_read(tmp_path, monkeypatch):
    root = make_root(tmp_path, monkeypatch=monkeypatch)
    forged = b"\n".join(l for l in eml("drives.eml").split(b"\n") if not l.startswith((b"Authentication-Results", b"  ")))
    assert b"dmarc" not in forged
    model = Model({"items": [COAT]})
    result = update(root, FakeImap({1: forged}), model)
    assert model.calls == [] and result.read == 0
    assert state(root)["unknown_senders"] == [{"sender": BEDSTUY, "subject": "Two drives this week", "sent": "2026-12-07",
                                               "unverified": True}]
