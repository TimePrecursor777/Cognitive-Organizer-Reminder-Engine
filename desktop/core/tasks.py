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


def parse_due(text: str, now: datetime) -> datetime | None:
    """Understand '2026-12-01', '2026-12-01 14:30', 'today', 'tomorrow'. Returns None if empty."""
    text = (text or "").strip().lower()
    if not text:
        return None
    tz = now.tzinfo
    if text in ("today", "tomorrow"):
        day = now.date() + timedelta(days=1 if text == "tomorrow" else 0)
        return datetime.combine(day, DEFAULT_DUE_TIME, tzinfo=tz)
    try:
        value = datetime.fromisoformat(text.replace(" ", "T"))
    except ValueError:
        raise ValueError(f"Couldn't understand the date '{text}'. Use YYYY-MM-DD or YYYY-MM-DD HH:MM.")
    if len(text) <= 10:  # date only
        value = datetime.combine(value.date(), DEFAULT_DUE_TIME)
    return value if value.tzinfo else value.replace(tzinfo=tz)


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
    if task.done or task.due is None:
        return []
    ev = _pseudo_event(task)
    tz = task.due.tzinfo
    out = []

    def at(day, t=REMIND_AT):
        return datetime.combine(day, t, tzinfo=tz)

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
    """Overdue / Today / Upcoming / Someday, for tasks that aren't done."""
    groups: dict[str, list[Task]] = {"overdue": [], "today": [], "upcoming": [], "someday": []}
    local_today = now.astimezone().date() if now.tzinfo else now.date()
    for t in tasks:
        if t.done:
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
