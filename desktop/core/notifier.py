"""Decides which reminders to pop up, so the tray app and `watch` share one rule."""
from datetime import datetime, timedelta
from typing import Callable

from . import rules
from .models import Reminder
from .store import Store

# If the PC was asleep or off, don't flood you with old reminders when it wakes.
MAX_AGE = timedelta(minutes=30)


def fire_due(store: Store, since: datetime, now: datetime,
             notify: Callable[[Reminder], None], max_age: timedelta = MAX_AGE) -> list[Reminder]:
    """Call `notify` once for each reminder that has come due and hasn't fired before."""
    since = max(since, now - max_age)
    fired = []
    for reminder in rules.due_reminders(store.events(), since, now):
        key = rules.reminder_key(reminder)
        if store.is_acknowledged(key):
            continue
        store.acknowledge(key, now)
        notify(reminder)
        fired.append(reminder)
    return fired
