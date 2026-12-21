"""Capture a task from natural language.

    "I have to deliver metal before my 4pm appointment"

1. If the line uses tags (`~3m`, `!leave`, `@bus 14:30` ...), the plain parser handles it.
2. Otherwise the local model works out the task, the event and the place.
3. Code does the maths: trip time comes from places you've told CORE about (it asks once),
   the errand's length is the round trip plus the time there, and the event becomes the
   departure the Departure Runway counts back from.
4. If the model isn't running, the line is simply saved as a plain task.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import ai, maps, tasks
from .parser import parse_capture
from .store import Store


@dataclass
class Result:
    task_id: int | None = None
    summary: str = ""
    needs: list[dict] = field(default_factory=list)  # questions to answer before anything is saved
    used_ai: bool = False


def _upcoming_events(store: Store, now: datetime, hours: int = 48) -> list:
    horizon = now + timedelta(hours=hours)
    return [e for e in store.events() if not e.all_day and now < e.start <= horizon][:15]


def _summary(title: str, minutes: int, blocker: bool, due: datetime | None, note: str = "") -> str:
    bits = [f"{minutes}m"]
    if blocker:
        bits.append("finish before leaving")
    if due:
        bits.append(f"due {due.astimezone():%a %H:%M}")
    return f"{title} ({', '.join(bits)}){note}"


def _bus_anchor(store: Store, c, now: datetime, timetable) -> Result | None:
    """`@wintec 9am`: replace the typed time with the bus you must catch to be there by then."""
    from . import trip
    if not (c.fields.get("is_anchor") and c.anchor_word and c.due):
        return None
    if store.get_destination(c.anchor_word) is None:
        return None
    t = trip.plan_to_destination(store, c.anchor_word, c.due, now, timetable)
    where = c.anchor_word.capitalize()
    if t is None:
        # keep the typed time as the departure and say why we couldn't find a bus
        task_id = store.add_task(c.title, c.due, now, estimated_minutes=0, is_anchor=True)
        return Result(task_id, f"{c.title} at {c.due.astimezone():%H:%M} (no direct bus found in time, "
                               "so the time you typed is used; is the timetable loaded and your home stop set?)")
    j = t.journey
    cushion = timedelta(minutes=store.bus_cushion_minutes())
    at_stop = j.leaves - cushion  # you want to be standing at the stop by now, so you don't miss it
    title = f"Bus {j.route} to {where} ({j.leaves:%H:%M})"
    task_id = store.add_task(title, at_stop, now, estimated_minutes=0, is_anchor=True)
    return Result(task_id, f"{title}: be at your stop by {at_stop:%H:%M}, bus leaves {j.leaves:%H:%M}, "
                           f"gets off {j.arrives:%H:%M}, at {where} {t.destination_at:%H:%M} "
                           f"(you asked for {c.due.astimezone():%H:%M}; scheduled times)")


def _save_rule(store: Store, text: str, now: datetime, timetable=None, minutes: int | None = None) -> Result:
    c = parse_capture(text, now)
    if minutes and not c.minutes:
        c.minutes = minutes
    bus = _bus_anchor(store, c, now, timetable)
    if bus:
        return bus
    if c.minutes and "estimated_minutes" not in c.fields:
        c.fields["estimated_minutes"] = c.minutes  # "half hour break" means 30 minutes
    task_id = store.add_task(c.title, c.due, now, **c.fields)
    note = ""
    if c.split:
        steps = tasks.suggest_steps(c.title, c.due, now) if c.due else []
        for step_title, step_due in steps:
            store.add_task(step_title, step_due, now, parent_id=task_id)
        note = (f" · split into {len(steps)} steps" if steps
                else " · not split: it needs a due date at least 3 days away")
    result = Result(task_id, _summary(c.title, c.fields.get("estimated_minutes", 5),
                                      c.fields.get("departure_blocker", False), c.due))
    result.summary += note
    return result


def get_client(store: Store):
    return ai.OllamaClient(model=store.get_setting("ai_model") or ai.DEFAULT_MODEL,
                           keep_alive=store.get_setting("ai_keep_alive") or ai.DEFAULT_KEEP_ALIVE)


def warm_up(store: Store) -> None:
    """Start loading the model in the background (called when you click the capture box)."""
    import threading
    if store.get_setting("ai_enabled") != "1":
        return
    client = get_client(store)
    threading.Thread(target=client.warm, daemon=True).start()


LENGTH_KEY = "__length__"  # the answer to "how long will it take?" travels with the place answers


def parse_length_answer(text: str) -> int:
    """"30", "45m", "1h", "half hour", "an hour" -> minutes. "skip" or blank means the default of 5."""
    t = " ".join(str(text).lower().split())
    if t in ("", "skip", "dunno", "idk", "?"):
        return 5
    if t in ("half hour", "half an hour"):
        return 30
    if t in ("an hour", "hour"):
        return 60
    m = re.fullmatch(r"(\d+)\s*(h|hr|hrs|hours?|m|mins?|minutes?)?", t)
    if not m:
        raise ValueError("Answer with a length like 30, 45m or 1h (or type skip).")
    n = int(m[1]) * (60 if (m[2] or "").startswith("h") else 1)
    return min(max(n, 1), 480)


def capture(store: Store, text: str, now: datetime, answers: dict | None = None, client=None,
            timetable=None, ask_length: bool = False) -> Result:
    """Save `text` as a task. `answers` maps a place name to its one-way trip minutes, and LENGTH_KEY to how
    long the task takes. With ask_length, a sentence that doesn't say how long it takes gets a question
    instead of a guess."""
    text = text.strip()
    rule = parse_capture(text, now)  # raises a friendly ValueError for empty input
    if rule.fields or rule.split:  # they used tags (~3m, !leave, @bus ...): no model needed
        return _save_rule(store, text, now, timetable)
    answers = dict(answers or {})
    length = rule.minutes
    if length is None and LENGTH_KEY in answers:
        length = parse_length_answer(answers[LENGTH_KEY])
    if length is None and ask_length:
        return Result(needs=[{"place": LENGTH_KEY,
                              "question": f'How long will "{rule.title}" take? (like 30, 45m or 1h, or skip)'}])
    if store.get_setting("ai_enabled") != "1":
        return _save_rule(store, text, now, minutes=length)
    client = client or get_client(store)
    if not getattr(client, "available", lambda: True)():
        return _save_rule(store, text, now, minutes=length)

    events = _upcoming_events(store, now)
    try:
        # Time words ("tmr", "at midnight", "friday 9am") were already read by code and cut
        # out of rule.title, so the model only has to understand the rest.
        u = ai.understand(rule.title, now, events, store.places(), client)
    except ai.AIUnavailable:
        return _save_rule(store, text, now, minutes=length)

    for place, minutes in answers.items():
        if place != LENGTH_KEY:
            store.set_place(place, int(minutes))
    trip = store.place_minutes(u.place) if u.place else None
    if u.place and trip is None:
        try:  # ask Google Maps when a key is set; otherwise (or if it fails) ask the person
            trip = maps.trip_minutes(store, u.place)
        except maps.MapsError:
            trip = None
        if trip is not None:
            store.set_place(u.place, trip)
    if u.place and trip is None:
        return Result(needs=[{"place": u.place,
                              "question": f"How many minutes is it from home to {u.place}? (one way)"}],
                      used_ai=True)

    event = events[u.event_index - 1] if u.event_index else None
    # A length the person wrote ("half hour break") wins. Otherwise the model's guess is rounded to a
    # sensible size, because small models give odd numbers like 39.
    base = length or _tidy_minutes(u.minutes)
    minutes = base + (2 * trip if trip else 0)  # there and back
    due = rule.due
    if event and u.before_event:  # "before my 4pm appointment": due when you have to leave
        due = event.start - timedelta(minutes=store.walk_buffer_minutes())
    blocker = bool(event and u.before_event)
    task_id = store.add_task(u.title, due, now, priority=u.priority, estimated_minutes=minutes,
                             category=u.category, departure_blocker=blocker,
                             location_context="on_the_go" if u.place else "anywhere")
    note = ""
    if event:
        note = f" for {event.title} at {event.start.astimezone():%H:%M}"
        _ensure_anchor(store, event, now)
    return Result(task_id, _summary(u.title, minutes, blocker, due, note), used_ai=True)


def _tidy_minutes(minutes: int) -> int:
    """Round a guessed length to the nearest of a few ordinary sizes."""
    sizes = (5, 10, 15, 20, 30, 45, 60, 90, 120, 180)
    return min(sizes, key=lambda s: abs(s - minutes))


def _ensure_anchor(store: Store, event, now: datetime) -> None:
    """Make the calendar event a departure the runway counts back from (once)."""
    already = any(t.is_anchor and t.title == event.title and t.due == event.start
                  for t in store.tasks())
    if not already:
        store.add_task(event.title, event.start, now, estimated_minutes=0, is_anchor=True)
