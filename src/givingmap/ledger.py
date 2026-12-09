"""AI dollars per month, in data/spend.json ({"2026-12": 6.38}), for the monthly guard."""

import json
from pathlib import Path


def month_total(path: Path, month: str) -> float:
    return json.loads(path.read_text()).get(month, 0.0) if path.exists() else 0.0


def record(path: Path, month: str, dollars: float) -> float:
    """Add a run's dollars to its month and return the month's total."""
    totals = json.loads(path.read_text()) if path.exists() else {}
    totals[month] = round(totals.get(month, 0.0) + dollars, 4)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(totals, indent=1, sort_keys=True) + "\n")
    return totals[month]
