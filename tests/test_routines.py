import sqlite3
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from core.store import Store  # noqa: E402

NOW = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)  # a Friday


class RichTaskTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")

    def test_chore_with_departure_blocker_roundtrips(self):
        tid = self.store.add_task("Feed cats", None, NOW, estimated_minutes=3, category="Chore",
                                  departure_blocker=True, location_context="home_only", priority=1)
        t = self.store.get_task(tid)
        self.assertEqual((t.estimated_minutes, t.category, t.departure_blocker,
                          t.location_context, t.priority, t.is_anchor),
                         (3, "chore", True, "home_only", 1, False))

    def test_defaults(self):
        t = self.store.get_task(self.store.add_task("x", None, NOW))
        self.assertEqual((t.priority, t.estimated_minutes, t.category, t.location_context),
                         (2, 5, "general", "anywhere"))

    def test_bad_values_refused(self):
        for bad in ({"priority": 4}, {"estimated_minutes": -1}, {"location_context": "mars"}):
            with self.assertRaises(ValueError):
                self.store.add_task("x", None, NOW, **bad)

    def test_old_database_is_migrated(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,"
                     " due TEXT, parent_id INTEGER, done_at TEXT, created TEXT NOT NULL)")
        conn.execute("INSERT INTO tasks (title, created) VALUES ('old', ?)", (NOW.isoformat(),))
        store = Store.__new__(Store)
        store.conn = conn
        from core.store import SCHEMA
        conn.executescript(SCHEMA)
        store._migrate()
        t = store.tasks()[0]
        self.assertEqual((t.title, t.priority, t.estimated_minutes), ("old", 2, 5))


class SettingsAndRoutineTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")

    def test_walk_buffer_defaults_to_8_and_can_change(self):
        self.assertEqual(self.store.walk_buffer_minutes(), 8)
        self.store.set_setting("default_walk_buffer_minutes", "12")
        self.assertEqual(self.store.walk_buffer_minutes(), 12)
        self.store.set_setting("default_walk_buffer_minutes", "junk")
        self.assertEqual(self.store.walk_buffer_minutes(), 8)

    def test_routine_creates_its_task_once_per_day(self):
        self.store.add_routine("Feed cats", "07:30", estimated_minutes=3, departure_blocker=True,
                               location_context="home_only")
        self.assertEqual(len(self.store.generate_routine_tasks(NOW)), 1)
        self.assertEqual(self.store.generate_routine_tasks(NOW), [])
        task = self.store.tasks()[0]
        self.assertEqual((task.title, task.estimated_minutes, task.departure_blocker), ("Feed cats", 3, True))
        next_day = NOW.replace(day=21)
        self.assertEqual(len(self.store.generate_routine_tasks(next_day)), 1)

    def test_routine_waits_for_its_time(self):
        self.store.add_routine("Evening meds", "20:00")
        self.assertEqual(self.store.generate_routine_tasks(NOW), [])
        self.assertEqual(len(self.store.generate_routine_tasks(NOW.replace(hour=20, minute=1))), 1)

    def test_weekday_routines_skip_other_days(self):
        self.store.add_routine("Uni bag", "07:00", weekdays="0,1,2,3,4")
        saturday = NOW.replace(day=21)
        self.assertEqual(self.store.generate_routine_tasks(saturday), [])
        self.assertEqual(len(self.store.generate_routine_tasks(NOW)), 1)

    def test_bad_routine_input_refused(self):
        with self.assertRaises(ValueError):
            self.store.add_routine("x", "25:99")
        with self.assertRaises(ValueError):
            self.store.add_routine("x", "07:00", weekdays="9")


if __name__ == "__main__":
    unittest.main()
