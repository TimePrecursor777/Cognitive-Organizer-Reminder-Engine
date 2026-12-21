"""Control panel: a small web page served from your own PC.

    python -m core panel

It only listens on 127.0.0.1, so nothing outside this computer can reach it.
The same server will later talk to the ESP32 desk device.
"""
import json
import sys
import threading
import webbrowser
from urllib.parse import unquote
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import rules, schedule, tasks
from . import runway as runway_mod
from .config import db_path
from .models import Event
from .store import ARCHIVE_DAYS, Store

DEFAULT_PORT = 8765
PAGE = Path(__file__).with_name("panel.html")
LEDS = 24
CSRF_HEADER = "X-CORE-Panel"


def _now() -> datetime:
    return datetime.now().astimezone()


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def done_key(reminder: rules.Reminder) -> str:
    return "done|" + rules.reminder_key(reminder)


def active_reminders(store: Store, now: datetime) -> list[rules.Reminder]:
    """The most recent reminder that has fired for each event still on, and not marked done."""
    latest: dict[str, rules.Reminder] = {}
    for event in store.events():
        if event.end <= now:
            continue
        fired = [r for r in rules.reminders_for(event) if r.at <= now]
        if fired:
            latest[event.id] = max(fired, key=lambda r: r.at)
    out = [r for r in latest.values() if not store.is_acknowledged(done_key(r))]
    return sorted(out, key=lambda r: r.event.start)


def _task_events(store: Store, now: datetime, within: timedelta = timedelta(hours=24)) -> list[Event]:
    """Tasks due in the next day, shaped like calendar events so "Next up" can count down to them."""
    return [Event(f"task-{t.id}", t.title, t.due, t.due + timedelta(minutes=max(t.estimated_minutes, 1)),
                  False, "task")
            for t in store.tasks() if t.due and now < t.due <= now + within and not t.parent_id]


def happening_now(store: Store, events: list[Event], now: datetime) -> dict | None:
    """What is going on right now: a calendar event in progress, or a task inside its own time window.
    (Focus shows this; things that haven't started yet belong to Next up.)"""
    current = [(e.start, e.end, e.title, "calendar") for e in events
               if not e.all_day and e.start <= now < e.end]
    current += [(t.due, t.due + timedelta(minutes=max(t.estimated_minutes, 1)), t.title, "task")
                for t in store.tasks() if t.due and not t.parent_id
                and t.due <= now < t.due + timedelta(minutes=max(t.estimated_minutes, 1))]
    if not current:
        return None
    start, end, title, source = sorted(current)[0]
    return {"title": title, "start": _iso(start), "end": _iso(end), "source": source,
            "minutes_left": max(1, int((end - now).total_seconds() // 60))}


def build_state(store: Store, now: datetime, min_gap: timedelta = schedule.MIN_GAP) -> dict:
    store.generate_routine_tasks(now)  # today's routine chores appear on first look
    store.purge_archived(now)  # archived tasks are deleted for good after 14 days
    events = store.events()
    issues = schedule.issues_since(events, now, min_gap)
    flags: dict[str, set[str]] = {}
    for issue in issues:
        for e in (issue.first, issue.second):
            flags.setdefault(e.id, set()).add(issue.kind)

    upcoming = events + _task_events(store, now)
    nxt = rules.next_event(upcoming, now)
    next_info = None
    if nxt:
        left = nxt.start - now
        later = sorted((e for e in upcoming if e is not nxt and e.start >= nxt.start and e.end > now),
                       key=lambda e: e.start)
        next_info = {
            "end": _iso(nxt.end),
            "location": nxt.location,
            "description": nxt.description[:140],
            "minutes_long": int((nxt.end - nxt.start).total_seconds() // 60),
            "after": {"title": later[0].title, "start": _iso(later[0].start)} if later else None,
            "source": "task" if nxt.calendar == "task" else "calendar",
            "title": nxt.title,
            "start": _iso(nxt.start),
            "minutes_left": int(left.total_seconds() // 60),
            "fraction": rules.countdown_fraction(nxt, now),
        }

    def ev(e):
        return {"id": e.id, "title": e.title, "start": _iso(e.start), "end": _iso(e.end), "all_day": e.all_day,
                "location": e.location, "description": e.description[:140]}

    return {
        "now": _iso(now),
        "leds": LEDS,
        "min_gap_minutes": int(min_gap.total_seconds() // 60),
        "next": next_info,
        "events": [dict(ev(e), flags=sorted(flags.get(e.id, ()))) for e in events if e.end > now],
        "issues": [
            {"kind": i.kind, "minutes": round(i.amount.total_seconds() / 60),
             "first": ev(i.first), "second": ev(i.second)}
            for i in issues
        ],
        "google": google_state(),
        "tasks": tasks_state(store, now),
        "runway": runway_state(store, events, now),
        "now": happening_now(store, events, now),
        "active": [
            {"key": rules.reminder_key(r), "message": r.message, "kind": r.kind,
             "at": _iso(r.at), "event": r.event.title}
            for r in active_reminders(store, now)
        ],
    }


def runway_state(store: Store, events, now: datetime) -> dict:
    r = runway_mod.compute(store.tasks(), events, now, store.walk_buffer_minutes())
    top = r.top
    return {
        "mode": r.mode, "label": r.label, "warning": r.warning,
        "anchor": r.anchor.title if r.anchor else None,
        "anchor_at": _iso(r.anchor.at) if r.anchor else None,
        "door": _iso(r.door) if r.door else None,
        "cutoff": _iso(r.cutoff) if r.cutoff else None,
        "prep_minutes": r.prep_minutes,
        "to_door_minutes": r.to_door_minutes,
        "top": {"title": top.title, "minutes": top.estimated_minutes} if top else None,
        "queue": [{"title": t.title, "minutes": t.estimated_minutes} for t in r.queue[:5]],
    }


def tasks_state(store: Store, now: datetime) -> dict:
    everything = store.tasks(include_done=True, include_archived=True)
    titles = {t.id: t.title for t in everything}

    def view(t):
        return {"id": t.id, "title": t.title, "due": _iso(t.due) if t.due else None,
                "parent_title": titles.get(t.parent_id), "priority": t.priority,
                "minutes": t.estimated_minutes, "category": t.category,
                "blocker": t.departure_blocker, "location": t.location_context,
                "anchor": t.is_anchor,
                "days_left": max(0, ARCHIVE_DAYS - (now - t.archived_at).days) if t.archived_at else None}

    groups = {name: [view(t) for t in items]
              for name, items in tasks.group_tasks([t for t in everything], now).items()}
    groups["done"] = [view(t) for t in everything if t.done and not t.archived]
    groups["archived"] = [view(t) for t in everything if t.archived]
    return groups


def calendar_state(store: Store, start: datetime, end: datetime) -> dict:
    """Events and dated tasks that fall between `start` and `end`, for the Calendar tab."""
    def ev(e):
        return {"id": e.id, "title": e.title, "start": _iso(e.start), "end": _iso(e.end), "all_day": e.all_day,
                "location": e.location, "description": e.description, "link": e.link}

    return {
        "events": [ev(e) for e in store.events() if e.start < end and e.end > start],
        "tasks": [{"id": t.id, "title": t.title, "due": _iso(t.due), "done": t.done,
                   "minutes": t.estimated_minutes}
                  for t in store.tasks(include_done=True) if t.due and start <= t.due < end],
    }


BULK_ACTIONS = ("done", "undone", "archive", "restore", "delete")


def bulk_task_action(store: Store, ids: list[int], action: str, now: datetime) -> int:
    """Apply one action to several tasks. Returns how many tasks were found."""
    if action not in BULK_ACTIONS:
        raise ValueError(f"Unknown action '{action}'.")
    changed = 0
    for task_id in ids:
        if action == "done":
            ok = store.set_task_done(task_id, True, now)
        elif action == "undone":
            ok = store.set_task_done(task_id, False, now)
        elif action == "archive":
            ok = store.set_task_archived(task_id, True, now)
        elif action == "restore":
            ok = store.set_task_done(task_id, False, now) & store.set_task_archived(task_id, False, now)
        else:
            ok = store.delete_task(task_id)
        changed += bool(ok)
    return changed


def add_task(store: Store, title: str, due_text: str, split: bool, now: datetime, **fields) -> int:
    """`fields` are the optional extras: priority, estimated_minutes, category,
    departure_blocker, location_context, is_anchor."""
    title = title.strip()
    if not title:
        raise ValueError("Give the task a name.")
    due = tasks.parse_due(due_text, now)
    task_id = store.add_task(title, due, now, **fields)
    if split and due:
        for step_title, step_due in tasks.suggest_steps(title, due, now):
            store.add_task(step_title, step_due, now, parent_id=task_id)
    return task_id


def capture_task(store: Store, text: str, now: datetime, answers=None, client=None):
    """Add a task from one line of text (tags or plain English). See smart.capture."""
    from . import smart
    return smart.capture(store, text, now, answers, client, ask_length=True)


def task_fields(body: dict) -> dict:
    """Pick the optional task fields out of a request body, ignoring anything else."""
    fields = {}
    if body.get("priority") not in (None, ""):
        fields["priority"] = int(body["priority"])
    if body.get("minutes") not in (None, ""):
        fields["estimated_minutes"] = int(body["minutes"])
    if body.get("category"):
        fields["category"] = str(body["category"])
    if body.get("location"):
        fields["location_context"] = str(body["location"])
    for key, name in (("blocker", "departure_blocker"), ("anchor", "is_anchor")):
        if body.get(key):
            fields[name] = True
    return fields


def sync_now(store: Store) -> int:
    """Download events from Google. Never opens the browser: if the sign-in has expired this raises
    gcal.SignInNeeded (after deleting the stale token.json), and the panel or tray asks you to sign in."""
    try:
        from .gcal import fetch_events
    except ModuleNotFoundError as exc:  # usually: CORE was started with the wrong Python
        raise RuntimeError(
            f"CORE is running with a Python that is missing '{exc.name}' ({sys.executable}). "
            "Start it with the Python from your .venv-core, or run: pip install -r desktop/requirements.txt"
        ) from exc
    events = fetch_events(interactive=False)
    store.replace_events(events)
    return len(events)


def google_state() -> dict:
    """Whether the panel should show the "Sign in to Google" banner."""
    from .gcal import status
    return {"signin_needed": status["needed"], "signing_in": status["signing_in"], "message": status["message"]}


def start_sign_in(db=None, on_done=None) -> bool:
    """Open the browser to sign in to Google again, in the background, then sync.

    Returns False if a sign-in window is already open. `on_done(error_or_None)` is called at the end.
    """
    from . import gcal
    if gcal.status["signing_in"]:
        return False
    gcal.status["signing_in"] = True  # so a second click straight away doesn't open a second window

    def work():
        error = None
        try:
            gcal.sign_in()
            sync_now(Store(db or db_path()))
        except Exception as exc:  # closed the browser, offline, no credentials.json...
            error = exc
            print(f"Google sign-in didn't finish ({exc}).")
        finally:
            gcal.status["signing_in"] = False
        if on_done:
            on_done(error)

    threading.Thread(target=work, daemon=True).start()
    return True


def _is_sign_in_needed(exc: Exception) -> bool:
    from .gcal import SignInNeeded  # gcal only loads the Google packages when it talks to Google
    return isinstance(exc, SignInNeeded)


def save_event_now(store: Store, body: dict) -> Event:
    """Validate the form, save it to Google Calendar, and mirror it locally so it shows straight away."""
    title = str(body.get("title", "")).strip()
    if not title:
        raise ValueError("Give the event a title.")
    try:
        start = datetime.fromisoformat(str(body.get("start", "")).replace("Z", "+00:00"))
        end = datetime.fromisoformat(str(body.get("end", "")).replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Pick a start and end time.") from None
    all_day = bool(body.get("all_day"))
    if all_day:  # whole dates: local midnight, like events synced from Google
        start, end = start.replace(tzinfo=None).astimezone(), end.replace(tzinfo=None).astimezone()
        end = max(end, start + timedelta(days=1))
    elif start.tzinfo is None or end.tzinfo is None:
        raise ValueError("Pick a start and end time.")
    elif end <= start:
        raise ValueError("The end has to be after the start.")
    try:
        from . import gcal
    except ModuleNotFoundError as exc:
        raise RuntimeError(f"CORE is missing '{exc.name}'; start it with the Python from your .venv-core.") from exc
    event = gcal.save_event(
        title, start, end, all_day, str(body.get("location", "")).strip()[:300],
        str(body.get("description", "")).strip()[:2000], str(body.get("id") or "") or None, interactive=False)
    store.upsert_event(event)
    return event


SETUP_PREFIXES = ("/api/routine/", "/api/setting", "/api/place/", "/api/bus/", "/api/maps")
SETTING_KEYS = {"default_walk_buffer_minutes": (0, 60), "bus_stop_cushion_minutes": (0, 30)}


def _timetable():
    from . import gtfs
    from .config import gtfs_path
    tt = gtfs.Timetable(gtfs_path())
    return tt if tt.is_loaded() else None


def _key_looks_right(key: str | None) -> bool:
    """Google API keys start with "AIza" and are 39 characters. Lets the panel warn about a wrong paste."""
    return bool(key) and key.startswith("AIza") and len(key) == 39 and " " not in key


def setup_state(store: Store, timetable=None) -> dict:
    """Everything the Routines and bus tab shows."""
    tt = timetable if timetable is not None else _timetable()

    def stop_name(sid: str) -> str:
        if tt is None:
            return sid
        row = tt.conn.execute("SELECT name FROM stops WHERE stop_id = ?", (sid,)).fetchone()
        return row[0] if row else sid

    home = store.get_setting("home_stop")
    return {
        "routines": [{"id": r.id, "title": r.title, "time": r.trigger_time, "minutes": r.estimated_minutes,
                      "weekdays": r.weekdays, "blocker": r.departure_blocker} for r in store.routines()],
        "settings": {"walk": store.walk_buffer_minutes(), "cushion": store.bus_cushion_minutes()},
        "maps": {"has_key": bool(store.get_setting("maps_api_key")), "key_ok": _key_looks_right(store.get_setting("maps_api_key")), "home": store.get_setting("home_address") or "",
                 "region": store.get_setting("maps_region_hint") or ""},
        "bus": {"loaded": tt is not None,
                "home": {"id": home, "name": stop_name(home)} if home else None,
                "destinations": [{"name": n, "stop_id": sid, "stop": stop_name(sid), "walk": w}
                                 for n, sid, w in store.destinations()]},
        "places": [{"name": n, "minutes": m} for n, m in store.places().items()],
    }


def _num(body: dict, key: str, low: int, high: int, label: str) -> int:
    try:
        value = int(body.get(key))
    except (TypeError, ValueError):
        raise ValueError(f"{label} should be a number.") from None
    if not low <= value <= high:
        raise ValueError(f"{label} should be between {low} and {high}.")
    return value


def setup_action(store: Store, path: str, body: dict, timetable=None) -> dict:
    """Handle the Routines and bus tab's changes. Raises ValueError with a friendly message."""
    name = str(body.get("name", "")).strip().lower()
    if path == "/api/routine/add":
        title = str(body.get("title", "")).strip()
        if not title:
            raise ValueError("Give the routine a name.")
        days = ",".join(str(int(d)) for d in body.get("weekdays") or [])
        try:
            rid = store.add_routine(title[:120], str(body.get("time") or "08:00"),
                                    estimated_minutes=_num(body, "minutes", 1, 600, "Minutes"),
                                    departure_blocker=bool(body.get("blocker")), weekdays=days)
        except ValueError as exc:
            raise ValueError(str(exc) if "weekdays" in str(exc) else "Pick a time like 07:30.") from None
        return {"id": rid}
    if path == "/api/routine/delete":
        return {"ok": store.delete_routine(_num(body, "id", 0, 10**9, "Routine"))}
    if path == "/api/setting":
        key = str(body.get("key", ""))
        if key not in SETTING_KEYS:
            raise ValueError("Unknown setting.")
        store.set_setting(key, str(_num(body, "value", *SETTING_KEYS[key], "That setting")))
        return {"ok": True}
    if path == "/api/maps":
        # Only fill in what was sent; an empty key box means "keep the key I already have".
        for field, key, limit in (("home", "home_address", 200), ("region", "maps_region_hint", 100), ("key", "maps_api_key", 200)):
            value = str(body.get(field) or "").strip()
            if field == "key" and value and not _key_looks_right(value):
                raise ValueError("That doesn't look like a Google API key. It should start with AIza and be 39 characters, with no spaces or quotes.")
            if field == "key" and body.get("clear_key"):
                store.set_setting(key, "")
            elif value or field != "key":
                store.set_setting(key, value[:limit])
        return {"ok": True}
    if path == "/api/maps/test":
        from . import maps
        place = str(body.get("name", "")).strip()
        if not maps.configured(store):
            raise ValueError("Add your home address and API key first.")
        try:
            found = maps.trip(store, place or "Hamilton Transport Centre")
        except maps.MapsError as exc:
            raise ValueError(str(exc)) from exc
        where = (place or "Hamilton Transport Centre") + (", " + store.get_setting("maps_region_hint") if store.get_setting("maps_region_hint") else "")
        return {"minutes": found[0] if found else None, "mode": found[1] if found else None,
                "from": store.get_setting("home_address"), "to": where}
    if path == "/api/place/set":
        if not name:
            raise ValueError("Give the place a name.")
        store.set_place(name[:60], _num(body, "minutes", 0, 600, "Trip minutes"))
        return {"ok": True}
    if path == "/api/place/delete":
        return {"ok": store.delete_place(name)}
    if path == "/api/bus/dest/delete":
        return {"ok": store.delete_destination(name)}
    if path in ("/api/bus/home", "/api/bus/dest"):
        tt = timetable if timetable is not None else _timetable()
        if tt is None:
            raise ValueError("The bus timetable isn't loaded yet. Run: python -m core bus update")
        stop = str(body.get("stop_id", ""))
        if not tt.conn.execute("SELECT 1 FROM stops WHERE stop_id = ?", (stop,)).fetchone():
            raise ValueError("Pick a stop from the search results.")
        if path == "/api/bus/home":
            store.set_setting("home_stop", stop)
        else:
            if not name:
                raise ValueError("Give the place a name, like wintec.")
            store.set_destination(name[:40], stop, _num(body, "walk", 0, 120, "Walk minutes"))
        return {"ok": True}
    raise KeyError(path)


def delete_event_now(store: Store, event_id: str) -> bool:
    """Delete the event from Google Calendar, then from the local copy."""
    if not event_id:
        raise ValueError("Which event?")
    try:
        from . import gcal
    except ModuleNotFoundError as exc:
        raise RuntimeError(f"CORE is missing '{exc.name}'; start it with the Python from your .venv-core.") from exc
    gcal.delete_event(event_id, interactive=False)
    return store.delete_event(event_id)


def make_server(port: int = DEFAULT_PORT, db=None) -> ThreadingHTTPServer:
    db = db or db_path()

    class Handler(BaseHTTPRequestHandler):
        server_version = "CORE"

        def log_message(self, *args):  # keep the terminal quiet
            pass

        def _host_ok(self) -> bool:
            p = self.server.server_address[1]
            return self.headers.get("Host") in (f"127.0.0.1:{p}", f"localhost:{p}")

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: dict):
            self._send(code, json.dumps(data).encode(), "application/json")

        def _google_error(self, exc: Exception):
            if _is_sign_in_needed(exc):  # the page shows the "Sign in to Google" banner
                return self._json(401, {"error": str(exc), "signin": True})
            return self._json(500, {"error": str(exc)})

        def do_GET(self):
            if not self._host_ok():
                return self._json(403, {"error": "bad host"})
            path, _, query = self.path.partition("?")
            if path == "/":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if path == "/api/state":
                gap = schedule.MIN_GAP
                for part in query.split("&"):
                    if part.startswith("gap=") and part[4:].isdigit():
                        gap = timedelta(minutes=min(int(part[4:]), 24 * 60))
                return self._json(200, build_state(Store(db), _now(), gap))
            if path == "/api/calendar":
                args = {k: unquote(v) for k, _, v in (p.partition("=") for p in query.split("&"))}
                try:
                    start = datetime.fromisoformat(args["from"]).astimezone()
                    end = datetime.fromisoformat(args["to"]).astimezone()
                except (KeyError, ValueError):
                    return self._json(400, {"error": "Give from and to dates, like from=2026-11-01&to=2026-12-01."})
                if not timedelta(0) < end - start <= timedelta(days=62):
                    return self._json(400, {"error": "Ask for between 1 and 62 days at a time."})
                return self._json(200, calendar_state(Store(db), start, end))
            if path == "/api/setup":
                return self._json(200, setup_state(Store(db)))
            if path == "/api/stops":
                tt = _timetable()
                q = next((unquote(v) for k, _, v in (p.partition("=") for p in query.split("&")) if k == "q"), "")
                found = tt.find_stops(q, 12) if tt and len(q.strip()) >= 2 else []
                return self._json(200, {"stops": [{"id": i, "name": n, "code": c} for i, n, c in found]})
            self._json(404, {"error": "not found"})

        def do_POST(self):
            # Only our own page sets this header, which blocks other websites from poking the server.
            if not self._host_ok() or self.headers.get(CSRF_HEADER) != "1":
                return self._json(403, {"error": "forbidden"})
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._json(400, {"error": "bad json"})
            store = Store(db)
            if self.path == "/api/sync":
                try:
                    count = sync_now(store)
                except Exception as exc:  # show the reason in the page
                    return self._google_error(exc)
                return self._json(200, {"synced": count})
            if self.path == "/api/signin":
                try:
                    started = start_sign_in(db)
                except Exception as exc:
                    return self._json(500, {"error": str(exc)})
                return self._json(200, {"started": started})
            if self.path == "/api/event/save":
                try:
                    event = save_event_now(store, body)
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                except Exception as exc:  # Google refused, no sign-in, offline...
                    return self._google_error(exc)
                return self._json(200, {"id": event.id})
            if self.path.startswith(SETUP_PREFIXES):
                try:
                    return self._json(200, setup_action(store, self.path, body))
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                except KeyError:
                    return self._json(404, {"error": "not found"})
            if self.path == "/api/event/delete":
                try:
                    ok = delete_event_now(store, str(body.get("id", "")))
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                except Exception as exc:
                    return self._google_error(exc)
                return self._json(200, {"ok": ok})
            if self.path == "/api/done":
                key = str(body.get("key", ""))
                valid = {rules.reminder_key(r) for r in active_reminders(store, _now())}
                if key not in valid:
                    return self._json(404, {"error": "unknown reminder"})
                store.acknowledge("done|" + key, _now())
                return self._json(200, {"ok": True})
            if self.path == "/api/warm":
                from . import smart
                smart.warm_up(store)
                return self._json(200, {"ok": True})
            if self.path == "/api/capture":
                try:
                    answers = {str(k): (v if str(k) == "__length__" else int(v))
                               for k, v in (body.get("answers") or {}).items()}
                    result = capture_task(store, str(body.get("text", "")), _now(), answers)
                except (TypeError, ValueError) as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, {"id": result.task_id, "summary": result.summary,
                                        "needs": result.needs, "ai": result.used_ai})
            if self.path == "/api/task/add":
                try:
                    task_id = add_task(store, str(body.get("title", "")), str(body.get("due", "")),
                                       bool(body.get("split")), _now(),
                                       **task_fields(body))
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, {"id": task_id})
            if self.path == "/api/task/bulk":
                try:
                    ids = [int(i) for i in body.get("ids", [])]
                    changed = bulk_task_action(store, ids, str(body.get("action", "")), _now())
                except (TypeError, ValueError) as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, {"changed": changed})
            if self.path in ("/api/task/done", "/api/task/delete"):
                try:
                    task_id = int(body.get("id", 0))
                except (TypeError, ValueError):
                    return self._json(400, {"error": "bad id"})
                if self.path.endswith("done"):
                    ok = store.set_task_done(task_id, bool(body.get("done", True)), _now())
                else:
                    ok = store.delete_task(task_id)
                return self._json(200 if ok else 404, {"ok": ok})
            self._json(404, {"error": "not found"})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def run(port: int = DEFAULT_PORT, open_browser: bool = True, sync_minutes: int = 5) -> None:
    server = make_server(port)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    stop = threading.Event()

    def auto_sync():
        while not stop.is_set():
            try:
                sync_now(Store(db_path()))
            except Exception as exc:  # an expired sign-in shows a banner in the panel
                print(f"Auto-sync failed ({exc}); using saved events.")
            stop.wait(sync_minutes * 60)

    if sync_minutes > 0:
        threading.Thread(target=auto_sync, daemon=True).start()
    print(f"CORE control panel running at {url}  (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()
