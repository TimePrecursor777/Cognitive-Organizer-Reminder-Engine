"""Schedule check: find events that overlap or are too close together.

All-day events are ignored, since they don't take up a slot in your day.
Change MIN_GAP to tune what counts as "too close".
"""
from dataclasses import dataclass
from datetime import datetime, timedelta

from .models import Event

MIN_GAP = timedelta(minutes=15)


@dataclass(frozen=True)
class Issue:
    kind: str  # "overlap" or "tight"
    first: Event
    second: Event
    amount: timedelta  # how long they overlap, or how big the gap is


def find_issues(events: list[Event], min_gap: timedelta = MIN_GAP) -> list[Issue]:
    timed = sorted((e for e in events if not e.all_day), key=lambda e: (e.start, e.end))
    issues: list[Issue] = []
    for i, a in enumerate(timed):
        for b in timed[i + 1:]:
            if b.start >= a.end + min_gap:
                break  # sorted by start, so nothing later can clash with `a`
            if b.start < a.end:
                issues.append(Issue("overlap", a, b, min(a.end, b.end) - b.start))
            else:
                issues.append(Issue("tight", a, b, b.start - a.end))
    return sorted(issues, key=lambda x: (x.second.start, x.first.start))


def _mins(delta: timedelta) -> str:
    m = round(delta.total_seconds() / 60)
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min" if m % 60 else f"{m // 60} h"


def _when(e: Event) -> str:
    s, f = e.start.astimezone(), e.end.astimezone()
    return f"{s:%a %d %b %H:%M}-{f:%H:%M}"


def describe(issue: Issue) -> str:
    a, b = issue.first, issue.second
    if issue.kind == "overlap":
        head = f"OVERLAP ({_mins(issue.amount)})"
    else:
        head = f"TOO CLOSE ({_mins(issue.amount)} between them)"
    return f"{head}\n    {a.title}  {_when(a)}\n    {b.title}  {_when(b)}"


def issues_since(events: list[Event], now: datetime, min_gap: timedelta = MIN_GAP) -> list[Issue]:
    """Only issues involving events that haven't finished yet."""
    return find_issues([e for e in events if e.end > now], min_gap)
