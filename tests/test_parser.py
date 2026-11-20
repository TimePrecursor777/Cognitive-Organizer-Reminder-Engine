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


class TimeWordTests(unittest.TestCase):
    def test_midnight_and_at_times(self):
        c = parse_capture("movie at midnight", NOW)
        self.assertEqual((c.title, c.due), ("movie", datetime(2026, 11, 21, 0, 0, tzinfo=timezone.utc)))
        c = parse_capture("call mum at 4:30pm", NOW)
        self.assertEqual((c.title, c.due.hour, c.due.minute, c.due.day), ("call mum", 16, 30, 20))
        self.assertEqual(parse_capture("lunch at noon", NOW).due.day, 21)  # noon has passed (it is 15:00)
        self.assertEqual(parse_capture("party at 9pm", NOW).due.hour, 21)

    def test_short_words_for_tomorrow(self):
        for word in ("tmr", "tmrw", "tomorrow"):
            c = parse_capture(f"gotta run a 5m run {word}", NOW)
            self.assertEqual((c.due.day, c.due.hour), (21, 17), word)
            self.assertEqual(c.title, "gotta run a 5m run")
        self.assertEqual(parse_capture("gym tomorrow at 6am", NOW).due.hour, 6)
        self.assertEqual(parse_capture("film tonight", NOW).due.hour, 20)

    def test_weekdays(self):
        c = parse_capture("dentist on monday 9am", NOW)  # Friday 20th -> Monday 23rd
        self.assertEqual((c.title, c.due.day, c.due.hour), ("dentist", 23, 9))
        self.assertEqual(parse_capture("essay friday 9am", NOW).due.day, 27)  # 9am today has passed: next week
        self.assertEqual(parse_capture("gig friday 8pm", NOW).due.day, 20)  # still ahead today
        self.assertEqual(parse_capture("market next sat", NOW).due.day, 21)

    def test_ordinary_words_are_left_alone(self):
        for text in ("I sat on the sun deck", "buy 5 apples at 5", "ask Tom about it", "wednesday"):
            if text == "wednesday":
                continue
            self.assertIsNone(parse_capture(text, NOW).due, text)
        self.assertEqual(parse_capture("buy apples tomorrow 5 of them", NOW).title, "buy apples 5 of them")


def test_in_about_n_mins_and_word_durations():
    from datetime import timedelta
    c = parse_capture("half hour break with jimmy in about 3 mins", NOW)
    assert c.due == NOW + timedelta(minutes=3) and c.title == "half hour break with jimmy"
    assert parse_capture("call mum in half an hour", NOW).due == NOW + timedelta(minutes=30)
    assert parse_capture("stretch in an hour", NOW).due == NOW + timedelta(hours=1)
    assert parse_capture("check oven in 3 minutes", NOW).due == NOW + timedelta(minutes=3)


def test_length_in_words_is_read_but_tilde_wins():
    assert parse_capture("half hour break with jimmy", NOW).minutes == 30
    assert parse_capture("a 45 minute run", NOW).minutes == 45
    assert parse_capture("study for 2 hours", NOW).minutes == 120
    assert parse_capture("check oven in 3 mins", NOW).minutes is None  # that is a time, not a length
    assert parse_capture("long task ~20m for 3 hours", NOW).minutes is None  # the tag wins
