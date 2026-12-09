"""Regression check against the classifier spike: decide its 120 listings again (about $0.80).

    uv run python -m givingmap.sort.regress

Passes when at least 110 kinds match the spike's Sonnet answers. Needs the
git-ignored fixtures in tests/fixtures/spike/ and the key in .env.
"""

import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

from ..listing import RawListing, ny_datetime
from .client import AnthropicClient, load_key
from .sorter import DecisionCache, Spend, decide

ROOT = Path(__file__).resolve().parents[3]
SPIKE = ROOT / "tests" / "fixtures" / "spike"
NEEDED = 110


def spike_raws() -> list[RawListing]:
    rows = json.loads((SPIKE / "sample.json").read_text(encoding="utf-8"))
    return [
        RawListing(url=r["url"], title=r["title"], description=r.get("description") or None,
                   start=ny_datetime(r.get("date_start")), end=ny_datetime(r.get("date_end")),
                   location=r.get("location"), source=r.get("source_name") or "loitering")
        for r in rows
    ]


def spike_kinds() -> dict[str, str]:
    lines = (SPIKE / "results" / "claude-sonnet-5-5.jsonl").read_text(encoding="utf-8").splitlines()
    return {r["url"]: r["answer"]["kind"] for r in map(json.loads, lines) if r.get("answer")}


def main() -> int:
    raws, expected = spike_raws(), spike_kinds()
    spend, errors = Spend(), []
    with tempfile.TemporaryDirectory() as tmp:
        decisions = decide(raws, AnthropicClient(load_key(ROOT / ".env")), DecisionCache(Path(tmp) / "d.jsonl"),
                           spend=spend, budget=2.0, errors=errors)
    matched = [u for u, k in expected.items() if u in decisions and decisions[u].kind == k]
    print(f"decided {len(decisions)} of {len(raws)}, {len(errors)} errors, ${spend.dollars:.2f}")
    print(f"kinds matching the spike: {len(matched)} of {len(expected)} (need {NEEDED})")
    changed = Counter((expected[u], decisions[u].kind) for u in expected if u in decisions and decisions[u].kind != expected[u])
    for (was, now), n in changed.most_common():
        print(f"  {was} -> {now}: {n}")
    for url, message in errors[:5]:
        print("  error:", url, message)
    return 0 if len(matched) >= NEEDED else 1


if __name__ == "__main__":
    sys.exit(main())
