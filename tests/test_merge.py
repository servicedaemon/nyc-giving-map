from dataclasses import replace
from datetime import date, datetime, timedelta

from givingmap.listing import NY, Listing, Occurrence, Place
from givingmap.merge import merge

BOWERY = Place(40.7203, -73.9934, "address", "Lower East Side")


def listing(id, title, start, place=BOWERY, group="Holiday Market", **kw):
    return Listing(id=id, tab="volunteer", filters=("help_neighbors",), title=title, group=group, place=place,
                   occurrences=(Occurrence(start, None),), what_helps=kw.get("what_helps"), who=kw.get("who"),
                   link=f"https://x.org/{id}", source="calendars", last_seen=date(2026, 12, 8), where="115 Bowery")


def test_numbered_shifts_become_one_pin_with_every_date():
    days = [14, 10, 9, 12, 22, 23, 25, 27]
    names = ["7", "10", "E", "K", "22", "23", "25", "27"]
    shifts = [listing(f"s{n}", f"Volunteer Shift {n}: Holiday Market 2026", datetime(2026, 12, d, 12, tzinfo=NY)) for n, d in zip(names, days)]
    [one] = merge(shifts)
    assert len(one.occurrences) == 8
    assert [o.start.day for o in one.occurrences] == sorted(days)
    assert "Shift" not in one.title


def test_same_day_lookalikes_nearby_merge_keeping_the_fuller_one():
    a = listing("a", "Winter coat drive at the church", datetime(2026, 12, 12, 10, tzinfo=NY), group=None)
    near = Place(BOWERY.lat + 0.0005, BOWERY.lon, "address", None)  # about 55 m north
    b = listing("b", "Coat drive", datetime(2026, 12, 12, 11, tzinfo=NY), place=near, group="St Mark's", what_helps="Bring coats")
    [one] = merge([a, b])
    assert one.id == "b"


def test_far_apart_or_other_days_stay_apart():
    a = listing("a", "Coat drive", datetime(2026, 12, 12, 10, tzinfo=NY), group=None)
    far = Place(BOWERY.lat + 0.01, BOWERY.lon, "address", None)  # about 1.1 km
    b = listing("b", "Coat drive", datetime(2026, 12, 12, 10, tzinfo=NY), place=far, group="Other")
    c = listing("c", "Coat drive", datetime(2026, 12, 13, 10, tzinfo=NY), group="Other")
    assert len(merge([a, b, c])) == 3


def test_the_same_event_listed_twice_keeps_every_date_of_both():
    eleventh = datetime(2026, 12, 11, 16, tzinfo=NY)
    a = replace(listing("a", "Holiday Market 2026", eleventh),
                occurrences=(Occurrence(eleventh, eleventh + timedelta(hours=4)), Occurrence(datetime(2026, 12, 20, 15, tzinfo=NY), None)))
    b = listing("b", "Holiday Market", eleventh, what_helps="Sell crafts")
    [one] = merge([a, b])
    assert one.id == "b"
    assert [(o.start.day, o.end is not None) for o in one.occurrences] == [(11, True), (20, False)]


def test_two_groups_or_an_address_and_a_neighborhood_center_stay_apart():
    day = datetime(2026, 12, 12, 10, tzinfo=NY)
    assert len(merge([listing("a", "Coat drive", day, group="St Mark's"),
                      listing("b", "Winter coat drive", day, group="Bowery Mission")])) == 2
    center = Place(BOWERY.lat + 0.0005, BOWERY.lon, "neighborhood", "Lower East Side")
    assert len(merge([listing("c", "Coat drive", day, group=None),
                      listing("d", "Coat drive", day, place=center, group=None)])) == 2


def test_one_series_is_one_pin_however_the_model_worded_each_date():
    def dated(id, title, day, group, series):
        return replace(listing(id, title, datetime(2026, 12, day, 9, tzinfo=NY), group=group), series=series)
    soup = [dated("a", "Friday Soup Kitchen Volunteering", 11, "All Souls Church", "Friday Soup Kitchen"),
            dated("b", "Friday Soup Kitchen", 25, "All Souls NYC", "Friday Soup Kitchen")]
    monday = dated("c", "Monday Night Hospitality", 14, "All Souls", "Monday Night Hospitality")
    first, second = merge([*soup, monday])
    assert [o.start.day for o in first.occurrences] == [11, 25]
    assert second.title == "Monday Night Hospitality"


def test_joined_shifts_carry_every_id():
    shifts = [listing(f"s{n}", f"Volunteer Shift {n}: Holiday Market 2026", datetime(2026, 12, d, 12, tzinfo=NY)) for n, d in (("7", 14), ("10", 10))]
    [one] = merge(shifts)
    assert set(one.members) == {"s7", "s10"}
