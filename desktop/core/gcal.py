"""Google Calendar sign-in, event fetching, and adding/editing events."""
import html
import json
import re
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from .config import credentials_path, token_path
from .models import Event

# "calendar.events" lets CORE read events and add/edit them (it cannot touch other calendars' settings).
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]


class SignInNeeded(Exception):
    """Google needs you to sign in again (first run, a new permission, or the old sign-in expired)."""


EXPIRED_MESSAGE = ("Your Google sign-in has expired, so CORE can't sync your calendar. "
                   "Click 'Sign in to Google' to sign in again.")

# What the panel and tray show. "needed" is set when a background sync finds the sign-in is gone.
status = {"needed": False, "signing_in": False, "message": ""}
_flow_lock = threading.Lock()


def _token_has_scopes() -> bool:
    """An older read-only sign-in can't add events, so ask Google again (one browser click)."""
    try:
        saved = json.loads(token_path().read_text()).get("scopes") or []
    except (OSError, ValueError):
        return False
    return set(SCOPES) <= set(saved)


def forget_sign_in() -> None:
    """Delete the saved sign-in (token.json) so the next sign-in starts fresh. credentials.json is kept."""
    try:
        token_path().unlink()
    except FileNotFoundError:
        pass


def _mark_needed(message: str) -> SignInNeeded:
    status.update(needed=True, message=message)
    return SignInNeeded(message)


def _browser_sign_in():
    """Open the browser so you can sign in to Google. Only one sign-in window at a time."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not credentials_path().exists():
        raise FileNotFoundError(
            f"Couldn't find {credentials_path()}.\n"
            "Download your OAuth client JSON from Google Cloud, rename it to "
            "credentials.json and put it in that folder."
        )
    with _flow_lock:
        status["signing_in"] = True
        try:
            flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path()), SCOPES)
            return flow.run_local_server(port=0)  # opens your browser to sign in
        finally:
            status["signing_in"] = False


def get_credentials(interactive: bool = True):
    """Your Google sign-in, refreshed if needed.

    If the saved sign-in no longer works (Google says "invalid_grant": it expired, for example
    after 7 days while the Google Cloud app is in Testing mode, or it was revoked), the stale
    token.json is deleted. Then, if `interactive`, the browser opens to sign in again; if not
    (background syncs), SignInNeeded is raised so the tray or panel can ask you to sign in.
    """
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = None
    if token_path().exists() and _token_has_scopes():
        try:
            creds = Credentials.from_authorized_user_file(str(token_path()), SCOPES)
        except ValueError:  # a broken token.json: start over
            forget_sign_in()
    if creds and creds.valid:
        status.update(needed=False, message="")
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            forget_sign_in()
            creds = None
            if not interactive:
                raise _mark_needed(EXPIRED_MESSAGE) from None
    else:
        creds = None
    if creds is None:
        if not interactive:
            raise _mark_needed("CORE isn't signed in to Google yet. Click 'Sign in to Google' to sign in.")
        creds = _browser_sign_in()
    token_path().write_text(creds.to_json())
    status.update(needed=False, message="")
    return creds


def sign_in():
    """Throw away any old sign-in and sign in again in the browser."""
    forget_sign_in()
    return get_credentials(interactive=True)


@contextmanager
def _google(interactive: bool):
    """A Calendar API connection. If Google rejects the sign-in mid-call, treat it like an expired sign-in."""
    from google.auth.exceptions import RefreshError
    from googleapiclient.discovery import build

    service = build("calendar", "v3", credentials=get_credentials(interactive), cache_discovery=False)
    try:
        yield service
    except RefreshError:
        forget_sign_in()
        raise _mark_needed(EXPIRED_MESSAGE) from None


def _parse(when: dict) -> tuple[datetime, bool]:
    if "dateTime" in when:
        return datetime.fromisoformat(when["dateTime"].replace("Z", "+00:00")), False
    # All-day event: treat as starting at local midnight.
    day = datetime.fromisoformat(when["date"])
    return day.astimezone(), True


def _plain(text: str) -> str:
    """Google descriptions can contain HTML. Keep the words, drop the markup, cap the length."""
    text = re.sub(r"<\s*br\s*/?\s*>|</\s*(p|div|li)\s*>", "\n", text, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return re.sub(r"\n{3,}", "\n\n", text).strip()[:2000]


def fetch_events(days_ahead: int = 90, calendar_id: str = "primary", days_back: int = 30,
                 interactive: bool = True) -> list[Event]:
    now = datetime.now(timezone.utc)
    items, page_token = [], None
    with _google(interactive) as service:
        while True:
            resp = service.events().list(
                calendarId=calendar_id,
                timeMin=(now - timedelta(days=days_back)).isoformat(),
                timeMax=(now + timedelta(days=days_ahead)).isoformat(),
                singleEvents=True,
                orderBy="startTime",
                pageToken=page_token,
            ).execute()
            items.extend(resp.get("items", []))
            page_token = resp.get("nextPageToken")
            if not page_token:
                break

    return [_to_event(item, calendar_id) for item in items if item.get("status") != "cancelled"]


def _to_event(item: dict, calendar_id: str) -> Event:
    start, all_day = _parse(item["start"])
    end, _ = _parse(item["end"])
    return Event(
        id=item["id"], title=item.get("summary", "(no title)"),
        start=start, end=end, all_day=all_day, calendar=calendar_id,
        location=(item.get("location") or "").strip(),
        description=_plain(item.get("description") or ""),
        link=item.get("htmlLink") or "",
    )


def save_event(title: str, start: datetime, end: datetime, all_day: bool = False, location: str = "",
               description: str = "", event_id: str | None = None, calendar_id: str = "primary",
               interactive: bool = True) -> Event:
    """Add a new event, or change the one with `event_id`. All-day events use whole dates (end is exclusive)."""
    if all_day:
        when = {"start": {"date": start.date().isoformat()}, "end": {"date": end.date().isoformat()}}
    else:
        when = {"start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}}
    body = {"summary": title, "location": location, "description": description, **when}
    with _google(interactive) as service:
        events = service.events()
        if event_id:
            item = events.patch(calendarId=calendar_id, eventId=event_id, body=body).execute()
        else:
            item = events.insert(calendarId=calendar_id, body=body).execute()
    return _to_event(item, calendar_id)


def delete_event(event_id: str, calendar_id: str = "primary", interactive: bool = True) -> None:
    with _google(interactive) as service:
        service.events().delete(calendarId=calendar_id, eventId=event_id).execute()
