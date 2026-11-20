"""Trip lengths from Google Maps (Routes API). Off unless Time adds an API key.

What leaves this computer, only when a key is set and a place needs a trip length: your home address
and the place name, sent to Google. Nothing else. The key is stored in CORE's own database, never in the repo.
"""
import json
import urllib.error
import urllib.request

URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
KEY, HOME, REGION = "maps_api_key", "home_address", "maps_region_hint"
MODES = ("TRANSIT", "DRIVE", "WALK")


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


def trip_minutes(store, place: str, mode: str = "TRANSIT", post=None) -> int | None:
    """One-way minutes from home to `place`, or None if Maps isn't set up or finds no route."""
    if not configured(store):
        return None
    hint = store.get_setting(REGION) or ""
    where = f"{place}, {hint}" if hint and hint.lower() not in place.lower() else place
    data = (post or _post)({"origin": {"address": store.get_setting(HOME)}, "destination": {"address": where},
                 "travelMode": mode if mode in MODES else "TRANSIT"}, store.get_setting(KEY))
    routes = data.get("routes") or []
    if not routes:
        return None
    try:
        seconds = float(str(routes[0]["duration"]).rstrip("s"))
    except (KeyError, ValueError):
        return None
    return max(1, round(seconds / 60))
