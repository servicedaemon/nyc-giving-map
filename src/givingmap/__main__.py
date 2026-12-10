"""uv run python -m givingmap run [--budget 10] [--window 28] [--max-new N] [--offline]
uv run python -m givingmap check-groups
uv run python -m givingmap suggest-venues
uv run python -m givingmap suggest-groups
uv run python -m givingmap inbox
uv run python -m givingmap daily [--no-fetch]
uv run python -m givingmap restore <id>
uv run python -m givingmap ack-reports
uv run python -m givingmap visitors"""

import argparse
import json
from datetime import datetime
from pathlib import Path

from .listing import NY

ROOT = Path(__file__).resolve().parents[2]


class NoAI:
    def ask(self, *args):
        raise RuntimeError("the AI is not called offline")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="givingmap")
    commands = parser.add_subparsers(dest="command", required=True)
    r = commands.add_parser("run", help="read, sort, place and write the map's data")
    r.add_argument("--budget", type=float, default=10.0, help="stop calling the AI past this many dollars")
    r.add_argument("--window", type=int, default=28, help="days ahead to read")
    r.add_argument("--max-new", type=int, default=None, help="screen at most this many new listings")
    r.add_argument("--offline", action="store_true", help="cached decisions only: no network, no AI")
    commands.add_parser("check-groups", help="check each donation group's link and charity record")
    commands.add_parser("suggest-venues", help="ask OpenStreetMap where the venues nothing could place are")
    commands.add_parser("suggest-groups", help="list the groups the leads name that aren't on a list yet")
    commands.add_parser("inbox", help="read new mail from the approved newsletters")
    d = commands.add_parser("daily", help="the morning's job: build the map, publish it, write the health note")
    d.add_argument("--no-fetch", action="store_true", help="use data/events.parquet as it is (the job fetches it)")
    rs = commands.add_parser("restore", help="bring a listing hidden by a report back onto the map")
    rs.add_argument("id", help="the id the morning's note gives")
    commands.add_parser("ack-reports", help="mark the reports in out/unnoted.json as told to Ava")
    commands.add_parser("visitors", help="the map's visitor counts: today so far, yesterday and this month")
    args = parser.parse_args(argv)

    if args.command == "run":
        from . import entries, inbox, loitering, nycfun
        from .entries import ROBOTS_AGENT
        from .publish import http_client
        from .robots import RobotsCache
        from .run import run
        from .sort.client import AnthropicClient, load_key

        data = ROOT / "data"
        if not args.offline:
            loitering.fetch(data, ROOT / ".env")
        client = NoAI() if args.offline else AnthropicClient(load_key(ROOT / ".env"))
        with http_client() as http:
            if not args.offline:
                loitering.fetch_neighborhoods(data, http)
                nycfun.fetch(data, http, RobotsCache(http, ROBOTS_AGENT))
            summary = run(data_dir=data, site_dir=ROOT / "site", registry_dir=ROOT / "registry", client=client,
                          http=http, now=datetime.now(NY), budget=args.budget, window=args.window,
                          max_new=args.max_new, offline=args.offline,
                          extra=[*inbox.cached_pairs(ROOT, datetime.now(NY)), *entries.cached_pairs(ROOT, datetime.now(NY))])
        print(json.dumps(summary.__dict__, indent=1))
    elif args.command == "inbox":
        from .inbox import update_inbox
        from .publish import http_client
        from .sort.client import AnthropicClient, load_key
        from .sort.sorter import Spend

        spend = Spend()
        with http_client() as http:
            result = update_inbox(ROOT, AnthropicClient(load_key(ROOT / ".env")), http, spend, 4.0, datetime.now(NY))
        if result.error:
            print(result.error)
            return 1
        print(f"{result.read} newsletters read, {result.made} listings made, {result.no_link} items without a usable "
              f"link, {result.waiting} waiting; ${spend.dollars:.2f}")
    elif args.command == "daily":
        import subprocess
        import sys

        import httpx

        from . import loitering, nycfun
        from .daily import daily
        from .entries import ROBOTS_AGENT
        from .robots import RobotsCache
        from .mapsite import site_from_env
        from .publish import http_client
        from .sort.client import AnthropicClient, load_key

        if not args.no_fetch:
            try:
                loitering.fetch(ROOT / "data", ROOT / ".env")
            except (subprocess.CalledProcessError, OSError) as error:
                # The last file stays; the note names it once it is a day and a half old.
                print(f"Loitering's file wasn't fetched ({type(error).__name__}); using the last one.", file=sys.stderr)
        with http_client() as http:
            if not args.no_fetch:
                try:
                    loitering.fetch_neighborhoods(ROOT / "data", http)
                except (httpx.HTTPError, ValueError) as error:
                    print(f"Loitering's neighborhoods file wasn't fetched ({error}); using the last one.", file=sys.stderr)
                try:
                    nycfun.fetch(ROOT / "data", http, RobotsCache(http, ROBOTS_AGENT))
                except (httpx.HTTPError, ValueError) as error:
                    print(f"NYC Fun Events' file wasn't fetched ({error}); using the last one.", file=sys.stderr)
            site = site_from_env(ROOT / ".env", http)
            result = daily(root=ROOT, site=site, client=AnthropicClient(load_key(ROOT / ".env")), http=http,
                           now=datetime.now(NY))
        print(result.note)
    elif args.command in ("restore", "ack-reports"):
        from .mapsite import SiteError, site_from_env
        from .publish import http_client

        with http_client() as http:
            site = site_from_env(ROOT / ".env", http)
            try:
                if args.command == "restore":
                    if not site.restore([args.id]):
                        print(f"No report has the id {args.id}.")
                        return 1
                    print(f"{args.id} is back on the map.")
                else:
                    ids = json.loads((ROOT / "out" / "unnoted.json").read_text())
                    site.ack(ids)
                    print(f"{len(ids)} reports marked as told.")
            except SiteError as error:
                print(f"The map site: {error}.")
                return 1
    elif args.command == "visitors":
        from .health import visitor_lines, visitors_since
        from .mapsite import SiteError, site_from_env
        from .publish import http_client

        today = datetime.now(NY).date()
        with http_client() as http:
            try:
                days = site_from_env(ROOT / ".env", http).visitors(visitors_since(today))
            except SiteError as error:
                print(f"The map site: {error}.")
                return 1
        print("\n".join(visitor_lines(days, today, today_so_far=True)))
    elif args.command == "check-groups":
        from .checks import check_groups, write_checks
        from .publish import http_client
        from .registry import load_groups

        groups = load_groups(ROOT / "registry" / "groups.toml")
        with http_client() as http:
            checks = check_groups(groups, http)
        write_checks(checks, ROOT / "data" / "group-checks.json", datetime.now(NY).date())
        for c in checks:
            print(f"{c.id:40} link {c.link_state:12} registered {c.registered}  {c.name_on_record or ''}")
        dead = [c.id for c in checks if c.link_state == "dead"]
        print(f"{sum(c.link_state == 'ok' for c in checks)} of {len(checks)} links working, {len(dead)} dead")
        return 1 if dead else 0
    elif args.command == "suggest-venues":
        import httpx

        from .place import in_city, listed_venue, reverse, venue_name
        from .publish import NO_PLACE, http_client
        from .run import load_json, save_json
        from .venues import load_venues, nominatim, report, suggest

        data = ROOT / "data"
        venues = load_venues(ROOT / "registry" / "venues.toml")
        held = load_json(data / "health.json", {}).get("held", [])
        unplaced = [(venue_name(h.get("address")), h.get("pin")) for h in held
                    if h.get("reason") == NO_PLACE and not listed_venue(h.get("address"), venues)]
        suggestions_path, geocodes_path = data / "venue-suggestions.json", data / "geocodes.json"
        cache, geocodes = load_json(suggestions_path, {}), load_json(geocodes_path, {})
        with http_client() as http:
            try:
                found = suggest(unplaced, venues, lambda name: nominatim(name, http), cache,
                                lambda pin: in_city(*pin, lambda lat, lon: reverse(lat, lon, http), geocodes))
            except httpx.HTTPError as error:
                print(f"A lookup didn't answer ({error}). Answers so far are saved; run it again later.")
                return 1
            finally:
                save_json(suggestions_path, cache)
                save_json(geocodes_path, geocodes)
        today = datetime.now(NY).date().isoformat()
        out = ROOT / "reports" / f"venue-suggestions-{today}.md"
        out.parent.mkdir(exist_ok=True)
        out.write_text(report(found, today))
        print(f"{len(found)} venues, {sum(bool(s['found']) for s in found)} with a suggestion: {out}")
    elif args.command == "suggest-groups":
        from .leads import LEADS_FILE, month_page, record
        from .run import load_json

        today = datetime.now(NY).date()
        added = record(ROOT / "data" / LEADS_FILE, load_json(ROOT / "data" / "health.json", {}).get("food_program_leads", []), today)
        out = ROOT / "reports" / f"groups-to-confirm-{today.isoformat()}.md"
        out.parent.mkdir(exist_ok=True)
        out.write_text(month_page(ROOT, today), encoding="utf-8")
        print(f"{added} new leads kept; the page: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
