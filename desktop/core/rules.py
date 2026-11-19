"""The "smart program": simple rules that turn events into reminders.

Rules:
- Timed events (lectures, meetings): remind 60 min, 15 min and right at the start.
- Deadlines (title mentions due/assignment/exam/test/submit/deadline): remind once a
  day at 9 AM for the 7 days before, plus 2 hours before if it has a time.
- Other all-day events: one reminder at 8 PM the evening before.

Change the numbers below to tune it. Later, step 4 can let a local LLM adjust these.
"""
import re
from datetime import datetime, time, timedelta

from .models import Event, Reminder

TIMED_OFFSETS = [(timedelta(minutes=60), "heads-up"),
                 (timedelta(minutes=15), "soon"),
                 (timedelta(0), "now")]
DEADLINE_WORDS = ("due", "assignment", "exam", "test", "submit", "deadline", "quiz")
DEADLINE_DAYS = 7
DEADLINE_DAILY_AT = time(9, 0)
ALL_DAY_EVENING_BEFORE = time(20, 0)


def is_deadline(event: Event) -> bool:
    pattern = r"\b(" + "|".join(DEADLINE_WORDS) + r")s?\b"
    return re.search(pattern, event.title.lower()) is not None


def _human(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    if minutes <= 0:
        return "now"
    if minutes < 60:
        return f"in {minutes} min"
    hours = minutes // 60
    if hours < 24:
        return f"in {hours} h"
    return f"in {hours // 24} days"


def reminders_for(event: Event) -> list[Reminder]:
    out = []
    tz = event.start.tzinfo
    if is_deadline(event):
        for days in range(DEADLINE_DAYS, 0, -1):
            day = (event.start - timedelta(days=days)).date()
            at = datetime.combine(day, DEADLINE_DAILY_AT, tzinfo=tz)
            out.append(Reminder(event, at, "daily-countdown",
                                f"{event.title}: {days} day{'s' if days != 1 else ''} left"))
        if not event.all_day:
            out.append(Reminder(event, event.start - timedelta(hours=2), "soon",
                                f"{event.title} is due in 2 h"))
    elif event.all_day:
        day = (event.start - timedelta(days=1)).date()
        at = datetime.combine(day, ALL_DAY_EVENING_BEFORE, tzinfo=tz)
        out.append(Reminder(event, at, "heads-up", f"Tomorrow: {event.title}"))
    else:
        for offset, kind in TIMED_OFFSETS:
            out.append(Reminder(event, event.start - offset, kind,
                                f"{event.title} {_human(offset)}"))
    return out


def reminder_key(r: Reminder) -> str:
    return f"{r.event.id}|{r.kind}|{r.at.isoformat()}"


def upcoming_reminders(events: list[Event], now: datetime) -> list[Reminder]:
    """All reminders that haven't happened yet, soonest first."""
    rs = [r for e in events for r in reminders_for(e) if r.at >= now]
    return sorted(rs, key=lambda r: r.at)


def due_reminders(events: list[Event], since: datetime, now: datetime) -> list[Reminder]:
    """Reminders whose time fell between `since` (exclusive) and `now` (inclusive)."""
    rs = [r for e in events for r in reminders_for(e) if since < r.at <= now]
    return sorted(rs, key=lambda r: r.at)


def next_event(events: list[Event], now: datetime) -> Event | None:
    future = [e for e in events if e.start > now]
    return min(future, key=lambda e: e.start) if future else None


def countdown_fraction(event: Event, now: datetime, window: timedelta = timedelta(hours=1)) -> float:
    """How full the LED ring should be: 1.0 = an hour or more away, 0.0 = starting now.

    This is what the ESP32 ring will show in step 2.
    """
    remaining = (event.start - now).total_seconds()
    return max(0.0, min(1.0, remaining / window.total_seconds()))
