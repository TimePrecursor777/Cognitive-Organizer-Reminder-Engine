"""Quick-capture parser: turn one typed line into a task.

    Feed cats ~3m !leave #chore       -> 3-minute home-only chore you must do before leaving
    @bus 14:30                        -> an anchor event at 14:30 (tomorrow if that has passed)
    Call the bank in 20m              -> due in 20 minutes
    Read chapter 4 tomorrow 9am #uni  -> due tomorrow at 9 AM, category uni

Tags can sit anywhere in the line; whatever is left over becomes the title.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

CATEGORY_ALIASES = {"code": "coding", "hw": "hardware"}

_DURATION_SIMPLE = re.compile(r"(?<!\S)~(\d+)(h|m)(?!\S)", re.I)
_DURATION_HM = re.compile(r"(?<!\S)~(\d+)h(\d+)m?(?!\S)", re.I)
_BLOCKER = re.compile(r"(?<!\S)!(leave|door)(?!\S)", re.I)
_PRIORITY = re.compile(r"(?<!\S)!(high|low)(?!\S)", re.I)
_CATEGORY = re.compile(r"(?<!\S)#([A-Za-z][\w-]*)(?!\S)")
_CLOCK = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?"
_ANCHOR = re.compile(r"(?<!\S)@([A-Za-z][\w-]*)\s+" + _CLOCK + r"(?!\S)", re.I)
_RELATIVE = re.compile(r"(?<!\S)in\s+(?:(\d+)\s*(?:hours?|hrs?|h))?\s*(?:(\d+)\s*(?:minutes?|mins?|m))?(?!\S)", re.I)
_DAY = re.compile(r"(?<!\S)(today|tomorrow)(?:\s+" + _CLOCK + r")?(?!\S)", re.I)


@dataclass
class Capture:
    title: str
    due: datetime | None = None
    fields: dict = field(default_factory=dict)  # ready for Store.add_task(**fields)


def _clock(hour: str, minute: str | None, ampm: str | None) -> tuple[int, int]:
    h, m = int(hour), int(minute or 0)
    if ampm:
        if not 1 <= h <= 12:
            raise ValueError(f"'{hour}{ampm}' isn't a time.")
        h = h % 12 + (12 if ampm.lower() == "pm" else 0)
    if h > 23 or m > 59:
        raise ValueError(f"'{hour}:{minute or '00'}' isn't a time.")
    return h, m


def _cut(pattern: re.Pattern, text: str):
    """Find the first match, return (match, text without it)."""
    m = pattern.search(text)
    if not m:
        return None, text
    return m, (text[:m.start()] + " " + text[m.end():])


def parse_capture(text: str, now: datetime) -> Capture:
    fields: dict = {}
    due = None
    rest = text.strip()
    if not rest:
        raise ValueError("Type something to capture, for example: Feed cats ~3m !leave #chore")

    m, rest = _cut(_DURATION_HM, rest)
    if m:
        fields["estimated_minutes"] = int(m[1]) * 60 + int(m[2])
    else:
        m, rest = _cut(_DURATION_SIMPLE, rest)
        if m:
            fields["estimated_minutes"] = int(m[1]) * (60 if m[2].lower() == "h" else 1)

    m, rest = _cut(_BLOCKER, rest)
    if m:
        fields["departure_blocker"] = True
        fields["location_context"] = "home_only"

    m, rest = _cut(_PRIORITY, rest)
    if m:
        fields["priority"] = 1 if m[1].lower() == "high" else 3

    m, rest = _cut(_CATEGORY, rest)
    if m:
        name = m[1].lower()
        fields["category"] = CATEGORY_ALIASES.get(name, name)

    anchor_word = None
    m, rest = _cut(_ANCHOR, rest)
    if m:
        h, mi = _clock(m[2], m[3], m[4])
        due = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if due <= now:
            due += timedelta(days=1)
        fields.update(is_anchor=True, estimated_minutes=0)
        anchor_word = m[1]
    else:
        m, rest = _cut(_DAY, rest)
        if m:
            day = now + timedelta(days=1 if m[1].lower() == "tomorrow" else 0)
            h, mi = _clock(m[2], m[3], m[4]) if m[2] else (17, 0)
            due = day.replace(hour=h, minute=mi, second=0, microsecond=0)
        else:
            for m in _RELATIVE.finditer(rest):
                if m[1] or m[2]:
                    due = now + timedelta(hours=int(m[1] or 0), minutes=int(m[2] or 0)) \
                        if (m[1] or m[2]) else None
                    rest = rest[:m.start()] + " " + rest[m.end():]
                    break

    title = " ".join(rest.split())
    if not title and anchor_word:
        title = anchor_word.capitalize()
    if not title:
        raise ValueError("Add a title too, for example: Feed cats ~3m !leave")
    return Capture(title, due, fields)
