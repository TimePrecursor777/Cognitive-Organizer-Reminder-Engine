import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

import pytest  # noqa: E402

from core import tasks  # noqa: E402
from core.models import Task  # noqa: E402
from core.store import Store  # noqa: E402

TZ = timezone(timedelta(hours=13))
NOW = datetime(2026, 11, 20, 15, 0, tzinfo=TZ)


def task(id, title="T", due=None, parent=None, done=False):
    return Task(id, title, due, parent, done, NOW)


# ---- parsing ----

def test_parse_due_formats():
    assert tasks.parse_due("2026-12-01", NOW) == datetime(2026, 12, 1, 17, 0, tzinfo=TZ)
    assert tasks.parse_due("2026-12-01 14:30", NOW) == datetime(2026, 12, 1, 14, 30, tzinfo=TZ)
    assert tasks.parse_due("2026-12-01T14:30", NOW) == datetime(2026, 12, 1, 14, 30, tzinfo=TZ)
    assert tasks.parse_due("tomorrow", NOW) == datetime(2026, 11, 21, 17, 0, tzinfo=TZ)
    assert tasks.parse_due("today", NOW) == datetime(2026, 11, 20, 17, 0, tzinfo=TZ)
    assert tasks.parse_due("", NOW) is None


def test_parse_due_rejects_nonsense():
    for bad in ("next blursday", "monkey", "5/12/26/1", "abc", "111111-02-11 11:11"):
        with pytest.raises(ValueError):
            tasks.parse_due(bad, NOW)


def test_day_month_year_new_zealand_order():
    # NOW is Fri 20 Nov 2026
    assert tasks.parse_due("5/12/26", NOW) == datetime(2026, 12, 5, 17, 0, tzinfo=TZ)
    assert tasks.parse_due("05/12/2026", NOW) == datetime(2026, 12, 5, 17, 0, tzinfo=TZ)
    assert tasks.parse_due("5.12.27", NOW) == datetime(2027, 12, 5, 17, 0, tzinfo=TZ)
    assert tasks.parse_due("2/11/26", NOW).month == 11  # 2 November, not 11 February


def test_two_digit_year_means_2000s():
    assert tasks.parse_due("1/3/27", NOW).year == 2027


def test_missing_year_means_next_occurrence():
    assert tasks.parse_due("5/12", NOW) == datetime(2026, 12, 5, 17, 0, tzinfo=TZ)
    assert tasks.parse_due("5/11", NOW) == datetime(2027, 11, 5, 17, 0, tzinfo=TZ)  # already passed this year
    assert tasks.parse_due("20/11", NOW) == datetime(2026, 11, 20, 17, 0, tzinfo=TZ)  # today still counts


def test_weekday_names_mean_the_next_one():
    assert tasks.parse_due("friday", NOW).date() == datetime(2026, 11, 27).date()  # today is Friday
    assert tasks.parse_due("next mon", NOW).date() == datetime(2026, 11, 23).date()
    assert tasks.parse_due("Sunday", NOW).date() == datetime(2026, 11, 22).date()


def test_time_can_follow_any_date_style():
    assert tasks.parse_due("5/12/26 14:30", NOW) == datetime(2026, 12, 5, 14, 30, tzinfo=TZ)
    assert tasks.parse_due("tomorrow 9:05", NOW) == datetime(2026, 11, 21, 9, 5, tzinfo=TZ)
    assert tasks.parse_due("friday 08:00", NOW).hour == 8
    with pytest.raises(ValueError):
        tasks.parse_due("5/12 25:00", NOW)


def test_impossible_and_far_away_dates_are_refused():
    with pytest.raises(ValueError, match="real date"):
        tasks.parse_due("31/02/26", NOW)
    with pytest.raises(ValueError, match="looks wrong"):
        tasks.parse_due("5/12/2099", NOW)
    with pytest.raises(ValueError, match="looks wrong"):
        tasks.parse_due("5/12/0026", NOW)


# ---- step planning ----

def test_steps_for_essay_are_ordered_and_before_deadline():
    due = NOW + timedelta(days=14)
    steps = tasks.suggest_steps("Chemistry essay", due, NOW)
    assert [s[0] for s in steps][0].startswith("Read the brief")
    assert len(steps) == 4
    dates = [d for _, d in steps]
    assert dates == sorted(dates) and all(NOW <= d <= due for d in dates)


def test_steps_for_exam_use_exam_template():
    steps = tasks.suggest_steps("Biology exam", NOW + timedelta(days=10), NOW)
    assert "Practice questions or past papers" in [s[0] for s in steps]


def test_exam_template_beats_writing_when_both_words_appear():
    steps = tasks.suggest_steps("Study for essay exam", NOW + timedelta(days=10), NOW)
    assert "Final review of weak spots" in [s[0] for s in steps]


def test_generic_steps_and_word_boundaries():
    steps = tasks.suggest_steps("Sort out flat deposit", NOW + timedelta(days=9), NOW)
    assert [s[0] for s in steps] == ["Get started", "Halfway check", "Finish and double-check"]
    # "contest" contains "test" but isn't an exam
    assert tasks.suggest_steps("Photo contest entry", NOW + timedelta(days=9), NOW)[0][0] == "Get started"


def test_no_steps_when_deadline_is_close():
    assert tasks.suggest_steps("Essay", NOW + timedelta(days=2), NOW) == []


# ---- reminders ----

def test_main_task_reminders():
    due = datetime(2026, 11, 30, 17, 0, tzinfo=TZ)
    rs = tasks.reminders_for_task(task(1, "Essay", due))
    assert [r.kind for r in rs] == ["daily-countdown"] * 3 + ["due-today", "soon"]
    assert rs[0].message == "Essay: 3 days left" and rs[2].message == "Essay: 1 day left"
    assert rs[-1].at == due - timedelta(hours=1)


def test_step_reminder_names_its_parent():
    parent = task(1, "Essay", datetime(2026, 11, 30, 17, 0, tzinfo=TZ))
    step = task(2, "Write the first draft", datetime(2026, 11, 25, 17, 0, tzinfo=TZ), parent=1)
    (r,) = tasks.reminders_for_task(step, parent)
    assert r.kind == "step-due" and "Essay" in r.message and r.at.hour == 9


def test_no_reminders_for_done_or_undated_tasks():
    assert tasks.reminders_for_task(task(1, due=None)) == []
    assert tasks.reminders_for_task(task(1, due=NOW + timedelta(days=5), done=True)) == []


def test_early_morning_due_time_skips_one_hour_nudge():
    rs = tasks.reminders_for_task(task(1, "Early", datetime(2026, 12, 1, 9, 30, tzinfo=TZ)))
    assert "soon" not in [r.kind for r in rs]


# ---- grouping ----

def test_group_tasks():
    ts = [task(1, due=NOW - timedelta(days=1)), task(2, due=NOW + timedelta(hours=2)),
          task(3, due=NOW + timedelta(days=3)), task(4, due=None), task(5, due=NOW, done=True)]
    g = tasks.group_tasks(ts, NOW)
    assert [t.id for t in g["overdue"]] == [1] and [t.id for t in g["today"]] == [2]
    assert [t.id for t in g["upcoming"]] == [3] and [t.id for t in g["someday"]] == [4]


# ---- store ----

def test_store_task_lifecycle(tmp_path):
    s = Store(tmp_path / "t.db")
    a = s.add_task("Essay", NOW + timedelta(days=9), NOW)
    b = s.add_task("Draft", NOW + timedelta(days=5), NOW, parent_id=a)
    c = s.add_task("Laundry", None, NOW)
    assert [t.id for t in s.tasks()] == [b, a, c]  # by due date, undated last
    assert s.set_task_done(c, True, NOW) and [t.id for t in s.tasks()] == [b, a]
    assert [t.id for t in s.tasks(include_done=True)][-1] == c
    assert s.set_task_done(c, False, NOW) and c in [t.id for t in s.tasks()]
    assert s.delete_task(a) and [t.id for t in s.tasks()] == [c]  # step deleted with its parent
    assert not s.delete_task(999) and not s.set_task_done(999, True, NOW)


def test_done_cascades_to_steps_but_undone_does_not(tmp_path):
    s = Store(tmp_path / "t.db")
    parent = s.add_task("Essay", NOW + timedelta(days=9), NOW)
    step = s.add_task("Draft", NOW + timedelta(days=5), NOW, parent_id=parent)
    s.set_task_done(parent, True, NOW)
    assert s.tasks() == []  # both done
    assert {t.id for t in s.tasks(include_done=True)} == {parent, step}
    s.set_task_done(parent, False, NOW)
    assert [t.id for t in s.tasks()] == [parent]  # the step stays done


def test_archive_hides_task_and_steps_and_restores(tmp_path):
    s = Store(tmp_path / "t.db")
    parent = s.add_task("Essay", NOW + timedelta(days=9), NOW)
    step = s.add_task("Draft", NOW + timedelta(days=5), NOW, parent_id=parent)
    other = s.add_task("Laundry", None, NOW)
    assert s.set_task_archived(parent, True, NOW)
    assert [t.id for t in s.tasks()] == [other]
    archived = s.tasks(include_archived=True)
    assert {t.id for t in archived if t.archived} == {parent, step}
    assert s.set_task_archived(parent, False, NOW)
    assert {t.id for t in s.tasks()} == {parent, step, other}
    assert not s.set_task_archived(999, True, NOW)


def test_archived_and_done_tasks_get_no_reminders_or_groups():
    due = NOW + timedelta(days=5)
    archived = Task(1, "A", due, None, False, NOW, archived=True)
    assert tasks.reminders_for_task(archived) == []
    assert tasks.group_tasks([archived], NOW)["upcoming"] == []


def test_old_database_without_archive_column_is_upgraded(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("""CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
        due TEXT, parent_id INTEGER, done_at TEXT, created TEXT NOT NULL);
        INSERT INTO tasks (title, created) VALUES ('Old task', '2026-11-20T10:00:00+13:00');""")
    conn.commit()
    conn.close()
    s = Store(path)
    (t,) = s.tasks()
    assert t.title == "Old task" and t.archived is False
    assert s.set_task_archived(t.id, True, NOW) and s.tasks() == []


def test_archived_tasks_are_purged_after_14_days(tmp_path):
    from datetime import timedelta
    s = Store(tmp_path / "t.db")
    old, fresh, live = s.add_task("Old", None, NOW), s.add_task("Fresh", None, NOW), s.add_task("Live", None, NOW)
    s.set_task_archived(old, True, NOW - timedelta(days=15))
    s.set_task_archived(fresh, True, NOW - timedelta(days=3))
    assert s.purge_archived(NOW) == 1
    assert {t.title for t in s.tasks(True, True)} == {"Fresh", "Live"}
    assert s.get_task(fresh).archived_at == NOW - timedelta(days=3)


def test_split_tag_makes_steps_when_there_is_room(tmp_path):
    from core import smart
    s = Store(tmp_path / "t.db")
    day = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][(NOW.weekday() + 5) % 7]  # 5 days away
    r = smart.capture(s, f"Chemistry essay !split on {day}", NOW)
    assert r.task_id and "split into" in r.summary
    assert any(t.parent_id == r.task_id for t in s.tasks())
    r2 = smart.capture(s, "Quick thing !split tomorrow", NOW)
    assert "not split" in r2.summary
    assert not any(t.parent_id == r2.task_id for t in s.tasks())


def test_reminder_category_gets_one_nudge_on_time():
    from datetime import datetime, timezone
    from core import tasks as tasks_mod
    from core.models import Task
    due = datetime(2026, 12, 21, 19, 0, tzinfo=timezone.utc)
    t = Task(id=1, title="Call Mum", due=due, parent_id=None, done=False, created=due, category="reminder")
    out = tasks_mod.reminders_for_task(t)
    assert [(r.at, r.message) for r in out] == [(due, "Reminder: Call Mum")]
