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


@dataclass(frozen=True)
class Reminder:
    event: Event
    at: datetime  # when to remind (timezone-aware)
    kind: str  # e.g. "heads-up", "soon", "now", "daily-countdown"
    message: str
