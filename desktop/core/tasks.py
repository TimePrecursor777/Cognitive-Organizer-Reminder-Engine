"""Tasks: things to do that aren't on your calendar (chores, assignments, study).

The "smart program" parts live here, with no AI needed yet:
- suggest_steps(): splits a big task into dated steps before its deadline.
- reminders_for_task(): when to nudge you about a task.
- group_tasks(): sorts tasks into Overdue / Today / Upcoming / Someday for the panel.
A local LLM (Ollama) can later make suggest_steps() smarter.
"""
import re
from datetime import datetime, time, timedelta

from .models import Event, Reminder, Task

DEFAULT_DUE_TIME = time(17, 0)  # a date with no time means 5 PM
REMIND_AT = time(9, 0)
DAYS_BEFORE = 3  # daily "N days left" reminders for this many days before the due date

# Each template step is (title, how far through the time before the deadline it should be done).
TEMPLATES = {
    "writing": (r"\b(essay|report|assignment|paper|project|thesis|presentation|write|lab)s?\b", [
        ("Read the brief and make a plan", 0.10),
        ("Research and gather notes", 0.35),
        ("Write the first draft", 0.70),
        ("Edit, proofread and check the brief", 0.90),
    ]),
    "exam": (r"\b(exam|test|quiz|revise|revision|study)s?\b", [
        ("List every topic to cover", 0.05),
        ("First study session", 0.35),
        ("Practice questions or past papers", 0.65),
        ("Final review of weak spots", 0.90),
    ]),
    "generic": (r"", [
        ("Get started", 0.15),
        ("Halfway check", 0.50),
        ("Finish and double-check", 0.90),
    ]),
}
MIN_DAYS_FOR_STEPS = 3


WEEKDAYS = {
    "mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1, "wed": 2, "wednesday": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3, "fri": 4, "friday": 4,
    "sat": 5, "saturday": 5, "sun": 6, "sunday": 6,
}
MAX_YEARS_AHEAD = 10
_TIME_SUFFIX = re.compile(r"[ t](\d{1,2}):(\d{2})$")
_DAY_MONTH_YEAR = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})(?:[/.\-](\d{2}|\d{4}))?$")


def parse_due(text: str, now: datetime) -> datetime | None:
    """Understand the ways you'd type a date. Returns None if empty.

    Day comes before month (New Zealand style):
      5/12  5/12/26  05/12/2026   (no year = the next 5 December; 26 = 2026)
      today  tomorrow  friday  next monday   (a weekday means its next occurrence)
      2026-12-05
    Add a time if you like: "5/12 14:30". A date with no time means 5 PM.
    """
    text = (text or "").strip().lower()
    if not text:
        return None
    tz = now.tzinfo
    today = now.date()
    hint = "Try 5/12, 5/12/26, friday, tomorrow or 2026-12-05."
    bad = ValueError(f"Couldn't understand the date '{text}'. {hint}")

    when = DEFAULT_DUE_TIME
    m = _TIME_SUFFIX.search(text)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2))
        if hour > 23 or minute > 59:
            raise ValueError(f"'{m.group(1)}:{m.group(2)}' isn't a real time of day.")
        when, text = time(hour, minute), text[:m.start()].strip()

    day = None
    words = text.removeprefix("next ").strip()
    if text in ("today", "tomorrow"):
        day = today + timedelta(days=1 if text == "tomorrow" else 0)
    elif words in WEEKDAYS:
        ahead = (WEEKDAYS[words] - today.weekday()) % 7 or 7
        day = today + timedelta(days=ahead)
    elif m2 := _DAY_MONTH_YEAR.match(text):
        d, mo, yr = int(m2.group(1)), int(m2.group(2)), m2.group(3)
        try:
            if yr is None:
                day = datetime(today.year, mo, d).date()
                if day < today:
                    day = datetime(today.year + 1, mo, d).date()
            else:
                day = datetime(2000 + int(yr) if len(yr) == 2 else int(yr), mo, d).date()
        except ValueError:
            raise ValueError(f"'{text}' isn't a real date (day/month/year, for example 5/12/26).")
    else:
        try:
            iso = datetime.fromisoformat(text.replace(" ", "t")) if re.match(r"^\d{4}-\d{2}-\d{2}$", text) else None
        except ValueError:
            iso = None
        if iso is None:
            raise bad
        day = iso.date()

    if not (today.year - 1 <= day.year <= today.year + MAX_YEARS_AHEAD):
        raise ValueError(f"The year {day.year} looks wrong. Check the date '{text}'.")
    return datetime.combine(day, when, tzinfo=tz)


def suggest_steps(title: str, due: datetime, now: datetime) -> list[tuple[str, datetime]]:
    """Steps (title, due) spread between now and the deadline. Empty if there's no room."""
    total = due - now
    if total < timedelta(days=MIN_DAYS_FOR_STEPS):
        return []
    lowered = title.lower()
    steps = TEMPLATES["generic"][1]
    for name in ("exam", "writing"):  # exam wins if both words appear, e.g. "study for essay exam"
        pattern, template = TEMPLATES[name]
        if re.search(pattern, lowered):
            steps = template
            break
    out, previous = [], now
    for step_title, fraction in steps:
        at = now + total * fraction
        at = datetime.combine(at.date(), DEFAULT_DUE_TIME, tzinfo=at.tzinfo)  # land on 5 PM
        at = min(max(at, previous), due)
        out.append((step_title, at))
        previous = at
    return out


def _pseudo_event(task: Task) -> Event:
    return Event(f"task-{task.id}", task.title, task.due, task.due)


def reminders_for_task(task: Task, parent: Task | None = None) -> list[Reminder]:
    """Nudges for one task. Steps get a single morning-of reminder; main tasks get a countdown."""
    if task.done or task.archived or task.due is None:
        return []
    ev = _pseudo_event(task)
    tz = task.due.tzinfo
    out = []

    def at(day, t=REMIND_AT):
        return datetime.combine(day, t, tzinfo=tz)

    if task.category == "reminder":  # a plain "remind me at 7pm" (e.g. said to Buster): one nudge, on time
        return [Reminder(ev, task.due, "reminder", f"Reminder: {task.title}")]
    if task.parent_id is not None:
        name = f"Step for {parent.title}: {task.title}" if parent else f"Step: {task.title}"
        return [Reminder(ev, at(task.due.date()), "step-due", f"{name} (due today)")]
    for days in range(DAYS_BEFORE, 0, -1):
        out.append(Reminder(ev, at(task.due.date() - timedelta(days=days)), "daily-countdown",
                            f"{task.title}: {days} day{'s' if days != 1 else ''} left"))
    out.append(Reminder(ev, at(task.due.date()), "due-today", f"Due today: {task.title}"))
    one_hour = task.due - timedelta(hours=1)
    if one_hour.date() == task.due.date() and one_hour > at(task.due.date()):
        out.append(Reminder(ev, one_hour, "soon", f"{task.title} is due in 1 h"))
    return out


def reminders_for_tasks(tasks: list[Task]) -> list[Reminder]:
    by_id = {t.id: t for t in tasks}
    out = []
    for t in tasks:
        out.extend(reminders_for_task(t, by_id.get(t.parent_id)))
    return out


def group_tasks(tasks: list[Task], now: datetime) -> dict[str, list[Task]]:
    """Overdue / Today / Upcoming / Someday, for tasks that aren't done or archived."""
    groups: dict[str, list[Task]] = {"overdue": [], "today": [], "upcoming": [], "someday": []}
    local_today = now.astimezone().date() if now.tzinfo else now.date()
    for t in tasks:
        if t.done or t.archived:
            continue
        if t.due is None:
            groups["someday"].append(t)
        elif t.due < now:
            groups["overdue"].append(t)
        elif t.due.astimezone(now.tzinfo).date() == local_today:
            groups["today"].append(t)
        else:
            groups["upcoming"].append(t)
    return groups
