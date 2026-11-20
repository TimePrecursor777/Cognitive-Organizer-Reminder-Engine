"""Local SQLite copy of your events, so CORE keeps working offline."""
import sqlite3
from datetime import datetime
from pathlib import Path

from .models import Event

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    all_day INTEGER NOT NULL,
    calendar TEXT NOT NULL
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
