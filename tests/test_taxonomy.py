from givingmap.taxonomy import FILTERS, KIND_TO_TAB, TABS, taxonomy_json


def test_tabs_in_menu_order():
    assert [t.key for t in TABS] == ["volunteer", "donate", "fundraisers"]
    assert [t.label for t in TABS] == ["Volunteer", "Donate", "Attend a fundraiser"]
    assert [t.color for t in TABS] == ["#ffb23e", "#49d39b", "#a98bff"]


def test_filter_keys_match_the_classifier_spike():
    assert [f.key for f in FILTERS["volunteer"]] == ["feed_people", "care_for_parks", "help_neighbors", "teach_mentor", "shelters_seniors", "organize"]
    assert [f.key for f in FILTERS["fundraisers"]] == ["benefit_shows", "food_for_a_cause", "games_trivia", "runs_walks", "galas_auctions", "matching"]
    assert [f.key for f in FILTERS["donate"]] == ["food", "clothes", "toys", "baby", "hygiene", "give_blood", "money"]
    assert "drives" not in FILTERS


def test_every_label_and_cover_line_is_filled_and_dash_free():
    for fs in FILTERS.values():
        for f in fs:
            assert f.label and f.covers and "—" not in f.label + f.covers


def test_kinds_map_to_dated_tabs_and_json_carries_everything():
    assert KIND_TO_TAB == {"volunteer": "volunteer", "fundraiser": "fundraisers", "drive": "donate"}
    j = taxonomy_json()
    assert [t["key"] for t in j["tabs"]] == [t.key for t in TABS]
    assert j["filters"]["donate"][5] == {"key": "give_blood", "label": "Give blood", "covers": "blood drives and buses", "night_color": "#ff6f48", "day_color": "#e04420"}


def test_a_drive_answered_before_drives_joined_donate_is_read_with_the_new_filters():
    from givingmap.listing import Decision
    from test_listing import first_answer
    old = {**first_answer(), "kind": "drive", "filters": ["food_drives", "coats_clothes"]}
    assert Decision.from_json(old).filters == ("food", "clothes")
    assert Decision.from_json({**old, "filters": ["supplies"]}).filters == ()  # no home in Donate: asked again


def test_committed_taxonomy_matches_code():
    import json
    from pathlib import Path

    committed = Path(__file__).resolve().parents[1] / "site" / "data" / "taxonomy.json"
    assert json.loads(committed.read_text()) == taxonomy_json()
