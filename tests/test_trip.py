import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import smart, trip  # noqa: E402
from core.store import Store  # noqa: E402
from test_gtfs import FRI, build  # noqa: E402  (the same small made-up timetable)


class TripTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tt = build(self.tmp.name)[0]
        self.store = Store(":memory:")
        self.store.set_setting("home_stop", "A")
        self.store.set_destination("wintec", "B", 10)  # get off at Wintec stop B, 10 minute walk

    def tearDown(self):
        self.tmp.cleanup()

    def test_catches_the_bus_that_gets_you_there_in_time_including_the_walk(self):
        # arrive 08:30 at the door -> be at stop B by 08:20 -> t2 reaches B at 08:10, t3 at 08:40 (too late)
        t = trip.plan_to_destination(self.store, "wintec", FRI(8, 30), FRI(7, 0), self.tt)
        self.assertEqual((t.journey.route, t.journey.leaves, t.stop_arrives, t.destination_at),
                         ("26", FRI(8, 0), FRI(8, 10), FRI(8, 20)))

    def test_none_when_unconfigured_or_no_bus(self):
        self.assertIsNone(trip.plan_to_destination(self.store, "nowhere", FRI(9), FRI(7), self.tt))
        self.assertIsNone(trip.plan_to_destination(self.store, "wintec", FRI(7, 30), FRI(7), self.tt))
        self.store.set_setting("home_stop", "")
        self.assertIsNone(trip.plan_to_destination(self.store, "wintec", FRI(9), FRI(7), self.tt))

    def test_typed_wintec_anchor_becomes_the_bus_departure(self):
        r = smart.capture(self.store, "@wintec 8:30", FRI(7, 0), timetable=self.tt)
        task = self.store.get_task(r.task_id)
        # bus leaves 08:00; 5 minute cushion by default means be at the stop by 07:55
        self.assertEqual((task.title, task.is_anchor, task.due), ("Bus 26 to Wintec (08:00)", True, FRI(7, 55)))
        self.assertIn("be at your stop by 07:55", r.summary)

    def test_stop_cushion_is_a_setting(self):
        self.store.set_setting("bus_stop_cushion_minutes", "10")
        r = smart.capture(self.store, "@wintec 8:30", FRI(7, 0), timetable=self.tt)
        self.assertEqual(self.store.get_task(r.task_id).due, FRI(7, 50))
        self.store.set_setting("bus_stop_cushion_minutes", "0")
        r = smart.capture(self.store, "@wintec 8:30", FRI(7, 0), timetable=self.tt)
        self.assertEqual(self.store.get_task(r.task_id).due, FRI(8, 0))

    def test_typed_anchor_with_no_bus_keeps_the_time_and_says_so(self):
        r = smart.capture(self.store, "@wintec 7:30", FRI(7, 0), timetable=self.tt)
        task = self.store.get_task(r.task_id)
        self.assertEqual((task.title, task.due, task.is_anchor), ("Wintec", FRI(7, 30), True))
        self.assertIn("no direct bus", r.summary)

    def test_other_anchor_words_are_untouched(self):
        r = smart.capture(self.store, "@bus 8:30", FRI(7, 0), timetable=self.tt)
        task = self.store.get_task(r.task_id)
        self.assertEqual((task.title, task.due), ("Bus", FRI(8, 30)))

    def test_runway_counts_back_from_the_bus(self):
        from core import runway
        smart.capture(self.store, "@wintec 8:30", FRI(7, 0), timetable=self.tt)
        self.store.add_task("Pack bag", None, FRI(7, 0), estimated_minutes=10, departure_blocker=True)
        rw = runway.compute(self.store.tasks(), [], FRI(7, 0), self.store.walk_buffer_minutes())
        self.assertEqual((rw.door, rw.cutoff), (FRI(7, 47), FRI(7, 37)))  # bus 08:00 - 5 cushion - 8 walk, then 10 prep


if __name__ == "__main__":
    unittest.main()
