"""The Departure Runway: count backward from a departure so chores finish first.

    door   = anchor - walk buffer          (the moment you must be out of the door)
    prep   = minutes of unfinished "must finish before leaving" tasks
    cutoff = door - prep                   (the latest moment to start the prep)

Before the cutoff CORE is in *normal* mode and only offers tasks that fit in the
time left; from the cutoff on it is in *departure* mode and offers only the
prep tasks, shortest first. If the prep can no longer fit before the door there
is a *deficit*.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .models import Event, Task

ANCHOR_TAG = re.compile(r"(?<!\S)(?:!anchor|@[A-Za-z][\w-]*)(?!\S)", re.I)


@dataclass(frozen=True)
class Anchor:
    title: str
    at: datetime
    source: str  # "task" or "event"


@dataclass
class Runway:
    mode: str  # "none" (no departure coming), "normal" or "departure"
    now: datetime
    anchor: Anchor | None = None
    door: datetime | None = None
    cutoff: datetime | None = None
    prep_minutes: int = 0
    runway_minutes: int | None = None  # normal mode: minutes until the cutoff
    to_door_minutes: int | None = None
    deficit_minutes: int = 0
    queue: list[Task] = field(default_factory=list)

    @property
    def top(self) -> Task | None:
        return self.queue[0] if self.queue else None

    @property
    def label(self) -> str:
        if self.mode == "none":
            return "FOCUS"
        if self.mode == "normal":
            return f"RUNWAY: {self.runway_minutes}m left"
        return "DEPARTURE MODE"

    @property
    def warning(self) -> str | None:
        if self.deficit_minutes > 0:
            return f"⚠ {self.deficit_minutes}m of prep left | Door in {max(self.to_door_minutes, 0)}m"
        return None


def _minutes(delta: timedelta) -> int:
    return int(delta.total_seconds() // 60)


def find_anchor(tasks: list[Task], events: list[Event], now: datetime) -> Anchor | None:
    """The nearest departure still ahead of us: an anchor task, or a calendar
    event marked with `!anchor` or an `@word` tag in its title."""
    found = [Anchor(t.title, t.due, "task") for t in tasks
             if t.is_anchor and t.due and not t.done and not t.archived and t.due > now]
    found += [Anchor(ANCHOR_TAG.sub("", e.title).strip() or e.title, e.start, "event")
              for e in events
              if not e.all_day and e.start > now and ANCHOR_TAG.search(e.title)]
    return min(found, key=lambda a: a.at, default=None)


def compute(tasks: list[Task], events: list[Event], now: datetime, walk_buffer_minutes: int = 8) -> Runway:
    open_tasks = [t for t in tasks if not t.done and not t.archived and not t.is_anchor]
    anchor = find_anchor(tasks, events, now)

    def ordered(items):
        return sorted(items, key=lambda t: (t.priority, t.due is None,
                                            t.due.timestamp() if t.due else 0,
                                            t.estimated_minutes, t.id))

    if anchor is None:
        return Runway("none", now, queue=ordered(open_tasks))

    door = anchor.at - timedelta(minutes=walk_buffer_minutes)
    blockers = [t for t in open_tasks if t.departure_blocker]
    prep = sum(t.estimated_minutes for t in blockers)
    cutoff = door - timedelta(minutes=prep)
    to_door = _minutes(door - now)

    if now < cutoff:
        left = _minutes(cutoff - now)
        fits = [t for t in open_tasks if t.estimated_minutes <= left]
        return Runway("normal", now, anchor, door, cutoff, prep, runway_minutes=left,
                      to_door_minutes=to_door, queue=ordered(fits))

    return Runway("departure", now, anchor, door, cutoff, prep, to_door_minutes=to_door,
                  deficit_minutes=max(prep - to_door, 0),
                  queue=sorted(blockers, key=lambda t: (t.estimated_minutes, t.priority, t.id)))
