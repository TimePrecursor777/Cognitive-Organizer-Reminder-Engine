"""Decides which reminders to pop up (calendar events and tasks), shared by the tray app and `watch`."""
from datetime import datetime, timedelta
from typing import Callable

from . import rules, runway, tasks
from .models import Reminder
from .store import Store

# If the PC was asleep or off, don't flood you with old reminders when it wakes.
MAX_AGE = timedelta(minutes=30)


def fire_due(store: Store, since: datetime, now: datetime,
             notify: Callable[[Reminder], None], max_age: timedelta = MAX_AGE) -> list[Reminder]:
    """Call `notify` once for each reminder that has come due and hasn't fired before."""
    since = max(since, now - max_age)
    fired = []
    due = rules.due_reminders(store.events(), since, now)
    due += [r for r in tasks.reminders_for_tasks(store.tasks()) if since < r.at <= now]
    for reminder in sorted(due, key=lambda r: r.at):
        key = rules.reminder_key(reminder)
        if store.is_acknowledged(key):
            continue
        store.acknowledge(key, now)
        notify(reminder)
        fired.append(reminder)
    return fired


def fire_runway(store: Store, now: datetime, notify: Callable[[str], None],
                max_age: timedelta = MAX_AGE, skip: tuple[str, ...] = ()) -> list[str]:
    """Pop-up messages for the Departure Runway, each shown once per departure:

    - Departure Mode begins (time to start the get-ready chores),
    - the red warning when the chores no longer fit before the door,
    - time to walk out the door.
    """
    r = runway.compute(store.tasks(), store.events(), now, store.walk_buffer_minutes())
    if r.mode != "departure" or r.anchor is None:
        return []
    base = r.anchor.at.isoformat()
    sent = []

    def once(key: str, text: str, due_at: datetime) -> None:
        if key in skip:  # something else (the overlay card) announces this one
            return
        if now - due_at > max_age:  # e.g. the PC was off: don't announce something long past
            return
        full = f"runway:{key}:{base}"
        if store.is_acknowledged(full):
            return
        store.acknowledge(full, now)
        notify(text)
        sent.append(text)

    top = r.top
    chores = f"Next: {top.title} [{top.estimated_minutes}m]." if top else "Nothing left to prepare."
    once("start", f"Departure Mode. {chores} Out the door in {max(r.to_door_minutes, 0)}m.", r.cutoff)
    if r.warning:
        once("deficit", r.warning, now)
    if now >= r.door:
        once("go", f"Time to go: {r.anchor.title} leaves at {r.anchor.at:%H:%M}.", r.door)
    return sent
