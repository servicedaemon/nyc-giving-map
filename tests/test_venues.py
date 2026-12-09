import pytest

from givingmap.venues import load_venues, report, suggest, venue_for, venue_key

VENUES = '''
[[venue]]
name = "Trinity Commons"
address = "76 Trinity Place, New York, NY 10006"
source = "Ava, 2026-12-08"

[[venue]]
name = "Liz's Book Bar"
also = ["Lizs Bookbar"]
address = "315 Smith Street, Brooklyn, NY 11231"
source = "Ava, 2026-12-08"
'''


def test_names_match_however_the_source_spells_them():
    assert venue_key("Liz’s Book Bar") == venue_key("LIZ'S BOOK BAR") == venue_key("Liz&#8217;s  Book Bar") == "lizs book bar"
    assert venue_key("Café Erzulie") == venue_key("Cafe Erzulie") == "cafe erzulie"
    assert venue_key("Bread & Roses") == venue_key("Bread and Roses")


def test_the_list_maps_every_name_to_its_address(tmp_path):
    path = tmp_path / "venues.toml"
    path.write_text(VENUES)
    venues = load_venues(path)
    assert venue_for("Trinity Commons", venues) == "76 Trinity Place, New York, NY 10006"
    assert venue_for("Liz’s Book Bar", venues) == "315 Smith Street, Brooklyn, NY 11231"
    assert venue_for("Lizs Bookbar", venues) == "315 Smith Street, Brooklyn, NY 11231"
    assert venue_for("Trinity Church", venues) is None
    assert load_venues(tmp_path / "missing.toml") == {}


def test_a_venue_without_an_address_or_listed_twice_stops_the_run(tmp_path):
    path = tmp_path / "venues.toml"
    path.write_text('[[venue]]\nname = "Somewhere"\n')
    with pytest.raises(ValueError, match="name and an address"):
        load_venues(path)
    path.write_text(VENUES + '\n[[venue]]\nname = "Trinity Commons"\naddress = "1 Main St"\n')
    with pytest.raises(ValueError, match="listed twice"):
        load_venues(path)


def osm(name, house, road, suburb, postcode, lat="40.7", lon="-74.0"):
    return {"name": name, "lat": lat, "lon": lon, "display_name": f"{name}, {road}, {suburb}, New York",
            "address": {"house_number": house, "road": road, "suburb": suburb, "postcode": postcode}}


def test_suggestions_skip_listed_venues_ask_once_and_say_when_a_name_is_shared():
    asked = []

    def ask(name):
        asked.append(name)
        return {"Interference Archive": [osm("Interference Archive", "314", "7th Street", "Brooklyn", "11215")],
                "Woodbine": [osm("Woodbine", "585", "Woodward Avenue", "Queens", "11385"),
                             osm("Woodbine", "414", "Broadway", "Manhattan", "10013")]}.get(name, [])

    venues = {"trinity commons": "76 Trinity Place, New York, NY 10006"}
    cache = {}
    names = ["Interference Archive", "Trinity Commons", "Woodbine", None, "Avrililly's Creamery", "Interference Archive",
             "WOODBINE"]  # a name is asked once, however it is spelled
    held = [(n, (40.67, -73.98) if n == "Interference Archive" else None) for n in names]
    homes = {(40.67, -73.98): {"label": "314 7 STREET, Brooklyn, NY, USA", "neighborhood": None}}
    got = suggest(held, venues, ask, cache, where_is=homes.get, pause=lambda: None)
    assert asked == ["Interference Archive", "Woodbine", "Avrililly's Creamery"]
    assert [s["name"] for s in got] == ["Interference Archive", "Woodbine", "Avrililly's Creamery"]
    assert got[0]["found"][0]["address"] == "314 7th Street, Brooklyn, NY 11215"
    assert got[0]["calendar"]["label"] == "314 7 STREET, Brooklyn, NY, USA" and got[1]["calendar"] is None

    suggest(held, venues, ask, cache, pause=lambda: None)
    assert len(asked) == 3  # cached: OpenStreetMap is asked once per name

    page = report(got, "2026-12-08")
    assert "More than one place has this name" in page and "no place by this name" in page
    assert "The calendar it came from is based at 314 7 STREET, Brooklyn, NY, USA\n" in page and "None" not in page
    assert "© OpenStreetMap contributors" in page and "—" not in page
