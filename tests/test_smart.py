import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from core import ai, runway, smart  # noqa: E402
from core.models import Event  # noqa: E402
from core.store import Store  # noqa: E402

NOW = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
SENTENCE = "I have to deliver metal before my 4pm appointment"
METAL = {"title": "Deliver the metal", "minutes": 10, "place": "workshop", "event": 1,
         "before_event": True, "category": "chore", "priority": 1}


class FakeClient:
    def __init__(self, reply, available=True):
        self.reply, self._available, self.calls = reply, available, []

    def available(self):
        return self._available

    def chat(self, system, user):
        self.calls.append(user)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply if isinstance(self.reply, str) else json.dumps(self.reply)


def store_with_meeting():
    s = Store(":memory:")
    s.replace_events([Event("e1", "Meeting with Josh at Wintec", NOW.replace(hour=16), NOW.replace(hour=17))])
    return s


class SmartCaptureTests(unittest.TestCase):
    def test_model_sees_the_calendar_and_known_places(self):
        s = store_with_meeting()
        s.set_place("workshop", 15)
        client = FakeClient(METAL)
        smart.capture(s, SENTENCE, NOW, client=client)
        self.assertIn("1. Meeting with Josh at Wintec (Friday 16:00)", client.calls[0])
        self.assertIn("workshop", client.calls[0])
        self.assertIn(SENTENCE, client.calls[0])

    def test_asks_for_unknown_place_and_saves_nothing_yet(self):
        s = store_with_meeting()
        r = smart.capture(s, SENTENCE, NOW, client=FakeClient(METAL))
        self.assertEqual(r.needs[0]["place"], "workshop")
        self.assertIn("minutes", r.needs[0]["question"])
        self.assertEqual(s.tasks(), [])

    def test_maps_fills_in_the_trip_instead_of_asking(self):
        from core import maps
        s = store_with_meeting()
        for k, v in ((maps.KEY, "K"), (maps.HOME, "1 Example St")):
            s.set_setting(k, v)
        orig = maps._post
        maps._post = lambda body, key, timeout=10.0: {"routes": [{"duration": "900s"}]}
        try:
            r = smart.capture(s, SENTENCE, NOW, client=FakeClient(METAL))
        finally:
            maps._post = orig
        self.assertEqual(r.needs, [])
        self.assertEqual(s.place_minutes("workshop"), 15)

    def test_maps_failure_falls_back_to_asking(self):
        from core import maps
        s = store_with_meeting()
        for k, v in ((maps.KEY, "K"), (maps.HOME, "1 Example St")):
            s.set_setting(k, v)

        def boom(body, key, timeout=10.0):
            raise maps.MapsError("offline")
        orig, maps._post = maps._post, boom
        try:
            r = smart.capture(s, SENTENCE, NOW, client=FakeClient(METAL))
        finally:
            maps._post = orig
        self.assertEqual(r.needs[0]["place"], "workshop")

    def test_answer_is_remembered_and_runway_counts_back(self):
        s = store_with_meeting()
        r = smart.capture(s, SENTENCE, NOW, {"workshop": 15}, client=FakeClient(METAL))
        self.assertEqual(r.needs, [])
        self.assertEqual(s.place_minutes("workshop"), 15)
        task = next(t for t in s.tasks() if t.title == "Deliver the metal")
        # 10 minutes there + 15 each way
        self.assertEqual((task.estimated_minutes, task.departure_blocker, task.priority), (40, True, 1))
        self.assertEqual(task.due, NOW.replace(hour=15, minute=52))  # event minus 8 min walk buffer
        self.assertEqual(task.location_context, "on_the_go")
        rw = runway.compute(s.tasks(), s.events(), NOW, s.walk_buffer_minutes())
        self.assertEqual(rw.anchor.title, "Meeting with Josh at Wintec")
        self.assertEqual(rw.prep_minutes, 40)
        self.assertEqual(rw.cutoff, NOW.replace(hour=15, minute=12))  # leave 40 min earlier than the door
        # asking again with the same event does not create a second anchor
        smart.capture(s, SENTENCE, NOW, client=FakeClient(METAL))
        self.assertEqual(len([t for t in s.tasks() if t.is_anchor]), 1)

    def test_no_place_needs_no_question(self):
        s = store_with_meeting()
        r = smart.capture(s, "email Josh", NOW, client=FakeClient(
            {"title": "Email Josh", "minutes": 5, "place": None, "event": None, "category": "general"}))
        self.assertEqual((r.needs, s.tasks()[0].estimated_minutes), ([], 5))

    def test_tags_skip_the_model(self):
        s = Store(":memory:")
        client = FakeClient(METAL)
        smart.capture(s, "Feed cats ~3m !leave", NOW, client=client)
        self.assertEqual(client.calls, [])
        self.assertEqual(s.tasks()[0].estimated_minutes, 3)

    def test_falls_back_to_plain_task_when_model_unavailable_or_bad(self):
        for client in (FakeClient(METAL, available=False), FakeClient(ai.AIUnavailable("down")),
                       FakeClient("not json"), FakeClient({"minutes": 3})):
            s = store_with_meeting()
            r = smart.capture(s, SENTENCE, NOW, client=client)
            self.assertEqual((r.needs, s.tasks()[0].title), ([], SENTENCE))

    def test_ai_can_be_switched_off(self):
        s = store_with_meeting()
        s.set_setting("ai_enabled", "0")
        client = FakeClient(METAL)
        smart.capture(s, SENTENCE, NOW, client=client)
        self.assertEqual(client.calls, [])

    def test_model_output_is_validated(self):
        s = store_with_meeting()
        wild = dict(METAL, event=7, minutes=99999, priority=9, category="x y!", place=None)
        u = ai.understand(SENTENCE, NOW, s.events(), {}, FakeClient(wild))
        self.assertEqual((u.event_index, u.before_event, u.minutes, u.priority, u.category),
                         (None, False, 480, 3, "general"))


if __name__ == "__main__":
    unittest.main()


class TimeWordsWithAITests(unittest.TestCase):
    def test_time_words_are_read_by_code_and_the_model_sees_only_the_rest(self):
        s = Store(":memory:")
        client = FakeClient({"title": "Go for a 5-minute run", "minutes": 5, "place": None, "event": None,
                             "category": "general", "priority": 2})
        smart.capture(s, "gotta run a 5m run tmr", NOW, client=client)
        self.assertIn('Sentence: "gotta run a 5m run"', client.calls[0])
        t = s.tasks()[0]
        self.assertEqual((t.title, t.due), ("Go for a 5-minute run", NOW.replace(day=21, hour=17)))

    def test_at_midnight_gets_a_date_even_with_the_model(self):
        s = Store(":memory:")
        smart.capture(s, "movie at midnight", NOW, client=FakeClient(
            {"title": "Watch the movie", "minutes": 120, "place": None, "event": None}))
        self.assertEqual(s.tasks()[0].due, datetime(2026, 11, 21, 0, 0, tzinfo=timezone.utc))


class LengthTests(unittest.TestCase):
    def test_written_length_wins_and_guess_is_rounded(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            s = Store(Path(d) / "t.db")
            odd = {"title": "Break with Jimmy", "minutes": 39, "place": None, "event": None,
                   "before_event": False, "category": "general", "priority": 2}
            r = smart.capture(s, "half hour break with jimmy", NOW, client=FakeClient(odd))
            self.assertEqual(s.get_task(r.task_id).estimated_minutes, 30)
            r = smart.capture(s, "tidy my desk sometime", NOW, client=FakeClient(odd))
            self.assertEqual(s.get_task(r.task_id).estimated_minutes, 45)  # 39 rounds to 45


class AskLengthTests(unittest.TestCase):
    def test_asks_how_long_instead_of_guessing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            s = Store(Path(d) / "t.db")
            odd = {"title": "Make pie", "minutes": 84, "place": None, "event": None,
                   "before_event": False, "category": "general", "priority": 2}
            r = smart.capture(s, "make pie in 2 min", NOW, client=FakeClient(odd), ask_length=True)
            self.assertEqual(r.needs[0]["place"], smart.LENGTH_KEY)
            self.assertEqual(s.tasks(), [])  # nothing saved until answered
            r = smart.capture(s, "make pie in 2 min", NOW, {smart.LENGTH_KEY: "1h"}, client=FakeClient(odd), ask_length=True)
            self.assertEqual(s.get_task(r.task_id).estimated_minutes, 60)
            r = smart.capture(s, "wash car", NOW, {smart.LENGTH_KEY: "skip"}, client=FakeClient(odd), ask_length=True)
            self.assertEqual(s.get_task(r.task_id).estimated_minutes, 5)
            r = smart.capture(s, "half hour nap", NOW, client=FakeClient(odd), ask_length=True)  # said in the sentence
            self.assertEqual(s.get_task(r.task_id).estimated_minutes, 30)

    def test_length_answers(self):
        self.assertEqual([smart.parse_length_answer(x) for x in ("30", "45m", "1h", "half hour", "skip", "")], [30, 45, 60, 30, 5, 5])
        with self.assertRaises(ValueError):
            smart.parse_length_answer("soon")


def test_qwen3_is_asked_not_to_think_and_others_are_left_alone():
    from core import ai
    sent = []
    for model in ("qwen3:8b", "qwen2.5:3b"):
        client = ai.OllamaClient(model=model)
        client._request = lambda path, payload, timeout: sent.append(payload) or {"message": {"content": "{}"}}
        client.chat("system", "user")
    assert sent[0]["think"] is False and "think" not in sent[1]
    assert sent[0]["keep_alive"] == "30m"


class UsualLengthTests(unittest.TestCase):
    def _store(self, d):
        return Store(Path(d) / "t.db")

    def test_written_length_and_countdown_need_no_question(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            s = self._store(d)
            r = smart.capture(s, "Going for bike ride in 5m for 1h", NOW, ask_length=True)
            self.assertEqual(r.needs, [])
            t = s.get_task(r.task_id)
            self.assertEqual((t.title, t.estimated_minutes, t.due), ("Going for bike ride", 60, NOW + timedelta(minutes=5)))
            self.assertNotIn("guessed", r.summary)

    def test_common_activities_get_a_usual_length_instead_of_a_question(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            s = self._store(d)
            r = smart.capture(s, "going for a bike ride in 5m", NOW, ask_length=True)
            self.assertEqual(r.needs, [])
            self.assertEqual(s.get_task(r.task_id).estimated_minutes, 60)
            self.assertIn("guessed 60m", r.summary)
            r = smart.capture(s, "feed the dog", NOW, ask_length=True)
            self.assertEqual(s.get_task(r.task_id).estimated_minutes, 5)

    def test_an_answer_is_remembered_for_next_time(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            s = self._store(d)
            r = smart.capture(s, "make pie", NOW, ask_length=True)
            self.assertEqual(r.needs[0]["place"], smart.LENGTH_KEY)
            smart.capture(s, "make pie", NOW, {smart.LENGTH_KEY: "1h30"}, ask_length=True)
            r = smart.capture(s, "gonna make pie tmr", NOW, ask_length=True)  # same activity, no question
            self.assertEqual(r.needs, [])
            self.assertEqual(s.get_task(r.task_id).estimated_minutes, 90)
            smart.capture(s, "make a cake", NOW, {smart.LENGTH_KEY: "skip"}, ask_length=True)
            self.assertEqual(smart.capture(s, "make a cake", NOW, ask_length=True).needs[0]["place"], smart.LENGTH_KEY)

    def test_activity_key(self):
        self.assertEqual(smart.activity_key("Going for a bike ride"), "bike ride")
        self.assertEqual(smart.activity_key("gonna make pie"), "make pie")
