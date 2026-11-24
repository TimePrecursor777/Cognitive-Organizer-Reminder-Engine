"""Local SQLite copy of your events, so CORE keeps working offline."""
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .models import Event, Routine, Task

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    all_day INTEGER NOT NULL,
    calendar TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    due TEXT,
    parent_id INTEGER,
    done_at TEXT,
    created TEXT NOT NULL,
    archived_at TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recurring_routines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    estimated_minutes INTEGER NOT NULL DEFAULT 5,
    departure_blocker INTEGER NOT NULL DEFAULT 0,
    location_context TEXT NOT NULL DEFAULT 'anywhere',
    trigger_time TEXT NOT NULL DEFAULT '08:00',
    weekdays TEXT NOT NULL DEFAULT '',
    last_generated TEXT
);
CREATE TABLE IF NOT EXISTS places (
    name TEXT PRIMARY KEY,
    minutes INTEGER NOT NULL  -- one-way trip from home
);
CREATE TABLE IF NOT EXISTS destinations (
    name TEXT PRIMARY KEY,
    stop_id TEXT NOT NULL,       -- the bus stop you get off at
    walk_minutes INTEGER NOT NULL  -- walk from that stop to the door
);
CREATE TABLE IF NOT EXISTS acknowledged (
    reminder_key TEXT PRIMARY KEY,
    at TEXT NOT NULL
);
"""


ARCHIVE_DAYS = 14  # archived tasks are kept this long before being deleted for good
LOCATIONS = ("home_only", "anywhere", "on_the_go")
DEFAULT_SETTINGS = {"bus_stop_cushion_minutes": "5", "ai_enabled": "1", "ai_model": "qwen2.5:3b", "ai_keep_alive": "5m", "default_walk_buffer_minutes": "8", "wind_down_time": "21:00", "overlay_enabled": "1"}


class Store:
    def __init__(self, path: Path | str):
        self.conn = sqlite3.connect(str(path))
        self.conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """Bring databases made by older versions up to date."""
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(tasks)")}
        added = {
            "archived_at": "TEXT",
            "priority": "INTEGER NOT NULL DEFAULT 2",
            "estimated_minutes": "INTEGER NOT NULL DEFAULT 5",
            "category": "TEXT NOT NULL DEFAULT 'general'",
            "departure_blocker": "INTEGER NOT NULL DEFAULT 0",
            "location_context": "TEXT NOT NULL DEFAULT 'anywhere'",
            "is_anchor": "INTEGER NOT NULL DEFAULT 0",
        }
        event_columns = {row[1] for row in self.conn.execute("PRAGMA table_info(events)")}
        with self.conn:
            for name, decl in added.items():
                if name not in columns:
                    self.conn.execute(f"ALTER TABLE tasks ADD COLUMN {name} {decl}")
            for name in ("location", "description", "link"):
                if name not in event_columns:
                    self.conn.execute(f"ALTER TABLE events ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")

    def replace_events(self, events: list[Event], calendar: str = "primary") -> None:
        """Make the local copy match what Google returned for this calendar."""
        with self.conn:
            self.conn.execute("DELETE FROM events WHERE calendar = ?", (calendar,))
            self.conn.executemany(
                "INSERT INTO events (id, title, start, end, all_day, calendar, location, description, link)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(e.id, e.title, e.start.isoformat(), e.end.isoformat(), int(e.all_day), e.calendar,
                  e.location, e.description, e.link) for e in events],
            )

    def upsert_event(self, e: Event) -> None:
        """Put one event straight into the local copy (used right after saving it to Google)."""
        with self.conn:
            self.conn.execute("DELETE FROM events WHERE id = ? AND calendar = ?", (e.id, e.calendar))
            self.conn.execute(
                "INSERT INTO events (id, title, start, end, all_day, calendar, location, description, link)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (e.id, e.title, e.start.isoformat(), e.end.isoformat(), int(e.all_day), e.calendar,
                 e.location, e.description, e.link))

    def delete_event(self, event_id: str, calendar: str = "primary") -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM events WHERE id = ? AND calendar = ?", (event_id, calendar))
        return cur.rowcount > 0

    def events(self) -> list[Event]:
        rows = self.conn.execute(
            "SELECT id, title, start, end, all_day, calendar, location, description, link FROM events ORDER BY start"
        ).fetchall()
        return [Event(r[0], r[1], datetime.fromisoformat(r[2]), datetime.fromisoformat(r[3]),
                      bool(r[4]), r[5], r[6], r[7], r[8]) for r in rows]

    def acknowledge(self, key: str, at: datetime) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO acknowledged VALUES (?, ?)", (key, at.isoformat()))

    def is_acknowledged(self, key: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM acknowledged WHERE reminder_key = ?", (key,)
        ).fetchone() is not None

    # ---- tasks (things to do that aren't calendar events) ----

    def add_task(self, title: str, due: datetime | None, created: datetime,
                 parent_id: int | None = None, *, priority: int = 2,
                 estimated_minutes: int = 5, category: str = "general",
                 departure_blocker: bool = False, location_context: str = "anywhere",
                 is_anchor: bool = False) -> int:
        if priority not in (1, 2, 3):
            raise ValueError("priority must be 1 (high), 2 (normal) or 3 (low)")
        if estimated_minutes < 0:
            raise ValueError("estimated minutes can't be negative")
        if location_context not in LOCATIONS:
            raise ValueError(f"location must be one of {', '.join(LOCATIONS)}")
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO tasks (title, due, parent_id, created, priority, estimated_minutes,"
                " category, departure_blocker, location_context, is_anchor)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (title, due.isoformat() if due else None, parent_id, created.isoformat(),
                 priority, estimated_minutes, category.strip().lower() or "general",
                 int(departure_blocker), location_context, int(is_anchor)),
            )
        return cur.lastrowid

    def tasks(self, include_done: bool = False, include_archived: bool = False) -> list[Task]:
        conditions = []
        if not include_done:
            conditions.append("done_at IS NULL")
        if not include_archived:
            conditions.append("archived_at IS NULL")
        rows = self.conn.execute(
            "SELECT id, title, due, parent_id, done_at, created, archived_at, priority,"
            " estimated_minutes, category, departure_blocker, location_context, is_anchor FROM tasks"
            + (" WHERE " + " AND ".join(conditions) if conditions else "")
            + " ORDER BY due IS NULL, due, id"
        ).fetchall()
        return [Task(r[0], r[1], datetime.fromisoformat(r[2]) if r[2] else None, r[3],
                     r[4] is not None, datetime.fromisoformat(r[5]), r[6] is not None, r[7], r[8], r[9],
                     bool(r[10]), r[11], bool(r[12]),
                     datetime.fromisoformat(r[6]) if r[6] else None) for r in rows]

    def get_task(self, task_id: int) -> Task | None:
        return next((t for t in self.tasks(True, True) if t.id == task_id), None)

    def set_task_done(self, task_id: int, done: bool, at: datetime) -> bool:
        """Mark a task done (its steps too) or not done (just this task)."""
        stamp = at.isoformat() if done else None
        with self.conn:
            cur = self.conn.execute("UPDATE tasks SET done_at = ? WHERE id = ?", (stamp, task_id))
            if done:
                self.conn.execute("UPDATE tasks SET done_at = COALESCE(done_at, ?) WHERE parent_id = ?",
                                  (stamp, task_id))
        return cur.rowcount > 0

    def set_task_archived(self, task_id: int, archived: bool, at: datetime) -> bool:
        """Hide a task (and its steps) from the main list, or bring it back."""
        stamp = at.isoformat() if archived else None
        with self.conn:
            cur = self.conn.execute("UPDATE tasks SET archived_at = ? WHERE id = ?", (stamp, task_id))
            self.conn.execute("UPDATE tasks SET archived_at = ? WHERE parent_id = ?", (stamp, task_id))
        return cur.rowcount > 0

    def purge_archived(self, now: datetime, days: int = ARCHIVE_DAYS) -> int:
        """Permanently delete tasks that have sat in the archive for `days` days."""
        cutoff = (now - timedelta(days=days)).isoformat()
        with self.conn:
            cur = self.conn.execute("DELETE FROM tasks WHERE archived_at IS NOT NULL AND archived_at < ?", (cutoff,))
        return cur.rowcount

    def delete_task(self, task_id: int) -> bool:
        """Delete a task and any steps that belong to it."""
        with self.conn:
            self.conn.execute("DELETE FROM tasks WHERE parent_id = ?", (task_id,))
            cur = self.conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        return cur.rowcount > 0

    # ---- settings ----

    def get_setting(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else DEFAULT_SETTINGS.get(key)

    def set_setting(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, str(value)))

    def walk_buffer_minutes(self) -> int:
        try:
            return max(0, int(self.get_setting("default_walk_buffer_minutes")))
        except (TypeError, ValueError):
            return 8

    def bus_cushion_minutes(self) -> int:
        """How long before the bus is due you want to already be standing at the stop."""
        try:
            return max(0, int(self.get_setting("bus_stop_cushion_minutes")))
        except (TypeError, ValueError):
            return 5

    # ---- recurring routines ----

    def add_routine(self, title: str, trigger_time: str = "08:00", *, category: str = "general",
                    estimated_minutes: int = 5, departure_blocker: bool = False,
                    location_context: str = "anywhere", weekdays: str = "") -> int:
        datetime.strptime(trigger_time, "%H:%M")  # raises if not HH:MM
        days = [d for d in weekdays.replace(" ", "").split(",") if d]
        if any(d not in "0123456" or len(d) != 1 for d in days):
            raise ValueError("weekdays must be numbers 0 (Mon) to 6 (Sun)")
        if location_context not in LOCATIONS:
            raise ValueError(f"location must be one of {', '.join(LOCATIONS)}")
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO recurring_routines (title, category, estimated_minutes,"
                " departure_blocker, location_context, trigger_time, weekdays)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (title, category, estimated_minutes, int(departure_blocker), location_context,
                 trigger_time, ",".join(days)),
            )
        return cur.lastrowid

    def routines(self) -> list[Routine]:
        rows = self.conn.execute(
            "SELECT id, title, category, estimated_minutes, departure_blocker, location_context,"
            " trigger_time, weekdays, last_generated FROM recurring_routines ORDER BY trigger_time, id"
        ).fetchall()
        return [Routine(r[0], r[1], r[2], r[3], bool(r[4]), r[5], r[6], r[7], r[8]) for r in rows]

    def delete_routine(self, routine_id: int) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM recurring_routines WHERE id = ?", (routine_id,))
        return cur.rowcount > 0

    def generate_routine_tasks(self, now: datetime) -> list[int]:
        """Create today's task for each routine that is due and hasn't run today.

        Safe to call as often as you like: each routine fires once per day, and a
        routine whose time hasn't come yet (or isn't for today's weekday) is skipped.
        """
        today = now.date().isoformat()
        made = []
        for r in self.routines():
            if r.last_generated == today:
                continue
            if r.weekdays and str(now.weekday()) not in r.weekdays.split(","):
                continue
            hh, mm = map(int, r.trigger_time.split(":"))
            if (now.hour, now.minute) < (hh, mm):
                continue
            made.append(self.add_task(
                r.title, now.replace(hour=hh, minute=mm, second=0, microsecond=0), now,
                estimated_minutes=r.estimated_minutes, category=r.category,
                departure_blocker=r.departure_blocker, location_context=r.location_context))
            with self.conn:
                self.conn.execute("UPDATE recurring_routines SET last_generated = ? WHERE id = ?",
                                  (today, r.id))
        return made

    # ---- places the user mentions (for trip length) ----

    def set_place(self, name: str, minutes: int) -> None:
        if minutes < 0 or minutes > 600:
            raise ValueError("Trip minutes should be between 0 and 600.")
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO places VALUES (?, ?)", (name.strip().lower(), int(minutes)))

    def place_minutes(self, name: str) -> int | None:
        row = self.conn.execute("SELECT minutes FROM places WHERE name = ?", (name.strip().lower(),)).fetchone()
        return row[0] if row else None

    def delete_place(self, name: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM places WHERE name = ?", (name.strip().lower(),))
        return cur.rowcount > 0

    def places(self) -> dict[str, int]:
        return dict(self.conn.execute("SELECT name, minutes FROM places ORDER BY name"))

    # ---- destinations you reach by bus (name -> stop to get off at, walk after) ----

    def set_destination(self, name: str, stop_id: str, walk_minutes: int) -> None:
        if not 0 <= walk_minutes <= 120:
            raise ValueError("Walk minutes should be between 0 and 120.")
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO destinations VALUES (?, ?, ?)",
                              (name.strip().lower(), stop_id, int(walk_minutes)))

    def destinations(self) -> list[tuple[str, str, int]]:
        return self.conn.execute("SELECT name, stop_id, walk_minutes FROM destinations ORDER BY name").fetchall()

    def delete_destination(self, name: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM destinations WHERE name = ?", (name.strip().lower(),))
        return cur.rowcount > 0

    def get_destination(self, name: str) -> tuple[str, int] | None:
        row = self.conn.execute("SELECT stop_id, walk_minutes FROM destinations WHERE name = ?",
                                (name.strip().lower(),)).fetchone()
        return (row[0], row[1]) if row else None
