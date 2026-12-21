"""System tray app: runs CORE quietly in the background.

    python -m core tray

It shows a ring icon by the clock (it empties as your next event gets close, and turns
amber then red in Departure Mode), pops up Windows notifications for reminders and for
the Departure Runway, keeps your calendar synced, and serves the control panel. Hover the
icon to see the one task to do now and when to leave. Click it to open the panel;
right-click for the menu.
"""
import threading
import time
import webbrowser
from datetime import datetime, timedelta

from . import gcal, notifier, panel, rules, runway
from .config import db_path
from .models import Reminder
from .store import Store

GREEN, AMBER, RED, GREY = (62, 207, 125), (240, 169, 46), (255, 100, 112), (110, 118, 130)
LEDS = 24


def ring_colour(minutes_left: int | None) -> tuple[int, int, int]:
    if minutes_left is None:
        return GREY
    return RED if minutes_left < 10 else AMBER if minutes_left < 30 else GREEN


def make_icon_image(fraction: float = 1.0, colour=GREEN, size: int = 64):
    """Draw the ring: `fraction` of the LEDs lit, the rest dim."""
    import math

    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    lit = round(max(0.0, min(1.0, fraction)) * LEDS)
    r_dot, r_ring, c = size * 0.075, size * 0.40, size / 2
    for i in range(LEDS):
        angle = i / LEDS * 2 * math.pi - math.pi / 2
        x, y = c + r_ring * math.cos(angle), c + r_ring * math.sin(angle)
        fill = colour + (255,) if i < lit else (90, 98, 112, 255)
        draw.ellipse([x - r_dot, y - r_dot, x + r_dot, y + r_dot], fill=fill)
    return img


def _human(minutes: int) -> str:
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60} min"


def tooltip(store: Store, now: datetime) -> str:
    """One line you can read by hovering: the task to do now, plus what is coming."""
    r = runway.compute(store.tasks(), store.events(), now, store.walk_buffer_minutes())
    top = f"{r.top.title} [{r.top.estimated_minutes}m]" if r.top else None
    if r.mode == "departure":
        text = r.warning or f"DEPARTURE: door in {max(r.to_door_minutes, 0)}m"
        text = f"{text} | {top}" if top else f"{text} | all set"
    elif r.mode == "normal":
        text = f"{top or 'Nothing to do'} | leave by {r.door:%H:%M} ({r.runway_minutes}m runway)"
    else:
        ev = rules.next_event(store.events(), now)
        parts = [top] if top else []
        if ev:
            parts.append(f"{ev.title} in {_human(int((ev.start - now).total_seconds() // 60))}")
        text = " | ".join(parts) or "nothing coming up"
    return f"CORE: {text}"[:127]  # Windows limits tooltips to 127 characters


def icon_state(store: Store, now: datetime) -> tuple[float, tuple[int, int, int]]:
    """How full the ring is and its colour. Departure Mode is amber, and red when time is short."""
    r = runway.compute(store.tasks(), store.events(), now, store.walk_buffer_minutes())
    if r.mode == "departure":
        return max(0.0, min(1.0, max(r.to_door_minutes, 0) / 30)), RED if r.deficit_minutes else AMBER
    nxt = rules.next_event(store.events(), now)
    if nxt:
        return rules.countdown_fraction(nxt, now), ring_colour(int((nxt.start - now).total_seconds() // 60))
    return 0.0, GREY


def _now() -> datetime:
    return datetime.now().astimezone()


def run(port: int = panel.DEFAULT_PORT, sync_minutes: int = 5) -> None:
    try:
        import pystray
    except ImportError:
        raise SystemExit("The tray app needs two extra packages. Run: pip install -r requirements.txt")

    url = f"http://127.0.0.1:{port}/"
    try:
        server = panel.make_server(port)
    except OSError:
        print("CORE already seems to be running; opening the panel instead.")
        webbrowser.open(url)
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()

    stop = threading.Event()
    state = {"sync": datetime.min.replace(tzinfo=_now().tzinfo)}

    def open_panel(*_):
        webbrowser.open(url)

    def ask_to_sign_in():
        """Pop up once each time the sign-in stops working (not every 5 minutes)."""
        if not state.get("asked"):
            state["asked"] = True
            icon.notify("Your Google sign-in has expired. Right-click the CORE icon and choose "
                        "'Sign in to Google'.", "CORE: sign in again")

    def sync_now(*_):
        try:
            panel.sync_now(Store(db_path()))
            state["sync"] = _now()
        except gcal.SignInNeeded:
            state["asked"] = False
            ask_to_sign_in()
        except Exception as exc:
            icon.notify(f"Sync failed: {exc}", "CORE")

    def sign_in(*_):
        def done(error):
            if error:
                icon.notify(f"Google sign-in didn't finish: {error}", "CORE")
            else:
                state["asked"] = False
                state["sync"] = _now()
                icon.notify("Signed in to Google. Your calendar is synced.", "CORE")
        if not panel.start_sign_in(on_done=done):
            icon.notify("A Google sign-in window is already open in your browser.", "CORE")

    def done_top(*_):
        store = Store(db_path())
        now = _now()
        top = runway.compute(store.tasks(), store.events(), now, store.walk_buffer_minutes()).top
        if top:
            store.set_task_done(top.id, True, now)
            icon.notify(f"Done: {top.title}", "CORE")
        else:
            icon.notify("Nothing to mark done.", "CORE")

    def quit_app(*_):
        stop.set()
        icon.stop()

    icon = pystray.Icon(
        "CORE", make_icon_image(), "CORE",
        menu=pystray.Menu(
            pystray.MenuItem("Open panel", open_panel, default=True),
            pystray.MenuItem("Mark top task done", done_top),
            pystray.MenuItem("Sync now", sync_now),
            pystray.MenuItem("Sign in to Google", sign_in),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit CORE", quit_app),
        ),
    )

    def notify(reminder: Reminder) -> None:
        icon.notify(reminder.message, "CORE reminder")

    def worker():
        last_check = _now()
        while not stop.is_set():
            now = _now()
            store = Store(db_path())
            if sync_minutes > 0 and now - state["sync"] >= timedelta(minutes=sync_minutes):
                try:
                    panel.sync_now(store)
                    state["asked"] = False
                except gcal.SignInNeeded:
                    ask_to_sign_in()
                except Exception as exc:
                    print(f"Sync failed ({exc}); using saved events.")
                state["sync"] = now
            store.generate_routine_tasks(now)
            notifier.fire_due(store, last_check, now, notify)
            notifier.fire_runway(store, now, lambda text: icon.notify(text, "CORE: time to get moving"))
            last_check = now
            fraction, colour = icon_state(store, now)
            icon.icon = make_icon_image(fraction, colour)
            icon.title = tooltip(store, now)
            stop.wait(20)

    def setup(icon_):
        icon_.visible = True
        threading.Thread(target=worker, daemon=True).start()

    print(f"CORE is running in the tray. Panel: {url}")
    try:
        icon.run(setup)
    finally:
        stop.set()
        server.shutdown()
        server.server_close()
