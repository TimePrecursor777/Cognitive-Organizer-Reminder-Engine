"""Local SQLite copy of your events, so CORE keeps working offline."""
import sqlite3
from datetime import datetime
from pathlib import Path

from .models import Event, Task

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
CREATE TABLE IF NOT EXISTS acknowledged (
    reminder_key TEXT PRIMARY KEY,
    at TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: Path | str):
        self.conn = sqlite3.connect(str(path))
        self.conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """Bring databases made by older versions up to date."""
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(tasks)")}
        if "archived_at" not in columns:
            with self.conn:
                self.conn.execute("ALTER TABLE tasks ADD COLUMN archived_at TEXT")

    def replace_events(self, events: list[Event], calendar: str = "primary") -> None:
        """Make the local copy match what Google returned for this calendar."""
        with self.conn:
            self.conn.execute("DELETE FROM events WHERE calendar = ?", (calendar,))
            self.conn.executemany(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)",
                [(e.id, e.title, e.start.isoformat(), e.end.isoformat(), int(e.all_day), e.calendar)
                 for e in events],
            )

    def events(self) -> list[Event]:
        rows = self.conn.execute(
            "SELECT id, title, start, end, all_day, calendar FROM events ORDER BY start"
        ).fetchall()
        return [Event(r[0], r[1], datetime.fromisoformat(r[2]), datetime.fromisoformat(r[3]),
                      bool(r[4]), r[5]) for r in rows]

    def acknowledge(self, key: str, at: datetime) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO acknowledged VALUES (?, ?)", (key, at.isoformat()))

    def is_acknowledged(self, key: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM acknowledged WHERE reminder_key = ?", (key,)
        ).fetchone() is not None

    # ---- tasks (things to do that aren't calendar events) ----

    def add_task(self, title: str, due: datetime | None, created: datetime,
                 parent_id: int | None = None) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO tasks (title, due, parent_id, created) VALUES (?, ?, ?, ?)",
                (title, due.isoformat() if due else None, parent_id, created.isoformat()),
            )
        return cur.lastrowid

    def tasks(self, include_done: bool = False, include_archived: bool = False) -> list[Task]:
        conditions = []
        if not include_done:
            conditions.append("done_at IS NULL")
        if not include_archived:
            conditions.append("archived_at IS NULL")
        rows = self.conn.execute(
            "SELECT id, title, due, parent_id, done_at, created, archived_at FROM tasks"
            + (" WHERE " + " AND ".join(conditions) if conditions else "")
            + " ORDER BY due IS NULL, due, id"
        ).fetchall()
        return [Task(r[0], r[1], datetime.fromisoformat(r[2]) if r[2] else None, r[3],
                     r[4] is not None, datetime.fromisoformat(r[5]), r[6] is not None) for r in rows]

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

    def delete_task(self, task_id: int) -> bool:
        """Delete a task and any steps that belong to it."""
        with self.conn:
            self.conn.execute("DELETE FROM tasks WHERE parent_id = ?", (task_id,))
            cur = self.conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        return cur.rowcount > 0
