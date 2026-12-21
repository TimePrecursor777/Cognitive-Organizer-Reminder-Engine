"""A small local language model (through Ollama) that reads what you'd naturally type.

The model only *understands*: it picks out the task, which calendar event you
mean, and where you have to go. Everything that needs arithmetic (trip length,
departure times) is done by ordinary code in `smart.py` and `runway.py`.

Nothing leaves your PC: Ollama listens on 127.0.0.1 and the model runs locally.
Install: https://ollama.com, then `ollama pull qwen3:8b` (about 5 GB, shared with Buster).
"""
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime

DEFAULT_HOST = "http://127.0.0.1:11434"
# The same model the Buster voice assistant uses, so only one model sits on the graphics card.
DEFAULT_MODEL = "qwen3:8b"
# Buster keeps the model loaded for 30 minutes; a shorter time here would cut that short.
DEFAULT_KEEP_ALIVE = "30m"

SYSTEM = """You turn one casual sentence about something a person has to do into JSON.
Reply with JSON only, with exactly these keys:
  "title":   a short task name, imperative, no times (for example "Hand in the form"),
  "minutes": whole minutes the task itself takes, not counting travel (guess 5 to 30; 5 if unsure),
  "place":   where they must go for it, as a short lowercase name, or null if nowhere,
  "event":   the number of the calendar event the sentence refers to, or null,
  "before_event": true if it must be done before that event starts,
  "category": one of "uni", "chore", "coding", "hardware", "event", "general",
  "priority": 1 (urgent), 2 (normal) or 3 (low).
Only use an event number from the list. If no listed event is clearly meant, use null.
Never invent places: only name one the sentence mentions or clearly implies."""


class AIUnavailable(Exception):
    """Ollama isn't running, the model isn't installed, or it gave unusable output."""


@dataclass
class Understanding:
    title: str
    minutes: int
    place: str | None
    event_index: int | None  # 1-based index into the event list that was shown to the model
    before_event: bool
    category: str
    priority: int


class OllamaClient:
    def __init__(self, host: str = DEFAULT_HOST, model: str = DEFAULT_MODEL,
                 keep_alive: str = DEFAULT_KEEP_ALIVE, timeout: float = 90.0):
        self.host, self.model, self.keep_alive, self.timeout = host.rstrip("/"), model, keep_alive, timeout

    def _request(self, path: str, payload: dict | None, timeout: float):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.host + path, data=data,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)

    def available(self) -> bool:
        try:
            names = [m.get("name", "") for m in self._request("/api/tags", None, 2).get("models", [])]
        except (urllib.error.URLError, OSError, ValueError):
            return False
        return any(n in (self.model, self.model + ":latest") for n in names)

    def warm(self) -> None:
        """Load the model into memory ahead of time (an empty request), so the next sentence is fast."""
        try:
            self._request("/api/generate", {"model": self.model, "keep_alive": self.keep_alive}, 120)
        except (urllib.error.URLError, OSError, ValueError):
            pass

    def chat(self, system: str, user: str) -> str:
        payload = {"model": self.model, "stream": False, "format": "json",
                   "keep_alive": self.keep_alive, "options": {"temperature": 0, "num_predict": 160},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if self.model.startswith("qwen3"):  # Qwen3 "thinks" for seconds first unless told not to
            payload["think"] = False
        try:
            return self._request("/api/chat", payload, self.timeout)["message"]["content"]
        except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
            raise AIUnavailable(str(exc)) from exc


def build_prompt(text: str, now: datetime, events: list, known_places: dict[str, int]) -> str:
    lines = [f"Now: {now:%A %d %B %Y, %H:%M}.", "Calendar events coming up:"]
    lines += [f"{i}. {e.title} ({e.start.astimezone(now.tzinfo):%A %H:%M})" for i, e in enumerate(events, 1)] \
        or ["(none)"]
    if known_places:
        lines.append("Places the person has used before: " + ", ".join(sorted(known_places)))
    lines.append(f'Sentence: "{text}"')
    return "\n".join(lines)


def understand(text: str, now: datetime, events: list, known_places: dict[str, int], client) -> Understanding:
    """Ask the model, then check everything it said. Bad output raises AIUnavailable."""
    raw = client.chat(SYSTEM, build_prompt(text, now, events, known_places))
    try:
        data = json.loads(raw)
        title = " ".join(str(data["title"]).split())
    except (ValueError, KeyError, TypeError) as exc:
        raise AIUnavailable("The model's answer wasn't usable.") from exc
    if not title:
        raise AIUnavailable("The model gave no task title.")

    def number(value, low, high, default):
        try:
            return min(max(int(value), low), high)
        except (TypeError, ValueError):
            return default

    event = data.get("event")
    event_index = number(event, 1, len(events), None) if events and event is not None else None
    if event_index is not None and not 1 <= int(event) <= len(events):
        event_index = None  # an event number that doesn't exist: ignore it
    place = data.get("place")
    place = " ".join(str(place).lower().split()) if isinstance(place, str) and place.strip() else None
    if place in ("home", "house", "kitchen", "here", "my place", "room", "my room", "work"):
        place = None  # staying in could not be a trip
    category = str(data.get("category") or "general").lower()
    return Understanding(title, number(data.get("minutes"), 1, 480, 5), place, event_index,
                         bool(data.get("before_event")) and event_index is not None,
                         category if category.isalpha() else "general", number(data.get("priority"), 1, 3, 2))
