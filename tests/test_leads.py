import json
from datetime import date
from pathlib import Path

from givingmap.leads import clusters, group_key, on_lists, page, record
from givingmap.registry import load_groups, load_standing

REGISTRY = Path(__file__).resolve().parents[1] / "registry"
ALL_SOULS = ["All Souls", "All Souls (Monday Night Hospitality)", "All Souls Church",
             "All Souls Monday Night Hospitality", "All Souls NYC", "All Souls Unitarian Church"]


def lead(group, title="A shift", url=None, kind="volunteer", seen="2026-12-08"):
    return {"seen": seen, "group": group, "title": title, "url": url or f"https://x.example/{group}", "kind": kind}


def one(names):
    found = clusters([lead(n) for n in names])
    assert len(found) == 1, [c.name for c in found]
    return found[0]


def test_the_six_all_souls_spellings_are_one_group():
    c = one(ALL_SOULS)
    assert c.name == "All Souls"
    assert sorted(c.spellings) == sorted(ALL_SOULS) and len(c.listings) == 6


def test_riverside_is_one_group():
    one(["Riverside Food Pantry", "The Riverside Church", "Riverside Church (TRC NYC)"])


def test_st_james_is_one_group():
    one(["St James", "St James'", "St. James"])
    assert group_key("St. James") == group_key("St James'") == {"st", "james"}


def test_two_food_not_bombs_chapters_stay_two():
    assert len(clusters([lead("Food Not Bombs Bushwick"), lead("Harlem Food Not Bombs")])) == 2


def test_a_name_of_only_common_words_keeps_its_words():
    assert group_key("Community Kitchen and Pantry") == {"community", "kitchen"}
    assert group_key("The Food Pantry") == {"the", "food", "pantry"}


def test_names_already_on_a_list():
    groups, shifts = load_groups(REGISTRY / "groups.toml"), load_standing(REGISTRY / "standing.toml")
    assert on_lists(one(["CHiPS"]), groups, shifts) == ["Donate list", "Weekly shifts"]
    assert "Weekly shifts" in on_lists(one(["The Church of the Holy Apostles"]), groups, shifts)
    assert on_lists(one(["BALAA"]), groups, shifts) == []


def test_a_lead_outside_nyc_or_without_a_name_is_never_recorded_and_a_link_is_recorded_once(tmp_path):
    path = tmp_path / "group-leads.jsonl"
    leads = [
        {"group": "Food Not Bombs Syracuse", "title": "Share a meal", "url": "https://fnb.example/syr", "kind": "volunteer", "in_nyc": False},
        {"group": "Harlem Food Not Bombs", "title": "Share a meal", "url": "https://fnb.example/harlem", "kind": "volunteer", "in_nyc": True},
        {"group": None, "title": "A pantry with no name given", "url": "https://x.example/p", "kind": "volunteer", "in_nyc": True},
    ]
    assert record(path, leads, date(2026, 12, 8)) == 1
    assert record(path, leads, date(2026, 12, 9)) == 0
    assert [json.loads(l) for l in path.read_text().splitlines()] == [
        {"seen": "2026-12-08", "group": "Harlem Food Not Bombs", "title": "Share a meal", "url": "https://fnb.example/harlem", "kind": "volunteer"}]


def test_the_page_lists_new_groups_a_to_z_then_known_ones_then_waiting_newsletters():
    groups, shifts = load_groups(REGISTRY / "groups.toml"), load_standing(REGISTRY / "standing.toml")
    found = clusters([lead("Harlem Food Not Bombs", "Share a meal", "https://fnb.example/harlem"),
                      lead("BALAA", "BALAA Afterschool Program", "https://www.balaa.org/x", "help_for_recipients"),
                      lead("BALAA Inc", "Coat drive", "https://www.balaa.org/y", "drive"),
                      lead("CHiPS", "Soup night", "https://chips.example/soup")])
    waiting = [{"sender": "news@pantry.example", "subject": "December shifts", "sent": "2026-12-03"}]
    text = page(found, groups, shifts, "2026-12", waiting=waiting)
    assert text.startswith("# New groups to confirm, December 2026")
    assert "until you confirm" in text and "own page first" in text and "docs/" not in text
    assert text.index("BALAA") < text.index("Harlem Food Not Bombs") < text.index("CHiPS")
    assert "BALAA Inc" in text and "[Coat drive](https://www.balaa.org/y)" in text
    assert "news@pantry.example" in text and "December shifts" in text
    assert "—" not in text


def test_a_one_word_name_on_a_list_matches_only_itself():
    groups, shifts = load_groups(REGISTRY / "groups.toml"), load_standing(REGISTRY / "standing.toml")
    # "Astoria Food Pantry" and "The Door" are one word once the common words go.
    assert on_lists(one(["Astoria Houses Tenants Association"]), groups, shifts) == []
    assert on_lists(one(["Open Door Pantry"]), groups, shifts) == []
    assert on_lists(one(["Astoria Food Pantry"]), groups, shifts) == ["Donate list", "Weekly shifts"]


def test_a_newsletter_gmail_could_not_verify_says_so():
    waiting = [{"sender": "news@bedstuy.example", "subject": "Coats", "sent": "2026-12-07", "unverified": True}]
    text = page([], [], [], "2026-12", waiting=waiting)
    assert "news@bedstuy.example" in text and "couldn't verify" in text
