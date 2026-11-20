import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from core import rules  # noqa: E402
from core.models import Event  # noqa: E402
from core.store import Store  # noqa: E402

TZ = timezone(timedelta(hours=13))
NOW = datetime(2026, 11, 19, 19, 0, tzinfo=TZ)


def ev(title, start, all_day=False, id="e1"):
    return Event(id, title, start, start + timedelta(hours=1), all_day)


def test_timed_event_gets_three_reminders():
    rs = rules.reminders_for(ev("Lecture", NOW + timedelta(hours=3)))
    assert [r.kind for r in rs] == ["heads-up", "soon", "now"]
    assert rs[1].at == NOW + timedelta(hours=3) - timedelta(minutes=15)


def test_deadline_gets_daily_countdown():
    due = datetime(2026, 11, 30, 17, 0, tzinfo=TZ)
    rs = rules.reminders_for(ev("Essay assignment due", due))
    daily = [r for r in rs if r.kind == "daily-countdown"]
    assert len(daily) == 7
    assert daily[-1].message.endswith("1 day left")
    assert daily[0].at.hour == 9


def test_deadline_word_matching_is_whole_word():
    assert rules.is_deadline(ev("Maths test", NOW))
    assert rules.is_deadline(ev("Exams week", NOW))
    assert not rules.is_deadline(ev("Latest news contest", NOW))


def test_all_day_event_reminds_evening_before():
    start = datetime(2026, 11, 21, 0, 0, tzinfo=TZ)
    (r,) = rules.reminders_for(ev("Bin day", start, all_day=True))
    assert r.at == datetime(2026, 11, 20, 20, 0, tzinfo=TZ)


def test_due_reminders_window():
    events = [ev("Lecture", NOW + timedelta(minutes=15))]
    due = rules.due_reminders(events, NOW - timedelta(minutes=1), NOW)
    assert [r.kind for r in due] == ["soon"]


def test_countdown_fraction():
    e = ev("Lecture", NOW + timedelta(minutes=30))
    assert rules.countdown_fraction(e, NOW) == 0.5
    assert rules.countdown_fraction(e, NOW - timedelta(hours=2)) == 1.0
    assert rules.countdown_fraction(e, NOW + timedelta(hours=1)) == 0.0


def test_store_roundtrip(tmp_path):
    s = Store(tmp_path / "t.db")
    s.replace_events([ev("A", NOW, id="a"), ev("B", NOW + timedelta(hours=1), id="b")])
    assert [e.title for e in s.events()] == ["A", "B"]
    s.replace_events([ev("C", NOW, id="c")])
    assert [e.title for e in s.events()] == ["C"]
    s.acknowledge("k", NOW)
    assert s.is_acknowledged("k") and not s.is_acknowledged("x")
