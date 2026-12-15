from datetime import date, datetime, time

import pytest

from givingmap.listing import NY
from givingmap.registry import event_listing, expand, load_events, load_groups, load_standing, stale

SHIFT = '''
[[shift]]
id = "evloves-sunday"
group = "EV Loves NYC"
title = "Cook, pack and hand out meals"
filters = ["feed_people"]
days = ["sun"]
start = "09:30"
end = "14:30"
where = "281 E 7th St, New York, NY 10009"
lat = 40.723512
lon = -73.976606
who = "18 and up. Sign up ahead."
link = "https://evloves.nyc/volunteer"
checked = "2026-12-08"
'''

GROUP = '''
[[group]]
id = "a-fridge"
title = "A community fridge"
filters = ["food"]
where = "1 Main St, Brooklyn"
lat = 40.69
lon = -73.97
hours = "Open all day"
takes = "Fresh food, sealed and labeled."
link = "https://fridge.example.org"
checked = "2026-10-01"
'''

EVENT = '''
[[event]]
id = "a-toy-drive"
group = "A neighborhood group"
title = "Annual toy drive"
tab = "donate"
filters = ["toys"]
date = "2026-12-19"
start = "09:00"
end = "12:00"
where = "A market, Montague and Court Sts, Brooklyn"
neighborhood = "Downtown Brooklyn"
lat = 40.693722
lon = -73.990455
what_helps = "Bring a new toy or book."
link = "https://events.example/toy-drive"
checked = "2026-12-15"
'''


def write(tmp_path, text, name="r.toml"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_sunday_shift_falls_on_sundays(tmp_path):
    [shift] = load_standing(write(tmp_path, SHIFT))
    assert shift.start == time(9, 30) and shift.days == ("sun",)
    listing = expand(shift, date(2026, 12, 8), 14)
    assert [o.start.date() for o in listing.occurrences] == [date(2026, 12, 13), date(2026, 12, 20)]
    assert listing.occurrences[0].start.hour == 9 and listing.occurrences[0].end.hour == 14
    assert listing.tab == "volunteer" and listing.every == "Every Sunday" and listing.link == "https://evloves.nyc/volunteer"


def test_unknown_day_names_the_entry(tmp_path):
    with pytest.raises(ValueError, match="evloves-sunday"):
        load_standing(write(tmp_path, SHIFT.replace('["sun"]', '["funday"]')))


def test_unknown_group_filter_raises(tmp_path):
    with pytest.raises(ValueError, match="a-fridge"):
        load_groups(write(tmp_path, GROUP.replace('["food"]', '["knitting"]')))


def test_old_checks_are_stale(tmp_path):
    groups = load_groups(write(tmp_path, GROUP))
    shifts = load_standing(write(tmp_path, SHIFT, "s.toml"))
    assert groups[0].ein is None
    assert [x.id for x in stale([*groups, *shifts], today=date(2026, 12, 8))] == ["a-fridge"]


def test_a_group_is_a_neighborhood_group_only_when_the_curator_says_so(tmp_path):
    assert load_groups(write(tmp_path, GROUP))[0].neighborhood_group is False
    marked = GROUP.replace('checked = ', 'neighborhood_group = true\nchecked = ', 1)
    assert load_groups(write(tmp_path, marked))[0].neighborhood_group is True


def test_a_dated_event_is_one_listing_at_its_own_time(tmp_path):
    [event] = load_events(write(tmp_path, EVENT))
    listing = event_listing(event)
    assert listing.tab == "donate" and listing.filters == ("toys",) and listing.every is None
    assert [(o.start, o.end) for o in listing.occurrences] == [
        (datetime(2026, 12, 19, 9, 0, tzinfo=NY), datetime(2026, 12, 19, 12, 0, tzinfo=NY))]
    assert listing.place.precision == "address" and listing.place.neighborhood == "Downtown Brooklyn"
    assert listing.group == "A neighborhood group" and listing.link == "https://events.example/toy-drive"
    assert listing.where == "A market, Montague and Court Sts, Brooklyn" and listing.who is None


def test_an_event_filter_must_belong_to_its_tab(tmp_path):
    with pytest.raises(ValueError, match="a-toy-drive"):
        load_events(write(tmp_path, EVENT.replace('["toys"]', '["feed_people"]')))
    with pytest.raises(ValueError, match="a-toy-drive"):
        load_events(write(tmp_path, EVENT.replace('tab = "donate"', 'tab = "parties"')))


def test_an_event_that_ends_before_it_starts_names_the_entry(tmp_path):
    with pytest.raises(ValueError, match="a-toy-drive"):
        load_events(write(tmp_path, EVENT.replace('end = "12:00"', 'end = "08:00"')))


def test_no_events_file_means_no_events(tmp_path):
    assert load_events(tmp_path / "events.toml") == []
