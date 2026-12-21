import inspect
from datetime import datetime

from givingmap.listing import NY, Decision, Evidence
from givingmap.place import accept_match, geocode, in_city, load_neighborhoods, listed_venue, place_for, venue_name
from givingmap.venues import venue_key

HOODS = {"Bushwick": (40.6944, -73.9213), "Fort Greene": (40.6897, -73.9744)}


def decision(**overrides) -> Decision:
    base = dict(kind="volunteer", in_nyc=True, runs_food_program=False, filters=("feed_people",), title="Shift", group=None,
                start=datetime(2026, 12, 9, 10, tzinfo=NY), end=None, address=None, neighborhood=None, what_helps=None,
                who_can_come=None, evidence=Evidence("x", "Dec 9", "here"), confidence="high")
    return Decision(**{**base, **overrides})


def never_called(text):
    raise AssertionError(f"geocoder called with {text!r}")


def feature(label, lon=-74.0, lat=40.65, hood="Sunset Park", borough="Brooklyn"):
    return {"geometry": {"coordinates": [lon, lat]}, "properties": {"label": label, "neighbourhood": hood, "borough": borough}}


def answers(label, lon=-74.0, lat=40.65, hood="Sunset Park", borough="Brooklyn"):
    def fetch(text):
        return {"features": [feature(label, lon, lat, hood, borough)]}
    return fetch


def answers_all(*features):
    def fetch(text):
        return {"features": list(features)}
    return fetch


BLEECKER = answers_all(feature("18 BLEECKER STREET, Brooklyn, NY, USA", -73.92, 40.70, "Bushwick", "Brooklyn"),
                       feature("18 BLEECKER STREET, New York, NY, USA", -73.99, 40.72, "NoHo", "Manhattan"))


returns_sunset_park = answers("SUNSET PLAY CENTER, Brooklyn, NY, USA")


def test_accepts_the_same_address_spelled_differently():
    assert accept_match("332 Myrtle Ave Brooklyn", "332 MYRTLE AVENUE, Brooklyn, NY, USA")
    assert accept_match("Tompkins Square Park", "TOMPKINS SQUARE PARK, New York, NY, USA")
    assert accept_match("281 E 7th St, New York, NY 10009", "281 EAST 7 STREET, New York, NY, USA")
    assert accept_match("Floyd Bennett Field, 3159 Flatbush Ave, Brooklyn, NY, 11234", "3159 FLATBUSH AVENUE, Brooklyn, NY, USA")


def test_rejects_lookalikes():
    assert not accept_match("Sunset Center, Carmel, California", "SUNSET PLAY CENTER, Brooklyn, NY, USA")
    assert not accept_match("Bushwick", "BUSHWICK HOUSES, Brooklyn, NY, USA")
    assert not accept_match("330 Myrtle Ave Brooklyn", "332 MYRTLE AVENUE, Brooklyn, NY, USA")
    assert not accept_match("332 Fulton St Brooklyn", "332 MYRTLE AVENUE, Brooklyn, NY, USA")


def test_accepts_numbered_streets_and_the_house_number_after_a_venue():
    # Found in the first run: right addresses held "no place".
    assert accept_match("336 3rd Street, Brooklyn, NY 11215", "336 3 STREET, Brooklyn, NY, USA")
    assert accept_match("Kingsboro Temple SDA, 415 7th Street, Brooklyn, NY, 11215", "415 7 STREET, Brooklyn, NY, USA")
    assert accept_match("34-45 202nd Street, Bayside", "34-45 202 STREET, Bayside, NY, USA")
    assert accept_match("P.S. 5 - The Huguenot School, 348 Deisius Street, Staten Island", "348 DEISIUS STREET, Staten Island, NY, USA")
    assert accept_match("Wonderville, 1186 Broadway, Brooklyn, NY 11221", "1186 B'WAY, Brooklyn, NY, USA")


def test_rejects_numbered_street_lookalikes():
    assert not accept_match("415 7th Street, Brooklyn", "415 7 AVENUE, Brooklyn, NY, USA")
    assert not accept_match("320 East 20th Street, New York", "320 WEST 20 STREET, New York, NY, USA")
    assert not accept_match("P.S. 40, 320 East 20th Street, New York, NY 10003", "PS 40 PLGD, Brooklyn, NY, USA")
    assert not accept_match("St. Paul and St. Andrew United Methodist Church, 86th Street", "86 86 STREET, Brooklyn, NY, USA")


def test_geocode_caches_and_refuses_lookalikes():
    cache = {}
    hit = geocode("332 Myrtle Ave Brooklyn", answers("332 MYRTLE AVENUE, Brooklyn, NY, USA", -73.97, 40.69, "Fort Greene"), cache)
    assert hit[:3] == (40.69, -73.97, "332 MYRTLE AVENUE, Brooklyn, NY, USA") and hit.neighborhood == "Fort Greene"
    assert geocode("332 Myrtle Ave Brooklyn", never_called, cache) == hit
    assert geocode("Sunset Center, Carmel, California", returns_sunset_park, cache) is None


def test_the_same_address_in_two_boroughs_is_not_pinned_unless_the_borough_is_named():
    assert geocode("The Sheen Center, 18 Bleecker Street", BLEECKER, {}) is None
    hit = geocode("18 Bleecker Street, New York, NY 10012", BLEECKER, {})
    assert hit.neighborhood == "NoHo" and (hit.lat, hit.lon) == (40.72, -73.99)
    assert geocode("18 Bleecker St, Brooklyn", BLEECKER, {}).neighborhood == "Bushwick"


def test_a_match_in_another_borough_than_the_one_named_is_refused():
    queens = answers("332 MYRTLE AVENUE, Ridgewood, NY, USA", hood="Ridgewood", borough="Queens")
    assert geocode("332 Myrtle Ave, Brooklyn, NY 11205", queens, {}) is None


def test_an_answer_cached_before_every_match_was_kept_is_asked_again():
    cache = {"336 3rd street, brooklyn": {"lat": 40.67, "lon": -73.98, "label": "336 3 STREET, Brooklyn, NY, USA", "neighborhood": "Park Slope"}}
    hit = geocode("336 3rd Street, Brooklyn", answers("336 3 STREET, Brooklyn, NY, USA", -73.98, 40.67, "Park Slope"), cache)
    assert hit.neighborhood == "Park Slope" and isinstance(cache["336 3rd street, brooklyn"], list)


def test_address_gives_an_address_pin():
    p = place_for(decision(address="332 Myrtle Ave Brooklyn"), fetch=answers("332 MYRTLE AVENUE, Brooklyn, NY, USA", -73.97, 40.69, "Fort Greene"),
                  cache={}, neighborhoods=HOODS)
    assert (p.lat, p.lon, p.precision, p.neighborhood) == (40.69, -73.97, "address", "Fort Greene")


def test_neighborhood_only_uses_its_center_and_says_so():
    p = place_for(decision(address=None, neighborhood="Bushwick"), fetch=never_called, cache={}, neighborhoods=HOODS)
    assert p.precision == "neighborhood" and p.neighborhood == "Bushwick" and (p.lat, p.lon) == HOODS["Bushwick"]


def test_not_in_nyc_is_never_placed():
    assert place_for(decision(in_nyc=False, address="Sunset Center"), fetch=returns_sunset_park, cache={}, neighborhoods=HOODS) is None


def test_unmatched_address_falls_back_to_the_neighborhood_or_nothing():
    d = decision(address="Sunset Center, Carmel, California")
    assert place_for(d, fetch=returns_sunset_park, cache={}, neighborhoods=HOODS) is None
    p = place_for(decision(address="Sunset Center, Carmel", neighborhood="bushwick"), fetch=returns_sunset_park, cache={}, neighborhoods=HOODS)
    assert p.precision == "neighborhood" and p.neighborhood == "Bushwick"


def test_neighborhoods_load_from_loiterings_public_format(tmp_path):
    path = tmp_path / "neighborhoods.csv"
    path.write_text("neighborhood,lat,lon,events\nBushwick,40.6944,-73.9213,12\n")
    assert load_neighborhoods(path) == {"Bushwick": (40.6944, -73.9213)}


def test_missing_neighborhoods_say_where_they_come_from(tmp_path):
    import pytest

    with pytest.raises(SystemExit, match="Loitering NYC"):
        load_neighborhoods(tmp_path / "neighborhoods.csv")


def test_a_failed_lookup_is_not_remembered_as_no_match():
    import httpx
    import pytest

    def times_out(text):
        raise httpx.ConnectTimeout("slow")

    cache = {}
    with pytest.raises(httpx.ConnectTimeout):
        geocode("336 3rd Street, Brooklyn", times_out, cache)
    assert "336 3rd street, brooklyn" not in cache
    assert geocode("336 3rd Street, Brooklyn", answers("336 3 STREET, Brooklyn, NY, USA"), cache) is not None


def test_a_borough_word_inside_a_street_name_is_not_the_borough():
    from givingmap.place import named_borough
    assert named_borough("67 Manhattan Ave, Brooklyn, NY") == "Brooklyn"
    assert named_borough("120-55 Queens Blvd, Kew Gardens") is None
    assert named_borough("1 Brooklyn Ave, Brooklyn") == "Brooklyn"


def test_an_address_outside_nyc_is_never_pinned_whatever_the_model_said():
    manhattan = answers("100 WASHINGTON STREET, New York, NY, USA", borough="Manhattan")
    assert geocode("100 Washington Street, Hoboken, NJ 07030", manhattan, {}) is None
    assert geocode("100 Washington St, Boston, MA", manhattan, {}) is None
    brooklyn = answers("1 MAIN STREET, Brooklyn, NY, USA")
    assert geocode("1 Main Street, Hempstead, NY 11550", brooklyn, {}) is None  # Nassau
    assert geocode("1 Main Street, Brooklyn, NY 11201", brooklyn, {}) is not None
    hoboken = decision(address="100 Washington Street, Hoboken, NJ 07030", neighborhood="Bushwick")
    assert place_for(hoboken, fetch=manhattan, cache={}, neighborhoods=HOODS) is None


def by_text(**replies):
    """A fake GeoSearch that answers each query text with its own features (nothing for any other text)."""
    def fetch(text):
        return {"features": replies.get(text, [])}
    return fetch


def test_a_venue_name_before_the_street_is_searched_again_without_it():
    fetch = by_text(**{"Grace Church, 802 Broadway, New York, NY, 10003": [feature("GRACE CHURCH, New York, NY, USA", borough="Manhattan")],
                       "802 Broadway, New York, NY, 10003": [feature("802 BROADWAY, New York, NY, USA", -73.991, 40.732, "Greenwich Village", "Manhattan")]})
    hit = geocode("Grace Church, 802 Broadway, New York, NY, 10003", fetch, {})
    assert hit and hit.label == "802 BROADWAY, New York, NY, USA"


def test_a_venue_on_the_hand_kept_list_is_placed_at_its_address():
    venues = {"trinity commons": "76 Trinity Place, New York, NY 10006"}
    fetch = by_text(**{"76 Trinity Place, New York, NY 10006": [feature("76 TRINITY PLACE, New York, NY, USA", -74.012, 40.708, "Financial District", "Manhattan")]})
    for spelled in ("Trinity Commons", "TRINITY COMMONS, NYC", "Trinity  Commons"):
        p = place_for(decision(address=spelled), fetch=fetch, cache={}, neighborhoods=HOODS, venues=venues)
        assert p and (p.lat, p.lon, p.precision) == (40.708, -74.012, "address"), spelled


def city_says(borough, km=0.02, hood="Park Slope", label="274 GARFIELD PLACE, Brooklyn, NY, USA"):
    def look_up(lat, lon):
        return {"features": [{"properties": {"borough": borough, "neighbourhood": hood, "distance": km, "label": label}}]}
    return look_up


def test_a_point_is_described_only_when_the_city_says_it_is_in_a_borough_near_an_address():
    got = in_city(40.67103, -73.97442, city_says("Brooklyn"), {})
    assert got and (got["label"], got["neighborhood"]) == ("274 GARFIELD PLACE, Brooklyn, NY, USA", "Park Slope")
    assert in_city(40.7440, -74.0324, city_says(None, km=3.2), {}) is None  # Hoboken
    assert in_city(40.67103, -73.97442, city_says("Brooklyn", km=0.9), {}) is None  # far from any address


def test_a_sources_pin_never_places_a_listing():
    # Loitering's pin is where the calendar's group is based, not where each event is: a gallery's
    # calendar pins its shows at the Morgan Library, the Brooklyn Museum and in Michigan all to Chelsea.
    assert "pin" not in inspect.signature(place_for).parameters


def test_a_street_the_listing_gives_wins_over_a_venue_on_the_list():
    venues = {"trinity commons": "76 Trinity Place, New York, NY 10006"}
    fetch = by_text(**{"Trinity Commons, 120 Broadway, New York, NY 10271": [feature("120 BROADWAY, New York, NY, USA", -74.0106, 40.7084, "Financial District", "Manhattan")],
                       "76 Trinity Place, New York, NY 10006": [feature("76 TRINITY PLACE, New York, NY, USA", -74.012, 40.708, "Financial District", "Manhattan")]})
    p = place_for(decision(address="Trinity Commons, 120 Broadway, New York, NY 10271"), fetch=fetch, cache={}, neighborhoods=HOODS, venues=venues)
    assert p and (p.lat, p.lon) == (40.7084, -74.0106)
    # A street that can't be found is not swapped for the listed venue's address.
    assert place_for(decision(address="Trinity Commons, 1 Other Street, Queens"), fetch=fetch, cache={}, neighborhoods=HOODS, venues=venues) is None


def test_the_street_alone_is_not_asked_when_the_whole_address_was_found_in_two_boroughs():
    asked = []
    both = [feature("18 BLEECKER STREET, New York, NY, USA", -73.994, 40.725, "NoHo", "Manhattan"),
            feature("18 BLEECKER STREET, Brooklyn, NY, USA", -73.927, 40.698, "Bushwick", "Brooklyn")]
    replies = {"Sheen Center, 18 Bleecker Street": both, "18 Bleecker Street": both[:1]}

    def fetch(text):
        asked.append(text)
        return {"features": replies.get(text, [])}

    assert geocode("Sheen Center, 18 Bleecker Street", fetch, {}) is None
    assert asked == ["Sheen Center, 18 Bleecker Street"]


def test_a_venue_name_is_what_an_address_gives_when_it_gives_no_street():
    assert venue_name("Trinity Commons") == "Trinity Commons"
    assert venue_name("Woodbine, Bushwick") == "Woodbine"
    assert venue_name("92nd Street Y") == "92nd Street Y"
    assert venue_name("Main Building Cafeteria and Annex Lobby, P.S. / I.S. 30 - The Mary White Ovington School") == "Main Building Cafeteria and Annex Lobby"
    for no_name in ("Grace Church, 802 Broadway, New York, NY, 10003", "123 Main Street, Brooklyn", "Brooklyn", "New York, NY", "", None):
        assert venue_name(no_name) is None, no_name


def test_a_generic_room_name_is_listed_with_its_school_and_matches_only_that_school():
    venues = {venue_key("Main Building Cafeteria and Annex Lobby, P.S. / I.S. 30 - The Mary White Ovington School"): "7002 4th Avenue, Brooklyn, NY 11209"}
    fetch = by_text(**{"7002 4th Avenue, Brooklyn, NY 11209": [feature("7002 4 AVENUE, Brooklyn, NY, USA", -74.0246, 40.6335, "Bay Ridge", "Brooklyn")]})
    here = decision(address="Main Building Cafeteria and Annex Lobby, P.S. / I.S. 30 - The Mary White Ovington School")
    p = place_for(here, fetch=fetch, cache={}, neighborhoods=HOODS, venues=venues)
    assert p and (p.lat, p.lon) == (40.6335, -74.0246)
    elsewhere = decision(address="Main Building Cafeteria and Annex Lobby, P.S. 99 - Isaac Asimov School")
    assert place_for(elsewhere, fetch=fetch, cache={}, neighborhoods=HOODS, venues=venues) is None
    assert listed_venue(here.address, venues) == "7002 4th Avenue, Brooklyn, NY 11209"
    assert listed_venue("Main Building Cafeteria and Annex Lobby, 7002 4th Avenue", venues) is None  # it gives a street


def test_geosearch_html_reply_is_an_http_error():
    import httpx as _httpx
    import pytest as _pytest

    from givingmap.place import geosearch, reverse

    html = _httpx.Client(transport=_httpx.MockTransport(lambda r: _httpx.Response(200, html="<html>busy</html>")))
    with _pytest.raises(_httpx.HTTPError):
        geosearch("332 Myrtle Ave, Brooklyn", html)
    with _pytest.raises(_httpx.HTTPError):
        reverse(40.69, -73.97, html)


def test_a_hyphenated_house_number_matches_however_its_second_part_is_padded():
    # A Ridgewood Reservoir cleanup gave "58-2 Vermont Place"; the city spells it 58-02 (2026-12-21).
    assert accept_match("58-2 Vermont Place, Queens, NY 11385", "58-02 VERMONT PLACE, Forest Park, NY, USA")
    assert accept_match("58-02 Vermont Place, Queens", "58-02 VERMONT PLACE, Forest Park, NY, USA")
    assert not accept_match("58-2 Vermont Place, Queens", "58-20 VERMONT PLACE, Forest Park, NY, USA")
    assert not accept_match("58-2 Vermont Place, Queens", "2-58 VERMONT PLACE, Forest Park, NY, USA")


def test_an_address_listed_whole_is_placed_by_the_list_even_when_it_gives_a_street():
    # Ticket sites give Trans-Pecos as "9-15 Wyckoff Ave", a number the city doesn't have (it is 915).
    given = "Trans-Pecos, 9-15 Wyckoff Ave, Ridgewood, Queens, NY 11385"
    venues = {venue_key(given): "915 Wyckoff Ave, Queens, NY 11385", "trans pecos": "915 Wyckoff Ave, Queens, NY 11385"}
    fetch = by_text(**{"915 Wyckoff Ave, Queens, NY 11385": [feature("915 WYCKOFF AVENUE, Ridgewood, NY, USA", -73.906218, 40.697066, "Ridgewood", "Queens")]})
    p = place_for(decision(address=given), fetch=fetch, cache={}, neighborhoods=HOODS, venues=venues)
    assert p and (p.lat, p.lon, p.precision) == (40.697066, -73.906218, "address")
    # Listed by its name alone, a venue still never replaces a street the listing gives.
    assert place_for(decision(address="Trans-Pecos, 12 Other Street, Queens"), fetch=fetch, cache={}, neighborhoods=HOODS, venues=venues) is None
