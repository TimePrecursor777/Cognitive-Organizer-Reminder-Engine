"""Command-line tool.

    python -m core login      sign in to Google (opens your browser once)
    python -m core sync       download the next 14 days of events
    python -m core upcoming   list upcoming reminders
    python -m core next       show the next event and its countdown
    python -m core check      find events that overlap or are too close together
    python -m core panel      open the control panel in your browser
    python -m core tray       run in the background with a tray icon and pop-up reminders
    python -m core autostart  on | off | status: start the tray app when Windows starts
    python -m core task       add / list / done / delete tasks (things not on your calendar)
    python -m core watch      keep running: sync every 5 min and print reminders when due
"""
import argparse
import sys
import time as _time
from datetime import datetime, timedelta

from . import notifier, rules, schedule, tasks
from .config import data_dir, db_path
from .store import Store


def _now() -> datetime:
    return datetime.now().astimezone()


def cmd_login(_args):
    from .gcal import get_credentials
    get_credentials()
    print("Signed in. Your sign-in is saved in", data_dir())


def cmd_sync(args, store=None):
    from .gcal import fetch_events
    store = store or Store(db_path())
    events = fetch_events(days_ahead=args.days)
    store.replace_events(events)
    print(f"Synced {len(events)} events for the next {args.days} days.")
    return store


def cmd_upcoming(args):
    store = Store(db_path())
    now = _now()
    rs = rules.upcoming_reminders(store.events(), now)[: args.limit]
    if not rs:
        print("No upcoming reminders. Try `python -m core sync` first.")
    for r in rs:
        print(f"{r.at:%a %d %b %H:%M}  [{r.kind:<15}] {r.message}")


def ring_bar(fraction: float, leds: int = 24) -> str:
    lit = round(fraction * leds)
    return "[" + "#" * lit + "." * (leds - lit) + "]"


def cmd_next(_args):
    store = Store(db_path())
    now = _now()
    ev = rules.next_event(store.events(), now)
    if not ev:
        print("Nothing coming up.")
        return
    left = ev.start - now
    frac = rules.countdown_fraction(ev, now)
    mins = int(left.total_seconds() // 60)
    print(f"Next: {ev.title} at {ev.start.astimezone():%a %d %b %H:%M} ({mins // 60} h {mins % 60} min away)")
    print(f"Ring: {ring_bar(frac)}")


def cmd_check(args):
    store = Store(db_path())
    gap = timedelta(minutes=args.gap)
    issues = schedule.issues_since(store.events(), _now(), gap)
    if not issues:
        print(f"All clear: no overlaps, and nothing closer than {args.gap} min apart.")
        return
    print(f"Found {len(issues)} thing(s) to look at:\n")
    for issue in issues:
        print(schedule.describe(issue))
        print()


def cmd_panel(args):
    from . import panel
    panel.run(port=args.port, open_browser=not args.no_browser, sync_minutes=args.sync_minutes)


def cmd_tray(args):
    from . import tray
    try:
        tray.run(port=args.port, sync_minutes=args.sync_minutes)
    except Exception:
        # With no console window (start-with-Windows) errors would vanish, so keep a log.
        import traceback
        log = data_dir() / "tray.log"
        log.write_text(f"{_now():%Y-%m-%d %H:%M}\n{traceback.format_exc()}", encoding="utf-8")
        raise


def cmd_autostart(args):
    from . import autostart
    if args.action == "on":
        path = autostart.enable()
        print(f"CORE will now start when you sign in to Windows.\n(File: {path})")
    elif args.action == "off":
        print("Removed. CORE will no longer start with Windows."
              if autostart.disable() else "It wasn't set to start with Windows.")
    else:
        print("Start with Windows: " + ("ON" if autostart.is_enabled() else "OFF"))


def cmd_task(args):
    store = Store(db_path())
    now = _now()
    if args.action == "add":
        if not args.arg:
            raise ValueError('Give the task a name, for example: task add "Essay" --due 2026-12-04 --split')
        from .panel import add_task
        task_id = add_task(store, args.arg, args.due or "", args.split, now)
        steps = [t for t in store.tasks() if t.parent_id == task_id]
        print(f"Added task {task_id}: {args.arg}")
        for t in steps:
            print(f"   step {t.id}: {t.title}  (by {t.due:%a %d %b})")
        if args.split and not steps:
            print("   (No steps added: needs a due date at least 3 days away.)")
    elif args.action == "list":
        groups = tasks.group_tasks(store.tasks(), now)
        titles = {"overdue": "OVERDUE", "today": "TODAY", "upcoming": "UPCOMING", "someday": "SOMEDAY"}
        if not any(groups.values()):
            print('No tasks. Add one with: task add "Essay" --due 2026-12-04')
        for name, items in groups.items():
            if items:
                print(titles[name])
                for t in items:
                    due = f"  (due {t.due:%a %d %b %H:%M})" if t.due else ""
                    step = "   - " if t.parent_id else "  "
                    print(f"{step}[{t.id}] {t.title}{due}")
    else:
        if not (args.arg or "").isdigit():
            raise ValueError(f"Say which task number: task {args.action} 3  (numbers are in `task list`).")
        task_id = int(args.arg)
        ok = (store.set_task_done(task_id, True, now) if args.action == "done"
              else store.delete_task(task_id))
        print(("Done." if args.action == "done" else "Deleted.") if ok else f"No task with number {task_id}.")


def cmd_watch(args):
    store = Store(db_path())
    last_sync = datetime.min.replace(tzinfo=_now().tzinfo)
    last_check = _now()
    print("Watching your calendar. Press Ctrl+C to stop.")
    while True:
        now = _now()
        if now - last_sync >= timedelta(minutes=args.sync_minutes):
            try:
                cmd_sync(args, store)
            except Exception as exc:  # keep going offline with the local copy
                print(f"Sync failed ({exc}); using saved events.")
            last_sync = now
        notifier.fire_due(store, last_check, now,
                          lambda r: print(f"\a{now:%H:%M}  REMINDER: {r.message}"))
        last_check = now
        _time.sleep(20)


def main(argv=None):
    p = argparse.ArgumentParser(prog="core", description="CORE desktop program")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login").set_defaults(func=cmd_login)
    s = sub.add_parser("sync"); s.add_argument("--days", type=int, default=14); s.set_defaults(func=cmd_sync)
    u = sub.add_parser("upcoming"); u.add_argument("--limit", type=int, default=20); u.set_defaults(func=cmd_upcoming)
    sub.add_parser("next").set_defaults(func=cmd_next)
    c = sub.add_parser("check")
    c.add_argument("--gap", type=int, default=int(schedule.MIN_GAP.total_seconds() // 60),
                   help="minimum minutes between events (default 15)")
    c.set_defaults(func=cmd_check)
    pn = sub.add_parser("panel")
    pn.add_argument("--port", type=int, default=8765)
    pn.add_argument("--no-browser", action="store_true", help="don't open the browser automatically")
    pn.add_argument("--sync-minutes", type=int, default=5, help="auto-sync interval; 0 turns it off")
    pn.set_defaults(func=cmd_panel)
    t = sub.add_parser("tray")
    t.add_argument("--port", type=int, default=8765)
    t.add_argument("--sync-minutes", type=int, default=5)
    t.set_defaults(func=cmd_tray)
    a = sub.add_parser("autostart")
    a.add_argument("action", choices=["on", "off", "status"])
    a.set_defaults(func=cmd_autostart)
    tk = sub.add_parser("task")
    tk.add_argument("action", choices=["add", "list", "done", "delete"])
    tk.add_argument("arg", nargs="?", help="add: the task name. done / delete: the task number")
    tk.add_argument("--due", help="YYYY-MM-DD or YYYY-MM-DD HH:MM (a date alone means 5 PM)")
    tk.add_argument("--split", action="store_true", help="split a big task into steps before its due date")
    tk.set_defaults(func=cmd_task)
    w = sub.add_parser("watch")
    w.add_argument("--days", type=int, default=14)
    w.add_argument("--sync-minutes", type=int, default=5)
    w.set_defaults(func=cmd_watch)
    args = p.parse_args(argv)
    try:
        args.func(args)
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
