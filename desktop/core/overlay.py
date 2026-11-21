"""The "time to leave" card: a small always-on-top box at the top of the screen.

It shows what is happening and how long you have ("Leave in 5 min"), counts down live, and
goes away by itself or when you click the button. It never takes keyboard focus, so it won't
interrupt your typing or a game. If the window system isn't available the tray falls back
to ordinary Windows pop-ups.

`cards_due` decides *what* to show and *when* (plain code, unit tested). `Overlay` draws it
with tkinter, which ships with Python on Windows.
"""
import queue
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import runway
from .store import Store

HEADS_UP_MINUTES = 10
MAX_AGE = timedelta(minutes=30)


@dataclass(frozen=True)
class Card:
    kind: str            # "headsup" or "leave"
    title: str           # big line, e.g. "Leave in 10 min"
    detail: str          # smaller line, e.g. "Bus 3 leaves at 8:31"
    deadline: datetime   # the countdown runs to this moment
    countdown_label: str  # e.g. "Out the door in"
    button: str = "OK"
    seconds: int = 90    # how long it stays if you ignore it


def countdown_text(deadline: datetime, now: datetime) -> str:
    left = (deadline - now).total_seconds()
    if left <= 0:
        return "now"
    if left < 60:
        return "under 1 min"
    return f"{int(left // 60)} min"


def cards_due(store: Store, now: datetime, max_age: timedelta = MAX_AGE) -> list[Card]:
    """Cards that should appear now, each only once per departure (remembered in the database)."""
    r = runway.compute(store.tasks(), store.events(), now, store.walk_buffer_minutes())
    if r.mode == "none" or r.anchor is None or r.door is None:
        return []
    base = r.anchor.at.isoformat()
    when = f"{r.anchor.title} leaves at {r.anchor.at:%H:%M}"
    chore = f" · Still to do: {r.top.title} [{r.top.estimated_minutes}m]" if r.top and r.mode == "departure" else ""
    out: list[Card] = []

    def once(kind: str, due_at: datetime, card: Card) -> None:
        if now < due_at or now - due_at > max_age:
            return
        key = f"overlay:{kind}:{base}"
        if store.is_acknowledged(key):
            return
        store.acknowledge(key, now)
        out.append(card)

    once("headsup", r.door - timedelta(minutes=HEADS_UP_MINUTES),
         Card("headsup", f"Leave in {HEADS_UP_MINUTES} min", when + chore, r.door, "Out the door in", "OK"))
    once("leave", r.door, Card("leave", "Time to go", when, r.anchor.at, f"{r.anchor.title} leaves in", "I'm going", 120))
    return out[-1:]  # if the PC was asleep through both, only show the newest


class Overlay:
    """Draws cards with tkinter on its own thread. `show` is safe to call from anywhere."""

    def __init__(self) -> None:
        self._queue: "queue.Queue[Card]" = queue.Queue()
        self._ready = threading.Event()
        self.available = False
        self._open: list = []

    def start(self) -> bool:
        try:
            import tkinter  # noqa: F401
        except ImportError:
            return False
        threading.Thread(target=self._run, daemon=True).start()
        self._ready.wait(3)
        return self.available

    def show(self, card: Card) -> None:
        self._queue.put(card)

    def _run(self) -> None:
        try:
            import tkinter as tk
            root = tk.Tk()
            root.withdraw()
            self._tk, self._root = tk, root
            self.available = True
        except Exception:  # no display, etc.: the tray keeps using normal pop-ups
            self._ready.set()
            return
        self._ready.set()

        def poll():
            try:
                while True:
                    self._draw(self._queue.get_nowait())
            except queue.Empty:
                pass
            except Exception as exc:  # never let a drawing bug take the tray down
                print(f"Overlay error: {exc}")
            root.after(300, poll)

        root.after(300, poll)
        root.mainloop()

    def _draw(self, card: Card) -> None:
        tk, root = self._tk, self._root
        for old in self._open:  # one card at a time
            try:
                old.destroy()
            except Exception:
                pass
        self._open = []
        colour = {"headsup": "#f0a92e", "leave": "#ff6470"}.get(card.kind, "#3ecf7d")
        top = tk.Toplevel(root)
        self._open.append(top)
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        try:
            top.attributes("-alpha", 0.96)
        except Exception:
            pass
        outer = tk.Frame(top, bg=colour, padx=3, pady=3)
        outer.pack()
        box = tk.Frame(outer, bg="#171b22", padx=22, pady=14)
        box.pack()
        tk.Label(box, text=card.title, bg="#171b22", fg="#ffffff", font=("Segoe UI", 20, "bold")).pack()
        tk.Label(box, text=card.detail, bg="#171b22", fg="#c4cad4", font=("Segoe UI", 11),
                 wraplength=460).pack(pady=(2, 6))
        count = tk.Label(box, text="", bg="#171b22", fg=colour, font=("Segoe UI", 15, "bold"))
        count.pack()
        tk.Button(box, text=card.button, command=top.destroy, bg="#2a313c", fg="#ffffff",
                  relief="flat", padx=16, pady=4, cursor="hand2").pack(pady=(8, 0))
        top.update_idletasks()
        x = max(0, (top.winfo_screenwidth() - top.winfo_reqwidth()) // 2)
        top.geometry(f"+{x}+24")
        started = datetime.now().astimezone()

        def tick():
            if not top.winfo_exists():
                return
            now = datetime.now().astimezone()
            count.config(text=f"{card.countdown_label} {countdown_text(card.deadline, now)}")
            if (now - started).total_seconds() > card.seconds:
                top.destroy()
                return
            top.after(1000, tick)

        tick()
