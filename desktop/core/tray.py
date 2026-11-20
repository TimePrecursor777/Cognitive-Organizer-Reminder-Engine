"""System tray app: runs CORE quietly in the background.

    python -m core tray

It shows a ring icon by the clock (it empties as your next event gets close), pops up
Windows notifications for reminders, keeps your calendar synced, and serves the control
panel. Click the icon to open the panel; right-click for the menu.
"""
import threading
import time
import webbrowser
from datetime import datetime, timedelta

from . import notifier, panel, rules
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


def tooltip(store: Store, now: datetime) -> str:
    ev = rules.next_event(store.events(), now)
    if not ev:
        return "CORE: nothing coming up"
    minutes = int((ev.start - now).total_seconds() // 60)
    when = f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60} min"
    return f"CORE: {ev.title} in {when}"[:127]  # Windows limits tooltips to 127 characters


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

    def sync_now(*_):
        try:
            panel.sync_now(Store(db_path()))
            state["sync"] = _now()
        except Exception as exc:
            icon.notify(f"Sync failed: {exc}", "CORE")

    def quit_app(*_):
        stop.set()
        icon.stop()

    icon = pystray.Icon(
        "CORE", make_icon_image(), "CORE",
        menu=pystray.Menu(
            pystray.MenuItem("Open panel", open_panel, default=True),
            pystray.MenuItem("Sync now", sync_now),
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
                except Exception as exc:
                    print(f"Sync failed ({exc}); using saved events.")
                state["sync"] = now
            notifier.fire_due(store, last_check, now, notify)
            last_check = now
            nxt = rules.next_event(store.events(), now)
            if nxt:
                left = int((nxt.start - now).total_seconds() // 60)
                icon.icon = make_icon_image(rules.countdown_fraction(nxt, now), ring_colour(left))
            else:
                icon.icon = make_icon_image(0.0, GREY)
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
