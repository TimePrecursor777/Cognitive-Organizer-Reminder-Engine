"""Turn "be at Wintec by 9" into "catch the 3 at 8:31", using the bus timetable.

Set up once (stops are numbers from `python -m core bus stops <words>`):
    python -m core bus home 14001147
    python -m core bus dest wintec 14002124 --walk 10
"""
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import gtfs
from .config import gtfs_path
from .store import Store


@dataclass(frozen=True)
class Trip:
    journey: gtfs.Journey
    home_stop: str
    stop_arrives: datetime  # when the bus reaches the stop you get off at
    destination_at: datetime  # when you reach the door after walking


def plan_to_destination(store: Store, name: str, arrive_at: datetime, now: datetime,
                        timetable: "gtfs.Timetable | None" = None) -> Trip | None:
    """The bus from your home stop that gets you to `name` by `arrive_at`, or None.

    None also means "can't tell": no home stop, unknown destination or no timetable loaded."""
    dest = store.get_destination(name)
    home = store.get_setting("home_stop")
    if not dest or not home:
        return None
    tt = timetable or gtfs.Timetable(gtfs_path())
    if not tt.is_loaded():
        return None
    stop_id, walk = dest
    journey = tt.plan(home, stop_id, arrive_at - timedelta(minutes=walk), not_before=now)
    if not journey:
        return None
    return Trip(journey, home, journey.arrives, journey.arrives + timedelta(minutes=walk))
