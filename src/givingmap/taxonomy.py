"""The map's tabs and filters. Every tab and filter key is defined here and nowhere else.

Labels and "covers" lines follow design section 3; colors follow the mockup
(night color, day color). The page reads `site/data/taxonomy.json`, written from
`taxonomy_json()`, so it never repeats these keys.
"""

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Tab:
    key: str
    label: str
    color: str
    unit_one: str
    unit_many: str


@dataclass(frozen=True)
class Filter:
    key: str
    label: str
    covers: str  # shown on hover
    night_color: str
    day_color: str


TABS: tuple[Tab, ...] = (
    Tab("volunteer", "Volunteer", "#ffb23e", "shift", "shifts"),
    # Donate holds both the groups that take things year-round and the dated drives (Ava, 2026-12-08).
    Tab("donate", "Donate", "#49d39b", "place", "places"),
    Tab("fundraisers", "Attend a fundraiser", "#a98bff", "fundraiser", "fundraisers"),
)

FILTERS: dict[str, tuple[Filter, ...]] = {
    "volunteer": (
        Filter("feed_people", "Feed people", "pantries, soup kitchens", "#ffb23e", "#e07f00"),
        Filter("care_for_parks", "Care for parks", "planting, cleanups", "#49d39b", "#1f9e6a"),
        Filter("help_neighbors", "Help neighbors", "grocery runs, fridges, mutual aid", "#3ec9de", "#0f9fb5"),
        Filter("teach_mentor", "Teach & mentor", "tutoring, reading, mentoring", "#8fb8ff", "#3f74d6"),
        Filter("shelters_seniors", "Shelters & seniors", "shelter meals, senior visits", "#ff5f93", "#e0336f"),
        Filter("organize", "Organize", "phone banks, rallies, tenant groups", "#a98bff", "#7b55f0"),
    ),
    "donate": (
        Filter("food", "Food", "pantries, fridges, food drives", "#ffb23e", "#e07f00"),
        Filter("clothes", "Coats & clothes", "clothing closets, coat drives", "#8fb8ff", "#3f74d6"),
        Filter("toys", "Toys & books", "toy drives, kids’ books, school supplies", "#ff5f93", "#e0336f"),
        Filter("baby", "Baby supplies", "diapers, formula, wipes", "#49d39b", "#1f9e6a"),
        Filter("hygiene", "Personal care", "toiletries, socks, period products", "#3ec9de", "#0f9fb5"),
        Filter("give_blood", "Give blood", "blood drives and buses", "#ff6f48", "#e04420"),
        Filter("money", "Money", "groups that take gifts online", "#e0b84f", "#c08a00"),
    ),
    "fundraisers": (
        Filter("benefit_shows", "Benefit shows", "concerts, comedy, drag nights", "#a98bff", "#7b55f0"),
        Filter("food_for_a_cause", "Food for a cause", "bake sales, dinners, restaurant nights", "#ffb23e", "#e07f00"),
        Filter("games_trivia", "Games & trivia", "trivia, bingo, tournaments", "#3ec9de", "#0f9fb5"),
        Filter("runs_walks", "Runs & walks", "5Ks, walkathons, bike rides", "#49d39b", "#1f9e6a"),
        Filter("galas_auctions", "Galas & auctions", "dinners, silent auctions", "#e0b84f", "#c08a00"),
        Filter("matching", "Matching campaigns", "gifts doubled until a deadline", "#ff5f93", "#e0336f"),
    ),
}

# The AI's kinds that become dated listings, and the tab each one goes on.
KIND_TO_TAB = {"volunteer": "volunteer", "fundraiser": "fundraisers", "drive": "donate"}

# Drive filters the AI used before drives joined Donate, read as Donate's (None: no home there, so asked again).
OLD_DRIVE_FILTERS = {"coats_clothes": "clothes", "toys_books": "toys", "food_drives": "food", "supplies": None}


def filter_keys(tab: str) -> frozenset[str]:
    return frozenset(f.key for f in FILTERS[tab])


def taxonomy_json() -> dict:
    return {
        "tabs": [asdict(t) for t in TABS],
        "filters": {tab: [asdict(f) for f in fs] for tab, fs in FILTERS.items()},
    }
