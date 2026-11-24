"""Command-line tool.

    python -m core login      sign in to Google (opens your browser once)
    python -m core sync       download the next 14 days of events
    python -m core upcoming   list upcoming reminders
    python -m core next       show the next event and its countdown
    python -m core check      find events that overlap or are too close together
    python -m core panel      open the control panel in your browser
    python -m core tray       run in the background with a tray icon and pop-up reminders
    python -m core overlay    preview the "time to leave" card
    python -m core autostart  on | off | status: start the tray app when Windows starts
    python -m core task       add / list / done / archive / delete tasks (things not on your calendar)
    python -m core now        what to do next and when to leave
    python -m core bus        BUSIT timetable: update | stops | next | plan
    python -m core capture    quick add with tags: Feed cats ~3m !leave #chore
    python -m core routine    add / list / delete daily routines
    python -m core setting    show or change a setting (walk buffer, etc.)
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


def cmd_overlay(args):
    """Show a sample "time to leave" card for a few seconds, so you can see what it looks like."""
    import time

    from . import overlay
    now = _now()
    cards = overlay.Overlay()
    if not cards.start():
        raise ValueError("Couldn't open the card window (tkinter missing?). CORE will use normal pop-ups instead.")
    cards.show(overlay.Card("headsup", "Leave in 10 min", "Bus 3 leaves at " + (now + timedelta(minutes=18)).strftime("%H:%M"),
                            now + timedelta(minutes=10), "Out the door in", "OK", 12))
    time.sleep(13)
    cards.show(overlay.Card("leave", "Time to go", "Bus 3 leaves at " + (now + timedelta(minutes=8)).strftime("%H:%M"),
                            now + timedelta(minutes=8), "Bus 3 leaves in", "I'm going", 12))
    time.sleep(13)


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
        task_id = add_task(
            store, args.arg, args.due or "", args.split, now,
            priority=args.priority, estimated_minutes=args.minutes, category=args.category,
            departure_blocker=args.blocker, location_context=args.location, is_anchor=args.anchor)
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
                    extra = f"  ~{t.estimated_minutes}m" + ("  !leave" if t.departure_blocker else "")
                    print(f"{step}[{t.id}] {t.title}{due}{extra}")
    else:
        if not (args.arg or "").isdigit():
            raise ValueError(f"Say which task number: task {args.action} 3  (numbers are in `task list`).")
        task_id = int(args.arg)
        actions = {
            "done": (lambda: store.set_task_done(task_id, True, now), "Marked done."),
            "undone": (lambda: store.set_task_done(task_id, False, now), "Marked not done."),
            "archive": (lambda: store.set_task_archived(task_id, True, now), "Archived."),
            "delete": (lambda: store.delete_task(task_id), "Deleted."),
        }
        run, message = actions[args.action]
        print(message if run() else f"No task with number {task_id}.")


def cmd_now(_args):
    from . import runway
    store = Store(db_path())
    now = _now()
    r = runway.compute(store.tasks(), store.events(), now, store.walk_buffer_minutes())
    print(r.label)
    if r.anchor:
        print(f"Departure: {r.anchor.title} at {r.anchor.at.astimezone():%a %H:%M}; "
              f"out the door by {r.door.astimezone():%H:%M}; prep {r.prep_minutes}m")
    if r.warning:
        print(r.warning)
    print("Do next:", f"{r.top.title} [{r.top.estimated_minutes}m]" if r.top else "nothing")


def cmd_capture(args):
    from .panel import capture_task
    store = Store(db_path())
    text, answers = " ".join(args.text), {}
    while True:
        result = capture_task(store, text, _now(), answers)
        if not result.needs:
            break
        for need in result.needs:
            reply = input(need["question"] + " ").strip()
            if not reply.isdigit():
                raise ValueError("Please answer with a number of minutes.")
            answers[need["place"]] = int(reply)
    print("Added:", result.summary)


def _timetable():
    from . import gtfs
    from .config import gtfs_path
    tt = gtfs.Timetable(gtfs_path())
    if not tt.is_loaded():
        raise ValueError("No bus timetable yet. Run: python -m core bus update")
    return tt


def _resolve_stop(tt, text: str) -> tuple[str, str]:
    matches = tt.find_stops(text, 8)
    exact = [m for m in matches if m[0] == text or m[2] == text]
    if len(exact) == 1:
        matches = exact
    if not matches:
        raise ValueError(f"No bus stop matches '{text}'. Try part of the street name, or `bus stops <words>`.")
    if len(matches) > 1:
        lines = "\n".join(f"  {sid}  {name}" for sid, name, _ in matches)
        raise ValueError(f"'{text}' matches several stops. Use the stop number (the first column):\n{lines}")
    return matches[0][0], matches[0][1]


def cmd_bus(args):
    from . import gtfs
    from .config import gtfs_path
    if args.action == "update":
        import tempfile
        if args.arg:
            counts = gtfs.import_zip(args.arg, gtfs_path())
        else:
            with tempfile.TemporaryDirectory() as tmp:
                dest = f"{tmp}/busit.zip"
                print("Downloading the BUSIT timetable from Waikato Regional Council...")
                gtfs.download(gtfs.BUSIT_URL, dest)
                counts = gtfs.import_zip(dest, gtfs_path())
        print(f"Loaded {counts['stops']} stops, {counts['routes']} routes and {counts['trips']} trips.")
        return
    if args.action == "home":
        store = Store(db_path())
        tt = _timetable()
        sid, name = _resolve_stop(tt, args.arg or "")
        store.set_setting("home_stop", sid)
        print(f"Home bus stop set to: {name} ({sid}).")
        return
    if args.action == "dest":
        if not (args.arg and args.name):
            raise ValueError("Use: bus dest <name> <stop> --walk 10   (for example: bus dest wintec 2124 --walk 10)")
        store = Store(db_path())
        tt = _timetable()
        sid, stop_name = _resolve_stop(tt, args.name)
        store.set_destination(args.arg, sid, args.walk)
        print(f"'{args.arg.lower()}': get off at {stop_name}, then a {args.walk} minute walk. "
              f"Now `@{args.arg.lower()} 9am` finds your bus.")
        return
    tt = _timetable()
    now = _now()
    if args.action == "stops":
        found = tt.find_stops(args.arg or "", 20)
        for sid, name, _ in found:
            print(f"{sid}  {name}")
        if not found:
            print("No stops found.")
    elif args.action == "next":
        sid, name = _resolve_stop(tt, args.arg or "")
        print(f"Next buses from {name}:")
        deps = tt.departures(sid, now, limit=args.limit, route=args.route)
        for d in deps:
            print(f"  {d.at:%a %H:%M}  route {d.route}  {d.headsign}")
        if not deps:
            print("  none found (the timetable may have ended; try `bus update`).")
    elif args.action == "plan":
        if not (args.arg and args.to and args.arrive_by):
            raise ValueError("Use: bus plan <from stop> --to <stop> --arrive-by 9:00")
        a, a_name = _resolve_stop(tt, args.arg)
        b, b_name = _resolve_stop(tt, args.to)
        hh, mm = (int(x) for x in args.arrive_by.split(":"))
        arrive_by = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if arrive_by <= now:
            arrive_by += timedelta(days=1)
        j = tt.plan(a, b, arrive_by, not_before=now)
        if not j:
            print("No direct bus gets you there in time (changes between buses aren't planned yet).")
        else:
            print(f"Take route {j.route} ({j.headsign}) from {a_name}")
            print(f"  leaves {j.leaves:%a %H:%M}, arrives {j.arrives:%H:%M} at {b_name}")
            print("  (scheduled times; live bus positions aren't available)")


def cmd_ai(_args):
    from . import smart
    store = Store(db_path())
    client = smart.get_client(store)
    if client.available():
        print(f"Local AI is ready ({client.model}). Plain sentences like \"deliver metal before my 4pm\" will work.")
    else:
        print(f"Local AI isn't ready. Install Ollama from https://ollama.com, then run: ollama pull {client.model}\n"
              "Until then CORE saves plain sentences as ordinary tasks and still understands tags.")


def cmd_routine(args):
    store = Store(db_path())
    if args.action == "add":
        if not args.arg:
            raise ValueError('Give the routine a name, for example: routine add "Feed cats" --time 07:30 --minutes 3 --blocker')
        rid = store.add_routine(args.arg, args.time, category=args.category, estimated_minutes=args.minutes,
                                departure_blocker=args.blocker, location_context=args.location,
                                weekdays=args.weekdays)
        print(f"Added routine {rid}: {args.arg} at {args.time}.")
    elif args.action == "list":
        rs = store.routines()
        if not rs:
            print('No routines. Add one with: routine add "Feed cats" --time 07:30')
        for r in rs:
            days = r.weekdays or "every day"
            print(f"[{r.id}] {r.trigger_time}  {r.title}  ~{r.estimated_minutes}m  ({days})")
    else:
        if not (args.arg or "").isdigit():
            raise ValueError("Say which routine number: routine delete 2")
        print("Deleted." if store.delete_routine(int(args.arg)) else "No routine with that number.")


def cmd_setting(args):
    store = Store(db_path())
    if args.value is None:
        print(f"{args.key} = {store.get_setting(args.key)}")
    else:
        store.set_setting(args.key, args.value)
        print(f"{args.key} = {args.value}")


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
        store.generate_routine_tasks(now)
        notifier.fire_due(store, last_check, now,
                          lambda r: print(f"\a{now:%H:%M}  REMINDER: {r.message}"))
        last_check = now
        _time.sleep(20)


def main(argv=None):
    p = argparse.ArgumentParser(prog="core", description="CORE desktop program")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("login").set_defaults(func=cmd_login)
    s = sub.add_parser("sync"); s.add_argument("--days", type=int, default=90); s.set_defaults(func=cmd_sync)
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
    sub.add_parser("overlay").set_defaults(func=cmd_overlay)
    t = sub.add_parser("tray")
    t.add_argument("--port", type=int, default=8765)
    t.add_argument("--sync-minutes", type=int, default=5)
    t.set_defaults(func=cmd_tray)
    a = sub.add_parser("autostart")
    a.add_argument("action", choices=["on", "off", "status"])
    a.set_defaults(func=cmd_autostart)
    tk = sub.add_parser("task")
    tk.add_argument("action", choices=["add", "list", "done", "undone", "archive", "delete"])
    tk.add_argument("arg", nargs="?", help="add: the task name. done / delete: the task number")
    tk.add_argument("--due", help="e.g. 5/12, 5/12/26, friday, tomorrow, 2026-12-05, optionally with a time like \"5/12 14:30\" (a date alone means 5 PM)")
    tk.add_argument("--split", action="store_true", help="split a big task into steps before its due date")
    tk.add_argument("--priority", type=int, default=2, choices=[1, 2, 3], help="1 high, 2 normal, 3 low")
    tk.add_argument("--minutes", type=int, default=5, help="how long it takes (default 5)")
    tk.add_argument("--category", default="general")
    tk.add_argument("--blocker", action="store_true", help="must be finished before you leave home")
    tk.add_argument("--location", default="anywhere", choices=["home_only", "anywhere", "on_the_go"])
    tk.add_argument("--anchor", action="store_true", help="a hard departure like a bus or appointment")
    tk.set_defaults(func=cmd_task)
    bs = sub.add_parser("bus", help="bus timetable: update | stops | next | plan | home | dest")
    bs.add_argument("action", choices=["update", "stops", "next", "plan", "home", "dest"])
    bs.add_argument("arg", nargs="?", help="update: a downloaded timetable zip (optional). stops: words. next / plan: the stop")
    bs.add_argument("name", nargs="?", help="dest: the stop you get off at")
    bs.add_argument("--walk", type=int, default=10, help="dest: minutes to walk from that stop to the door")
    bs.add_argument("--to", help="plan: where you are going (a stop)")
    bs.add_argument("--arrive-by", help="plan: HH:MM you must arrive by")
    bs.add_argument("--route", help="next: only this route, e.g. 21")
    bs.add_argument("--limit", type=int, default=5)
    bs.set_defaults(func=cmd_bus)
    sub.add_parser("ai", help="check that the local AI is installed").set_defaults(func=cmd_ai)
    sub.add_parser("now", help="what to do next, and how long until you must leave").set_defaults(func=cmd_now)
    cp = sub.add_parser("capture", help='quick add, e.g. capture Feed cats ~3m !leave #chore')
    cp.add_argument("text", nargs="+")
    cp.set_defaults(func=cmd_capture)
    rt = sub.add_parser("routine")
    rt.add_argument("action", choices=["add", "list", "delete"])
    rt.add_argument("arg", nargs="?", help="add: the name. delete: the routine number")
    rt.add_argument("--time", default="08:00", help="HH:MM the task appears each day")
    rt.add_argument("--weekdays", default="", help="e.g. 0,1,2,3,4 for Mon-Fri; empty = every day")
    rt.add_argument("--minutes", type=int, default=5)
    rt.add_argument("--category", default="general")
    rt.add_argument("--blocker", action="store_true")
    rt.add_argument("--location", default="anywhere", choices=["home_only", "anywhere", "on_the_go"])
    rt.set_defaults(func=cmd_routine)
    st = sub.add_parser("setting")
    st.add_argument("key", help="e.g. default_walk_buffer_minutes")
    st.add_argument("value", nargs="?", help="leave out to just show the current value")
    st.set_defaults(func=cmd_setting)
    w = sub.add_parser("watch")
    w.add_argument("--days", type=int, default=90)
    w.add_argument("--sync-minutes", type=int, default=5)
    w.set_defaults(func=cmd_watch)
    args = p.parse_args(argv)
    if args.cmd is None:  # `python -m core` on its own opens the control panel
        args = p.parse_args(["panel"])
    try:
        args.func(args)
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
