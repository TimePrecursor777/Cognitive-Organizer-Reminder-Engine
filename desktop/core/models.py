from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Event:
    id: str
    title: str
    start: datetime  # timezone-aware
    end: datetime
    all_day: bool = False
    calendar: str = "primary"
    location: str = ""
    description: str = ""
    link: str = ""  # opens the event in Google Calendar


@dataclass(frozen=True)
class Reminder:
    event: Event
    at: datetime  # when to remind (timezone-aware)
    kind: str  # e.g. "heads-up", "soon", "now", "daily-countdown"
    message: str


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    due: datetime | None  # timezone-aware, or None for "whenever"
    parent_id: int | None  # set for steps of a bigger task
    done: bool
    created: datetime
    archived: bool = False
    priority: int = 2  # 1 high, 2 normal, 3 low
    estimated_minutes: int = 5
    category: str = "general"
    departure_blocker: bool = False  # must be finished before leaving home
    location_context: str = "anywhere"  # home_only, anywhere, on_the_go
    is_anchor: bool = False  # a hard departure such as a bus or appointment
    archived_at: datetime | None = None


@dataclass(frozen=True)
class Routine:
    id: int
    title: str
    category: str
    estimated_minutes: int
    departure_blocker: bool
    location_context: str
    trigger_time: str  # "HH:MM"
    weekdays: str  # "" = every day, else comma list of 0-6 (Mon=0)
    last_generated: str | None  # ISO date
