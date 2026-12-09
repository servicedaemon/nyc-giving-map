from datetime import date, datetime, timedelta

import duckdb

from givingmap import health
from givingmap.entries import EntriesResult, EntryResult
from givingmap.inbox import InboxResult
from givingmap.listing import NY
from givingmap.loitering import newest_scrape
from givingmap.run import Summary

NOW = datetime(2026, 12, 8, 5, 10, tzinfo=NY)


def summary(volunteer=30, donate=5, fundraisers=10, **kw):
    s = Summary({"volunteer": volunteer, "donate": donate, "fundraisers": fundraisers}, {"no place": 3}, 31, 4, 0.42,
                live_next_7_days={"volunteer": volunteer, "donate": donate, "fundraisers": fundraisers})
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def problems(today=None, last=None, **kw):
    args = dict(newest_scrape=NOW - timedelta(hours=12), now=NOW, month_dollars=6.0, reports=[], unpublished=None,
                monday=False, stale_registry=[], venues_not_found=[], dead_groups=[], inbox_error=None)
    args.update(kw)
    return health.problems(today or summary(), last or summary(), **args)


def test_a_healthy_day_has_no_problems():
    assert problems() == []


def test_collapse():
    assert health.collapse(summary(20, 0, 0), summary(50, 0, 0)) is not None
    assert health.collapse(summary(2, 0, 0), summary(8, 0, 0)) is None
    assert health.collapse(summary(0, 0, 0), summary(0, 0, 0)) is not None
    assert health.collapse(summary(0, 0, 0), None) is not None
    assert health.collapse(summary(30, 5, 10), None) is None


def test_two_collapsed_days_in_a_row_both_compare_with_the_last_published_day():
    last_published = summary(50, 0, 0)
    assert health.collapse(summary(20, 0, 0), last_published) is not None
    assert health.collapse(summary(21, 0, 0), last_published) is not None


def test_each_problem_is_named():
    assert "Loitering" in problems(newest_scrape=None)[0]
    assert "40 hours" in problems(newest_scrape=NOW - timedelta(hours=40))[0]
    assert "errors" in problems(today=summary(errors=10))[0]
    assert "budget" in problems(today=summary(over_budget=True))[0]
    assert "$40" in problems(month_dollars=40.0)[0]
    assert "under half" in problems(unpublished="today's build has under half the listings of the last published day")[0]
    assert "food-bank" in problems(dead_groups=["food-bank"])[0]
    assert "St. Mark's Hall" in problems(venues_not_found=["St. Mark's Hall"])[0]
    assert "AUTHENTICATIONFAILED" in problems(inbox_error="the inbox could not be read: [AUTHENTICATIONFAILED]")[0]
    report = {"id": "abc123", "title": "Coat drive", "label": "Wrong date or time", "status": "hidden"}
    assert "Coat drive" in problems(reports=[report])[0] and "abc123" in problems(reports=[report])[0]
    assert problems(stale_registry=["kitchen-sunday"]) == []
    assert "kitchen-sunday" in problems(monday=True, stale_registry=["kitchen-sunday"])[0]


def test_the_note_says_nothing_broke_and_has_no_em_dash():
    inbox = InboxResult(read=2, made=3, no_link=1, waiting=0, error=None)
    entries = EntriesResult([EntryResult("a", "listing", None, None, None, False), EntryResult("b", "held", None, None, "page can't be read", True)], 1)
    text = health.note(summary(), [], added=4, gone=2, hidden_by_reports=1, reports=[], month_dollars=6.8, inbox=inbox, entries=entries, visitors={}, day=NOW.date())
    assert "Nothing broke." in text and "—" not in text
    assert "2 newsletters read" in text and "page can't be read" in text and "$6.80" in text


def test_a_report_line_says_how_to_bring_it_back():
    report = {"id": "abc123", "title": "Coat drive", "label": "Wrong date or time", "status": "hidden"}
    text = health.note(summary(), ["x"], added=0, gone=0, hidden_by_reports=1, reports=[report], month_dollars=1.0, inbox=None, entries=None, visitors={}, day=NOW.date())
    assert "Coat drive" in text and "Wrong date or time" in text and "restore abc123" in text


def test_summary_round_trips_through_json():
    s = summary(errors=2)
    assert Summary.from_json(s.__dict__) == s
    assert Summary.from_json({"live_by_tab": {}, "held_by_reason": {}, "groups": 0, "standing": 0, "dollars": 0}).errors == 0


def test_newest_scrape(tmp_path):
    assert newest_scrape(tmp_path / "missing.parquet") is None
    path = tmp_path / "events.parquet"
    duckdb.connect().execute(f"copy (select timestamptz '2026-12-07 16:37:00-05' as scraped_at union all select timestamptz '2026-12-06 10:00:00-05') to '{path}' (format parquet)")
    assert newest_scrape(path) == datetime(2026, 12, 7, 16, 37, tzinfo=NY)
    (tmp_path / "torn.parquet").write_bytes(b"PAR1 not really")
    assert newest_scrape(tmp_path / "torn.parquet") is None


def test_a_missing_file_and_a_failing_map_site_are_named():
    assert "events.parquet" in problems(newest_scrape=None)[0]
    assert "401" in problems(site_errors=["GET /api/reports was refused (401)"])[0]


def test_a_newsletter_set_aside_is_named():
    line = problems(newsletters_set_aside=['news@pantry.example, "December shifts"'])[0]
    assert "news@pantry.example" in line and "December shifts" in line


def test_the_note_is_dated_and_counts_mail_that_could_not_be_opened():
    inbox = InboxResult(read=1, made=0, no_link=0, waiting=0, error=None, unopened=2)
    text = health.note(summary(), [], added=0, gone=0, hidden_by_reports=0, reports=[], month_dollars=0.0, inbox=inbox,
                       entries=None, visitors={}, day=date(2026, 12, 8))
    assert text.startswith("# Giving map, Tuesday, December 8\n")
    assert "2 emails that couldn't be opened" in text


def day_counts(**kw):
    """One New York day of the map's counts, as /api/visitors answers it."""
    return {"visits": 0, "people": 0, "peopleNewThisMonth": 0, "opened": 0, "openers": 0, "openersNewThisMonth": 0,
            "out": 0, "listings": {}, **kw}


def visitors_note(visitors, day=date(2026, 12, 8)):
    return health.note(summary(), [], added=0, gone=0, hidden_by_reports=0, reports=[], month_dollars=0.0, inbox=None,
                       entries=None, visitors=visitors, day=day)


def test_the_note_counts_yesterdays_visitors_and_the_month_so_far():
    days = {
        "2026-11-30": day_counts(visits=9, people=9, peopleNewThisMonth=9),
        "2026-12-01": day_counts(visits=5, people=4, peopleNewThisMonth=4),
        "2026-12-07": day_counts(visits=23, people=15, peopleNewThisMonth=6, opened=14, openers=6, out=5, listings={
            "a": {"title": "Pantry shift", "opened": 6, "out": 3},
            "b": {"title": "Coat drive", "opened": 2, "out": 2},
            "c": {"title": "Quiet one", "opened": 6, "out": 0}}),
        "2026-12-08": day_counts(visits=1, people=1, peopleNewThisMonth=0),
    }
    text = visitors_note(days)
    assert "\n## Visitors\n\n" in text
    assert ("- Yesterday: 23 visits from 15 people (one per browser). 6 people opened a listing (14 opens in all), "
            "and 5 clicks went out to a listing's own page.") in text
    assert "- December so far: 10 people, 29 visits, 5 clicks out." in text
    assert "Today so far" not in text
    assert '- Clicked through most yesterday: "Pantry shift" 3, "Coat drive" 2.' in text
    assert "Quiet one" not in text


def test_the_visitor_lines_say_one_in_the_singular_and_finish_a_month_on_the_first():
    days = {"2026-12-31": day_counts(visits=1, people=1, peopleNewThisMonth=1, opened=1, openers=1, out=1,
                                     listings={"a": {"title": "Pantry shift", "opened": 1, "out": 1}})}
    text = visitors_note(days, day=date(2027, 1, 1))
    assert ("- Yesterday: 1 visit from 1 person (one per browser). 1 person opened a listing (1 open in all), "
            "and 1 click went out") in text
    assert "- All of December: 1 person, 1 visit, 1 click out." in text


def test_a_quiet_day_and_an_unread_count_each_get_one_plain_line():
    assert "- Yesterday: no visits counted." in visitors_note({})
    assert "- December so far: 0 people, 0 visits, 0 clicks out." in visitors_note({})
    unread = visitors_note(None)
    assert "- Visitor counts couldn't be read today." in unread and "Yesterday" not in unread


def test_asked_during_the_day_the_lines_add_today_so_far():
    days = {"2026-12-08": day_counts(visits=3, people=2, peopleNewThisMonth=1, opened=1, openers=1, out=1)}
    lines = health.visitor_lines(days, date(2026, 12, 8), today_so_far=True)
    assert lines[0] == "- Today so far: 3 visits from 2 people (one per browser). 1 person opened a listing (1 open in all), and 1 click went out to a listing's own page."
    assert lines[1] == "- Yesterday: no visits counted."
