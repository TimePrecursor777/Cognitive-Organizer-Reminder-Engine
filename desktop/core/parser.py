"""Quick-capture parser: turn one typed line into a task.

    Feed cats ~3m !leave #chore       -> 3-minute home-only chore you must do before leaving
    @bus 14:30                        -> an anchor event at 14:30 (tomorrow if that has passed)
    Call the bank in 20m              -> due in 20 minutes
    Read chapter 4 tomorrow 9am #uni  -> due tomorrow at 9 AM, category uni
    Bike ride in 5m for an hour       -> starts in 5 minutes ("in" = countdown), takes 60 ("for" = length)

Tags can sit anywhere in the line; whatever is left over becomes the title.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

CATEGORY_ALIASES = {"code": "coding", "hw": "hardware"}

_DURATION_SIMPLE = re.compile(r"(?<!\S)~(\d+)(h|m)(?!\S)", re.I)
_DURATION_HM = re.compile(r"(?<!\S)~(\d+)h(\d+)m?(?!\S)", re.I)
_BLOCKER = re.compile(r"(?<!\S)!(leave|door)(?!\S)", re.I)
_SPLIT = re.compile(r"(?<!\S)!split(?!\S)", re.I)
_PRIORITY = re.compile(r"(?<!\S)!(high|low)(?!\S)", re.I)
_CATEGORY = re.compile(r"(?<!\S)#([A-Za-z][\w-]*)(?!\S)")
_CLOCK = r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>am|pm)?"
_ANCHOR = re.compile(r"(?<!\S)@([A-Za-z][\w-]*)\s+" + _CLOCK + r"(?!\S)", re.I)
_FILLER = r"(?:(?:about|around|roughly|approx|like)\s+)?"  # "in about 3 mins"
_RELATIVE = re.compile(r"(?<!\S)in\s+" + _FILLER + r"(?:(\d+)\s*(?:hours?|hrs?|h))?\s*(?:(\d+)\s*(?:minutes?|mins?|m))?(?![\w:])", re.I)
_RELATIVE_WORDS = re.compile(r"(?<!\S)in\s+" + _FILLER + r"(half an hour|half hour|an hour|a minute|a min)(?![\w:])", re.I)
# A length after "for" / "lasting" / "takes": "for an hour", "lasting 1h", "takes 20 mins", "for 60m", "for 1h", "for 1.5 hours", "for 1h30", "for 1 hr 20 mins".
# "in 5m" is a countdown to the start; "for 1h" is how long it lasts. Both can sit in one line.
_SPAN = (r"(?:(?P<words>an hour and a half|half an hour|half hour|an hour|a couple of hours|a couple hours"
         r"|a minute|a min|a few minutes|a few mins)"
         r"|(?P<h>\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)(?:\s*(?:and\s+)?(?P<hm>\d+)\s*(?:minutes?|mins?|m)?)?"
         r"|(?P<m>\d+)\s*(?:minutes?|mins?|m))")
_FOR_LENGTH = re.compile(r"(?<!\S)(?:(?:lasting|lasts|that\s+lasts)(?:\s+for)?|for|takes|taking)\s+" + _FILLER + _SPAN + r"(?![\w:])", re.I)
# a bare short length with no "for": "bike ride 1h", "call mum 10m", "nap 1h30"
_BARE_LENGTH = re.compile(r"(?<![\w~:.])(?:(?P<h>\d+(?:\.\d+)?)h(?:(?P<hm>\d+)m?)?|(?P<m>\d+)(?:m|mins?))(?![\w:])(?!\s+of\b)", re.I)
SPAN_ANSWER = re.compile(_FILLER + _SPAN, re.I)  # a reply on its own: "1h", "90", "an hour and a half"
_SPAN_WORDS = {"an hour and a half": 90, "half an hour": 30, "half hour": 30, "an hour": 60,
               "a couple of hours": 120, "a couple hours": 120, "a minute": 1, "a min": 1,
               "a few minutes": 5, "a few mins": 5}
# a length said in plain words: "half hour break", "a 30 minute run", "2 hours of study"
_LENGTH = re.compile(r"(?<![\w~:])(?:(half an hour|half hour|an hour)|(\d+)\s*-?\s*(hours?|hrs?|minutes?|mins?))(?![\w:])", re.I)
_LENGTH_WORDS = {"half an hour": 30, "half hour": 30, "an hour": 60}
_WORD_MINUTES = {"half an hour": 30, "half hour": 30, "an hour": 60, "a minute": 1, "a min": 1}
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_FULL_DAY = "|".join(_WEEKDAYS)
_SHORT_DAY = "mon|tues?|wed|thu(?:rs?)?|fri|sat|sun"
# today / tonight / tomorrow / tmr / tmrw, a weekday name (short ones need "on" or "next"),
# each optionally followed by a time ("tomorrow at 9am", "friday 8pm")
_DAY = re.compile(
    r"(?<!\S)(?:(?P<word>today|tonight|tomorrow|tmrw|tmr)|(?:(?:on|next)\s+)?(?P<wd>" + _FULL_DAY + r")"
    r"|(?:on|next)\s+(?P<wds>" + _SHORT_DAY + r"))"
    r"(?:\s+(?:at\s+)?(?:(?P<named>noon|midnight)|" + _CLOCK + r"))?(?!\S)", re.I)
# a bare time: "at 4pm", "at 16:30", "at noon", "at midnight"
_AT = re.compile(r"(?<!\S)at\s+(?:(?P<named>noon|midnight)|" + _CLOCK + r")(?!\S)", re.I)


@dataclass
class Capture:
    title: str
    due: datetime | None = None
    fields: dict = field(default_factory=dict)  # ready for Store.add_task(**fields)
    anchor_word: str | None = None  # the word after @, e.g. "bus" or "wintec"
    split: bool = False  # !split: break it into dated steps before the due date
    minutes: int | None = None  # a length written in words ("half hour break"), not a ~tag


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


def _clock_of(m) -> tuple[int, int] | None:
    """The (hour, minute) written in a day/at match, or None if there isn't a usable one.
    A bare number like "at 5" isn't a time: it needs am/pm or a colon."""
    if m["named"]:
        return (12, 0) if m["named"].lower() == "noon" else (0, 0)
    hour, minute, ampm = m["hour"], m["minute"], m["ampm"]
    if hour is None or not (ampm or minute):
        return None
    return _clock(hour, minute, ampm)


def span_minutes(m) -> int:
    """Minutes in a _FOR_LENGTH or _BARE_LENGTH match, kept between 1 and 8 hours."""
    words = m.groupdict().get("words")
    if words:
        n = _SPAN_WORDS[" ".join(words.lower().split())]
    elif m["h"]:
        n = round(float(m["h"]) * 60) + int(m["hm"] or 0)
    else:
        n = int(m["m"])
    return min(max(n, 1), 480)


def _parse_when(rest: str, now: datetime):
    """Find a time phrase in `rest`. Returns (due or None, rest without the phrase)."""
    m = _DAY.search(rest)
    if m:
        t = _clock_of(m)
        word = (m["word"] or "").lower()
        if m["word"]:
            offset = 1 if word in ("tomorrow", "tmrw", "tmr") else 0
            default = (20, 0) if word == "tonight" else (17, 0)
            h, mi = t or default
            due = (now + timedelta(days=offset)).replace(hour=h, minute=mi, second=0, microsecond=0)
        else:
            name = (m["wd"] or m["wds"]).lower()
            target = next(i for i, d in enumerate(_WEEKDAYS) if d.startswith(name[:3]))
            h, mi = t or (17, 0)
            days = (target - now.weekday()) % 7
            due = (now + timedelta(days=days)).replace(hour=h, minute=mi, second=0, microsecond=0)
            if due <= now:
                due += timedelta(days=7)
        end = m.end() if (t or m["named"]) else max(m.end(g) for g in ("word", "wd", "wds") if m[g])
        return due, rest[:m.start()] + " " + rest[end:]  # a stray number stays in the title
    m = _AT.search(rest)
    if m:
        t = _clock_of(m)
        if t:
            due = now.replace(hour=t[0], minute=t[1], second=0, microsecond=0)
            if due <= now:
                due += timedelta(days=1)  # "at midnight" means the next one
            return due, rest[:m.start()] + " " + rest[m.end():]
    m = _RELATIVE_WORDS.search(rest)
    if m:
        due = now + timedelta(minutes=_WORD_MINUTES[m[1].lower()])
        return due, rest[:m.start()] + " " + rest[m.end():]
    for m in _RELATIVE.finditer(rest):
        if m[1] or m[2]:
            due = now + timedelta(hours=int(m[1] or 0), minutes=int(m[2] or 0))
            return due, rest[:m.start()] + " " + rest[m.end():]
    return None, rest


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

    m, rest = _cut(_SPLIT, rest)
    split = bool(m)

    m, rest = _cut(_PRIORITY, rest)
    if m:
        fields["priority"] = 1 if m[1].lower() == "high" else 3

    m, rest = _cut(_CATEGORY, rest)
    if m:
        name = m[1].lower()
        fields["category"] = CATEGORY_ALIASES.get(name, name)

    span = None  # "for an hour": how long it takes, read before "in 5m" so the two never mix up
    if "estimated_minutes" not in fields:
        m, rest = _cut(_FOR_LENGTH, rest)
        if m:
            span = span_minutes(m)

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
        due, rest = _parse_when(rest, now)

    if span is None and "estimated_minutes" not in fields and not anchor_word:
        m = _BARE_LENGTH.search(rest)  # "in 5m" is already gone, so what's left is a length
        if m:
            span = span_minutes(m)
            if not rest[m.end():].strip(" .,;!?"):  # "bike ride 1h" -> "bike ride", but "a 5m run" stays
                rest = rest[:m.start()]

    title = re.sub(r"\s+([.,;!?])", r"\1", " ".join(rest.split())).strip(" .,;")  # "ride ." -> "ride"
    if not title and anchor_word:
        title = anchor_word.capitalize()
    if not title:
        raise ValueError("Add a title too, for example: Feed cats ~3m !leave")
    minutes = span
    if minutes is None and "estimated_minutes" not in fields:
        m = _LENGTH.search(rest)
        if m:
            minutes = _LENGTH_WORDS[m[1].lower()] if m[1] else int(m[2]) * (60 if m[3].lower().startswith(("h")) else 1)
            minutes = min(max(minutes, 1), 480)
    return Capture(title, due, fields, anchor_word, split, minutes)
