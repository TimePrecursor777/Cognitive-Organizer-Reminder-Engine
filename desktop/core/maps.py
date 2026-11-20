"""Trip lengths from Google Maps (Routes API). Off unless Time adds an API key.

What leaves this computer, only when a key is set and a place needs a trip length: your home address
and the place name, sent to Google. Nothing else. The key is stored in CORE's own database, never in the repo.
"""
import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
KEY, HOME, REGION = "maps_api_key", "home_address", "maps_region_hint"


class MapsError(Exception):
    pass


def configured(store) -> bool:
    return bool(store.get_setting(KEY) and store.get_setting(HOME))


def _post(body: dict, key: str, timeout: float = 10.0) -> dict:
    req = urllib.request.Request(
        URL, data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", "X-Goog-Api-Key": key,
                 "X-Goog-FieldMask": "routes.duration"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = json.loads(exc.read()).get("error", {}).get("message", "")
        except (ValueError, OSError):
            pass
        raise MapsError(f"Google Maps said no ({exc.code}). {detail}".strip()) from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise MapsError(f"Couldn't reach Google Maps: {exc}") from exc


def _typical_departure(now: datetime | None = None) -> str:
    """Next weekday at 8am local. Buses are sparse at night and on weekends, so asking "right now" often finds nothing."""
    day = (now or datetime.now().astimezone()).replace(hour=8, minute=0, second=0, microsecond=0)
    if day <= (now or datetime.now().astimezone()):
        day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _minutes(data: dict) -> int | None:
    routes = data.get("routes") or []
    try:
        return max(1, round(float(str(routes[0]["duration"]).rstrip("s")) / 60))
    except (IndexError, KeyError, ValueError):
        return None


def trip(store, place: str, post=None, now: datetime | None = None) -> tuple[int, str] | None:
    """(one-way minutes, mode) from home to `place`: by bus if Google knows a route, else by car. None if neither."""
    if not configured(store):
        return None
    hint = store.get_setting(REGION) or ""
    where = f"{place}, {hint}" if hint and hint.lower() not in place.lower() else place
    base = {"origin": {"address": store.get_setting(HOME)}, "destination": {"address": where}}
    for mode in ("TRANSIT", "DRIVE"):
        body = {**base, "travelMode": mode}
        if mode == "TRANSIT":
            body["departureTime"] = _typical_departure(now)
        minutes = _minutes((post or _post)(body, store.get_setting(KEY)))
        if minutes:
            return minutes, mode
    return None


def trip_minutes(store, place: str, post=None) -> int | None:
    """One-way minutes from home to `place`, or None if Maps isn't set up or finds no route."""
    found = trip(store, place, post)
    return found[0] if found else None
