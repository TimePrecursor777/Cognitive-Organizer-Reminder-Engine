import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from core.parser import parse_capture  # noqa: E402

NOW = datetime(2026, 11, 20, 15, 0, tzinfo=timezone.utc)


class ParserTests(unittest.TestCase):
    def test_spec_example(self):
        c = parse_capture("Feed cats ~3m !leave #chore", NOW)
        self.assertEqual(c.title, "Feed cats")
        self.assertEqual(c.fields, {"estimated_minutes": 3, "departure_blocker": True,
                                    "location_context": "home_only", "category": "chore"})
        self.assertIsNone(c.due)

    def test_hours_and_door_alias(self):
        c = parse_capture("Pack bag !door ~1h", NOW)
        self.assertEqual((c.fields["estimated_minutes"], c.fields["departure_blocker"]), (60, True))
        self.assertEqual(parse_capture("Study ~1h30m", NOW).fields["estimated_minutes"], 90)

    def test_anchor_later_today(self):
        c = parse_capture("@bus 17:30", NOW)
        self.assertEqual((c.title, c.due.hour, c.due.minute, c.due.day), ("Bus", 17, 30, 20))
        self.assertTrue(c.fields["is_anchor"])
        self.assertEqual(c.fields["estimated_minutes"], 0)

    def test_anchor_already_passed_means_tomorrow(self):
        self.assertEqual(parse_capture("@event 9:00", NOW).due.day, 21)

    def test_anchor_with_title_and_pm(self):
        c = parse_capture("Dentist @appt 4pm", NOW)
        self.assertEqual((c.title, c.due.hour), ("Dentist", 16))

    def test_category_aliases(self):
        self.assertEqual(parse_capture("Fix bug #code", NOW).fields["category"], "coding")
        self.assertEqual(parse_capture("Solder #hw", NOW).fields["category"], "hardware")
        self.assertEqual(parse_capture("Essay #uni", NOW).fields["category"], "uni")

    def test_relative_time(self):
        c = parse_capture("Call bank in 20m", NOW)
        self.assertEqual((c.title, c.due), ("Call bank", NOW.replace(minute=20, hour=15) + (NOW.replace(hour=15) - NOW.replace(hour=15)) if False else datetime(2026, 11, 20, 15, 20, tzinfo=timezone.utc)))
        self.assertEqual(parse_capture("Tea in 2h", NOW).due.hour, 17)
        self.assertEqual(parse_capture("Tea in 1h 30m", NOW).due, datetime(2026, 11, 20, 16, 30, tzinfo=timezone.utc))

    def test_tomorrow_with_time(self):
        c = parse_capture("Read ch4 tomorrow 9am #uni", NOW)
        self.assertEqual((c.title, c.due.day, c.due.hour), ("Read ch4", 21, 9))
        self.assertEqual(parse_capture("Water plants today", NOW).due.hour, 17)

    def test_plain_title_untouched(self):
        c = parse_capture("Buy milk", NOW)
        self.assertEqual((c.title, c.fields, c.due), ("Buy milk", {}, None))

    def test_words_that_look_like_tags_stay_in_title(self):
        self.assertEqual(parse_capture("Meet in town", NOW).title, "Meet in town")
        self.assertEqual(parse_capture("Email a#b", NOW).title, "Email a#b")

    def test_errors(self):
        for bad in ("", "   ", "~5m", "@bus 25:00", "Do it tomorrow 13pm"):
            with self.assertRaises(ValueError, msg=bad):
                parse_capture(bad, NOW)


if __name__ == "__main__":
    unittest.main()
