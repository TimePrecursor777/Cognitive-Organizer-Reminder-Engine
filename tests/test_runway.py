import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from core import runway  # noqa: E402
from core.models import Event, Task  # noqa: E402

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)


def at(h, m=0):
    return NOW.replace(hour=h, minute=m)


def task(id, title, minutes=5, **kw):
    base = dict(id=id, title=title, due=None, parent_id=None, done=False, created=NOW,
                estimated_minutes=minutes)
    base.update(kw)
    return Task(**base)


BUS = task(1, "Bus", 0, due=at(14, 30), is_anchor=True)  # door at 14:22 with an 8 min buffer


class RunwayTests(unittest.TestCase):
    def test_no_anchor_is_focus_mode_with_priority_order(self):
        r = runway.compute([task(1, "low", priority=3), task(2, "high", priority=1)], [], NOW)
        self.assertEqual((r.mode, r.label, r.top.title), ("none", "FOCUS", "high"))

    def test_normal_mode_formulas(self):
        # door 14:22, prep 3+10 = 13 -> cutoff 14:09, now 12:00 -> 129 minutes of runway
        tasks = [BUS, task(2, "cats", 3, departure_blocker=True), task(3, "bag", 10, departure_blocker=True)]
        r = runway.compute(tasks, [], NOW)
        self.assertEqual((r.mode, r.door, r.cutoff, r.prep_minutes, r.runway_minutes),
                         ("normal", at(14, 22), at(14, 9), 13, 129))
        self.assertEqual(r.label, "RUNWAY: 129m left")

    def test_runway_fit_hides_tasks_too_long_for_the_time_left(self):
        now = at(14, 0)  # cutoff 14:09 -> 9 minutes left
        tasks = [BUS, task(1, "prep", 13, departure_blocker=True), task(2, "deep work", 30, priority=1),
                 task(3, "quick", 5), task(4, "too long", 12)]
        r = runway.compute(tasks, [], now)
        self.assertEqual(r.runway_minutes, 9)
        self.assertEqual([t.title for t in r.queue], ["quick"])

    def test_departure_mode_shows_only_blockers_shortest_first(self):
        tasks = [BUS, task(2, "bag", 10, departure_blocker=True), task(3, "cats", 3, departure_blocker=True),
                 task(4, "essay", 5, priority=1)]
        r = runway.compute(tasks, [], at(14, 10))
        self.assertEqual((r.mode, r.label), ("departure", "DEPARTURE MODE"))
        self.assertEqual([t.title for t in r.queue], ["cats", "bag"])
        self.assertEqual(r.deficit_minutes, 1)  # 13 prep, only 12 to the door
        self.assertEqual(r.warning, "⚠ 1m of prep left | Door in 12m")

    def test_no_deficit_when_prep_still_fits(self):
        r = runway.compute([BUS, task(2, "cats", 3, departure_blocker=True)], [], at(14, 19))
        self.assertEqual((r.mode, r.deficit_minutes, r.warning), ("departure", 0, None))

    def test_done_blockers_do_not_count(self):
        r = runway.compute([BUS, task(2, "cats", 3, departure_blocker=True, done=True)], [], NOW)
        self.assertEqual(r.prep_minutes, 0)

    def test_walk_buffer_setting_moves_the_door(self):
        self.assertEqual(runway.compute([BUS], [], NOW, 15).door, at(14, 15))

    def test_calendar_event_with_tag_is_an_anchor(self):
        ev = Event("e1", "Lecture @bus", at(16), at(17))
        r = runway.compute([], [ev], NOW)
        self.assertEqual((r.anchor.title, r.anchor.source, r.door), ("Lecture", "event", at(15, 52)))
        self.assertIsNone(runway.find_anchor([], [Event("e2", "Lecture", at(16), at(17))], NOW))

    def test_nearest_future_anchor_wins_and_past_ones_are_ignored(self):
        past = task(5, "old bus", 0, due=at(11), is_anchor=True)
        later = task(6, "later bus", 0, due=at(18), is_anchor=True)
        self.assertEqual(runway.find_anchor([past, later, BUS], [], NOW).title, "Bus")
        self.assertEqual(runway.find_anchor([past], [], NOW), None)


if __name__ == "__main__":
    unittest.main()
