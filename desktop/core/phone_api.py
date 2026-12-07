"""Phone link: lets the CORE Android app talk to CORE on this PC over your home Wi-Fi.

It is off until you press "Pair a phone" in the panel (Routines tab). Pairing makes a
secret code; the phone sends it with every request, and anything without it is refused.
It runs on its own port (8766) and only answers the few /phone/ requests below, so the
full control panel stays reachable from this PC only.

    GET  /phone/state         tasks, the next 7 days of events, and upcoming reminders
    POST /phone/task/add      {"title": "...", "due": "2026-12-20 15:00"}  (due is optional)
    POST /phone/task/done     {"id": 12, "done": true}
"""
import hmac
import json
import secrets
import socket
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import rules, tasks
from .config import db_path
from .store import Store

PORT = 8766
TOKEN_KEY = "phone_token"
DAYS_AHEAD = 7
MAX_BODY = 10_000

_lock = threading.Lock()
_server: ThreadingHTTPServer | None = None


def _now() -> datetime:
    return datetime.now().astimezone()


def token(store: Store) -> str:
    return store.get_setting(TOKEN_KEY) or ""


def pair(store: Store) -> str:
    """Make a new pairing code (this unpairs any phone that had the old one)."""
    code = secrets.token_urlsafe(9)  # 12 characters, easy enough to type once
    store.set_setting(TOKEN_KEY, code)
    return code


def unpair(store: Store) -> None:
    store.set_setting(TOKEN_KEY, "")


def lan_address() -> str:
    """This PC's address on the home network, e.g. 192.168.1.20 (nothing is actually sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def tailscale_address() -> str:
    """This PC's Tailscale address (100.64.x.x to 100.127.x.x), if Tailscale is installed and on."""
    try:
        ips = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        return ""
    for ip in ips:
        parts = ip.split(".")
        if parts[0] == "100" and 64 <= int(parts[1]) <= 127:
            return ip
    return ""


def info(store: Store) -> dict:
    """What the panel shows on the Phone app card."""
    code = token(store)
    away = tailscale_address()
    return {"paired": bool(code), "code": code, "address": f"{lan_address()}:{PORT}" if code else "",
            "away_address": f"{away}:{PORT}" if code and away else "", "running": _server is not None}


def phone_state(store: Store, now: datetime) -> dict:
    """Everything the phone needs, including reminders it can pop up by itself while away."""
    store.generate_routine_tasks(now)
    until = now + timedelta(days=DAYS_AHEAD)
    all_tasks = store.tasks()
    events = [e for e in store.events() if e.end > now and e.start < until]
    open_tasks = [t for t in all_tasks if not t.done and not t.archived]
    upcoming = [r for e in events for r in rules.reminders_for(e)]
    upcoming += tasks.reminders_for_tasks(open_tasks)
    reminders = sorted((r for r in upcoming if now < r.at <= until), key=lambda r: r.at)
    return {
        "now": now.isoformat(),
        "tasks": [{"id": t.id, "title": t.title, "due": t.due.isoformat() if t.due else None,
                   "parent_id": t.parent_id, "priority": t.priority, "minutes": t.estimated_minutes}
                  for t in sorted(open_tasks, key=lambda t: (t.due is None, t.due or now, t.priority))],
        "events": [{"id": e.id, "title": e.title, "start": e.start.isoformat(), "end": e.end.isoformat(),
                    "all_day": e.all_day, "location": e.location}
                   for e in sorted(events, key=lambda e: e.start)],
        "reminders": [{"key": rules.reminder_key(r), "at": r.at.isoformat(), "title": r.event.title,
                       "message": r.message,
                       "task_id": int(r.event.id[5:]) if r.event.id.startswith("task-") else None}
                      for r in reminders[:200]],
    }


def make_server(port: int = PORT, db=None, host: str = "0.0.0.0") -> ThreadingHTTPServer:
    db = db or db_path()

    class Handler(BaseHTTPRequestHandler):
        server_version = "CORE-phone"

        def log_message(self, *args):
            pass

        def _json(self, code: int, data: dict):
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _allowed(self, store: Store) -> bool:
            code = token(store)
            sent = self.headers.get("Authorization", "")
            return bool(code) and hmac.compare_digest(sent.encode(), f"Bearer {code}".encode())

        def do_GET(self):
            store = Store(db)
            if not self._allowed(store):
                return self._json(401, {"error": "Not paired. Check the code in the CORE panel."})
            if self.path.split("?")[0] == "/phone/state":
                return self._json(200, phone_state(store, _now()))
            self._json(404, {"error": "not found"})

        def do_POST(self):
            store = Store(db)
            if not self._allowed(store):
                return self._json(401, {"error": "Not paired. Check the code in the CORE panel."})
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._json(413, {"error": "too big"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._json(400, {"error": "bad json"})
            now = _now()
            if self.path == "/phone/task/add":
                from .panel import add_task
                try:
                    task_id = add_task(store, str(body.get("title", ""))[:200], str(body.get("due", ""))[:100],
                                       False, now)
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, {"id": task_id})
            if self.path == "/phone/task/done":
                try:
                    task_id = int(body.get("id", 0))
                except (TypeError, ValueError):
                    return self._json(400, {"error": "bad id"})
                ok = store.set_task_done(task_id, bool(body.get("done", True)), now)
                return self._json(200 if ok else 404, {"ok": ok})
            self._json(404, {"error": "not found"})

    return ThreadingHTTPServer((host, port), Handler)


def ensure_running(store: Store, port: int = PORT) -> bool:
    """Start the phone link in the background if a phone is paired. Safe to call more than once."""
    global _server
    with _lock:
        if _server is not None or not token(store):
            return _server is not None
        try:
            _server = make_server(port)
        except OSError as exc:
            print(f"Phone link couldn't start on port {port} ({exc}).")
            return False
        threading.Thread(target=_server.serve_forever, daemon=True).start()
        print(f"Phone link listening on {lan_address()}:{port}")
        return True
