import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from core import schedule  # noqa: E402
from core.models import Event  # noqa: E402

TZ = timezone(timedelta(hours=13))
T0 = datetime(2026, 11, 23, 9, 0, tzinfo=TZ)


def ev(title, start_min, length_min=60, all_day=False):
    s = T0 + timedelta(minutes=start_min)
    return Event(title, title, s, s + timedelta(minutes=length_min), all_day)


def kinds(events, **kw):
    return [(i.kind, i.first.title, i.second.title) for i in schedule.find_issues(events, **kw)]


def test_no_issues_when_well_spaced():
    assert kinds([ev("A", 0), ev("B", 120)]) == []


def test_overlap_detected_with_amount():
    (issue,) = schedule.find_issues([ev("A", 0), ev("B", 30)])
    assert issue.kind == "overlap" and issue.amount == timedelta(minutes=30)


def test_event_inside_another_overlaps_by_its_length():
    (issue,) = schedule.find_issues([ev("Long", 0, 180), ev("Short", 30, 30)])
    assert issue.kind == "overlap" and issue.amount == timedelta(minutes=30)


def test_tight_gap_detected():
    (issue,) = schedule.find_issues([ev("A", 0), ev("B", 70)])  # 10 min gap
    assert issue.kind == "tight" and issue.amount == timedelta(minutes=10)


def test_gap_exactly_at_minimum_is_fine():
    assert kinds([ev("A", 0), ev("B", 75)]) == []  # exactly 15 min


def test_back_to_back_is_tight_not_overlap():
    assert kinds([ev("A", 0), ev("B", 60)]) == [("tight", "A", "B")]


def test_long_event_overlaps_several_later_ones():
    got = kinds([ev("Long", 0, 300), ev("B", 60), ev("C", 120)])
    assert ("overlap", "Long", "B") in got and ("overlap", "Long", "C") in got


def test_all_day_events_ignored():
    assert kinds([ev("Holiday", 0, 1440, all_day=True), ev("A", 60)]) == []


def test_custom_gap():
    assert kinds([ev("A", 0), ev("B", 90)], min_gap=timedelta(minutes=45)) == [("tight", "A", "B")]


def test_past_events_excluded_by_issues_since():
    events = [ev("A", 0), ev("B", 30)]
    assert schedule.issues_since(events, T0 + timedelta(hours=5)) == []
    assert len(schedule.issues_since(events, T0)) == 1


def test_describe_mentions_both_titles():
    (issue,) = schedule.find_issues([ev("Lecture", 0), ev("Gym", 30)])
    text = schedule.describe(issue)
    assert "OVERLAP" in text and "Lecture" in text and "Gym" in text
