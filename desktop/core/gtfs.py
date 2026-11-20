"""Bus timetable from a standard GTFS zip (BUSIT's is published by Waikato Regional Council).

Only the timetable is used: the council has no public live-data API (as of July 2026),
so every time here is scheduled, not live. Trips with a change of bus aren't planned;
`plan` finds a single bus that goes from one stop to another.

Times in GTFS are local to the agency and can pass 24:00 for trips after midnight, so
a departure is "service day midnight + seconds".
"""
import csv
import io
import sqlite3
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

BUSIT_URL = "https://wrcscheduledata.blob.core.windows.net/wrcgtfs/busit-nz-public.zip"

SCHEMA = """
CREATE TABLE stops (stop_id TEXT PRIMARY KEY, name TEXT, code TEXT);
CREATE TABLE routes (route_id TEXT PRIMARY KEY, short_name TEXT, long_name TEXT);
CREATE TABLE trips (trip_id TEXT PRIMARY KEY, route_id TEXT, service_id TEXT, headsign TEXT);
CREATE TABLE stop_times (trip_id TEXT, seq INTEGER, stop_id TEXT, arrive INTEGER, depart INTEGER);
CREATE TABLE calendar (service_id TEXT PRIMARY KEY, days TEXT, start TEXT, end TEXT);
CREATE TABLE calendar_dates (service_id TEXT, day TEXT, added INTEGER);
CREATE INDEX st_stop ON stop_times (stop_id, depart);
CREATE INDEX st_trip ON stop_times (trip_id, seq);
"""
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


@dataclass(frozen=True)
class Departure:
    route: str
    headsign: str
    at: datetime
    trip_id: str


@dataclass(frozen=True)
class Journey:
    route: str
    headsign: str
    leaves: datetime
    arrives: datetime
    from_stop: str
    to_stop: str


def _seconds(text: str) -> int | None:
    try:
        h, m, s = (int(p) for p in text.strip().split(":"))
    except ValueError:
        return None
    return h * 3600 + m * 60 + s


def _rows(zf: zipfile.ZipFile, name: str):
    if name not in zf.namelist():
        return
    with zf.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))


def import_zip(zip_path: Path | str, db_path: Path | str) -> dict[str, int]:
    """Replace the saved timetable with the one in `zip_path`. Returns row counts."""
    with zipfile.ZipFile(zip_path) as zf:
        for needed in ("stops.txt", "routes.txt", "trips.txt", "stop_times.txt"):
            if needed not in zf.namelist():
                raise ValueError(f"This doesn't look like a GTFS timetable: {needed} is missing.")
        conn = sqlite3.connect(str(db_path))
        try:
            conn.executescript("DROP TABLE IF EXISTS stops; DROP TABLE IF EXISTS routes;"
                               "DROP TABLE IF EXISTS trips; DROP TABLE IF EXISTS stop_times;"
                               "DROP TABLE IF EXISTS calendar; DROP TABLE IF EXISTS calendar_dates;")
            conn.executescript(SCHEMA)
            with conn:
                conn.executemany("INSERT OR REPLACE INTO stops VALUES (?, ?, ?)",
                                 [(r["stop_id"], r.get("stop_name", ""), r.get("stop_code", ""))
                                  for r in _rows(zf, "stops.txt")])
                conn.executemany("INSERT OR REPLACE INTO routes VALUES (?, ?, ?)",
                                 [(r["route_id"], r.get("route_short_name", ""), r.get("route_long_name", ""))
                                  for r in _rows(zf, "routes.txt")])
                conn.executemany("INSERT OR REPLACE INTO trips VALUES (?, ?, ?, ?)",
                                 [(r["trip_id"], r["route_id"], r["service_id"], r.get("trip_headsign", ""))
                                  for r in _rows(zf, "trips.txt")])
                conn.executemany("INSERT INTO calendar VALUES (?, ?, ?, ?)",
                                 [(r["service_id"], "".join(r.get(d, "0") for d in WEEKDAYS),
                                   r["start_date"], r["end_date"]) for r in _rows(zf, "calendar.txt")])
                conn.executemany("INSERT INTO calendar_dates VALUES (?, ?, ?)",
                                 [(r["service_id"], r["date"], int(r["exception_type"] == "1"))
                                  for r in _rows(zf, "calendar_dates.txt")])
                times = []
                for r in _rows(zf, "stop_times.txt"):
                    dep = _seconds(r.get("departure_time") or r.get("arrival_time") or "")
                    arr = _seconds(r.get("arrival_time") or r.get("departure_time") or "")
                    if dep is not None and arr is not None:
                        times.append((r["trip_id"], int(r["stop_sequence"]), r["stop_id"], arr, dep))
                conn.executemany("INSERT INTO stop_times VALUES (?, ?, ?, ?, ?)", times)
            return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                    for t in ("stops", "routes", "trips", "stop_times")}
        finally:
            conn.close()


def download(url: str, dest: Path | str) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "CORE-personal-planner"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
        out.write(resp.read())


class Timetable:
    def __init__(self, db_path: Path | str):
        self.conn = sqlite3.connect(str(db_path))

    def is_loaded(self) -> bool:
        try:
            return self.conn.execute("SELECT COUNT(*) FROM stop_times").fetchone()[0] > 0
        except sqlite3.OperationalError:
            return False

    def find_stops(self, text: str, limit: int = 10) -> list[tuple[str, str, str]]:
        """Stops whose name or code contains `text` (or whose id equals it): (id, name, code)."""
        like = f"%{text.strip().lower()}%"
        return self.conn.execute(
            "SELECT stop_id, name, code FROM stops WHERE lower(name) LIKE ? OR lower(code) = ? "
            "OR stop_id = ? ORDER BY name LIMIT ?", (like, text.strip().lower(), text.strip(), limit)).fetchall()

    def _services_on(self, day: date) -> set[str]:
        stamp = day.strftime("%Y%m%d")
        active = {sid for sid, days, start, end in self.conn.execute(
            "SELECT service_id, days, start, end FROM calendar") if start <= stamp <= end
            and days[day.weekday()] == "1"}
        for sid, added in self.conn.execute("SELECT service_id, added FROM calendar_dates WHERE day = ?", (stamp,)):
            (active.add if added else active.discard)(sid)
        return active

    def departures(self, stop_id: str, after: datetime, limit: int = 5, route: str | None = None) -> list[Departure]:
        """The next scheduled buses leaving `stop_id` after `after` (route = short name such as "26")."""
        found: list[Departure] = []
        for offset in (-1, 0, 1):  # yesterday's late trips run past midnight; tomorrow fills the list
            day = after.date() + timedelta(days=offset)
            midnight = datetime.combine(day, datetime.min.time(), tzinfo=after.tzinfo)
            services = self._services_on(day)
            if not services:
                continue
            marks = ",".join("?" * len(services))
            query = ("SELECT r.short_name, t.headsign, s.depart, t.trip_id FROM stop_times s "
                     "JOIN trips t ON t.trip_id = s.trip_id JOIN routes r ON r.route_id = t.route_id "
                     f"WHERE s.stop_id = ? AND t.service_id IN ({marks})")
            args: list = [stop_id, *services]
            if route:
                query += " AND r.short_name = ?"
                args.append(route)
            for name, headsign, depart, trip in self.conn.execute(query, args):
                at = midnight + timedelta(seconds=depart)
                if at > after:
                    found.append(Departure(name, headsign, at, trip))
        return sorted(found, key=lambda d: d.at)[:limit]

    def plan(self, from_stop: str, to_stop: str, arrive_by: datetime,
             not_before: datetime | None = None) -> Journey | None:
        """The latest direct bus from one stop to another that still arrives by `arrive_by`.

        `not_before` (default: 6 hours earlier) stops it picking a bus that has already gone."""
        not_before = not_before or arrive_by - timedelta(hours=6)
        best: Journey | None = None
        for offset in (-1, 0):
            day = arrive_by.date() + timedelta(days=offset)
            midnight = datetime.combine(day, datetime.min.time(), tzinfo=arrive_by.tzinfo)
            services = self._services_on(day)
            if not services:
                continue
            marks = ",".join("?" * len(services))
            rows = self.conn.execute(
                "SELECT r.short_name, t.headsign, a.depart, b.arrive FROM stop_times a "
                "JOIN stop_times b ON b.trip_id = a.trip_id AND b.seq > a.seq "
                "JOIN trips t ON t.trip_id = a.trip_id JOIN routes r ON r.route_id = t.route_id "
                f"WHERE a.stop_id = ? AND b.stop_id = ? AND t.service_id IN ({marks})",
                [from_stop, to_stop, *services]).fetchall()
            for name, headsign, depart, arrive in rows:
                arrives = midnight + timedelta(seconds=arrive)
                leaves = midnight + timedelta(seconds=depart)
                if arrives <= arrive_by and leaves >= not_before:
                    if best is None or leaves > best.leaves:
                        best = Journey(name, headsign, leaves, arrives, from_stop, to_stop)
        return best
