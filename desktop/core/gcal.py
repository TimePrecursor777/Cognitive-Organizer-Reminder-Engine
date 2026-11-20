"""Google Calendar sign-in and event fetching (read-only access)."""
import html
import re
from datetime import datetime, timedelta, timezone

from .config import credentials_path, token_path
from .models import Event

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]


def get_credentials():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = None
    if token_path().exists():
        creds = Credentials.from_authorized_user_file(str(token_path()), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    else:
        if not credentials_path().exists():
            raise FileNotFoundError(
                f"Couldn't find {credentials_path()}.\n"
                "Download your OAuth client JSON from Google Cloud, rename it to "
                "credentials.json and put it in that folder."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path()), SCOPES)
        creds = flow.run_local_server(port=0)  # opens your browser to sign in
    token_path().write_text(creds.to_json())
    return creds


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


def fetch_events(days_ahead: int = 90, calendar_id: str = "primary", days_back: int = 30) -> list[Event]:
    from googleapiclient.discovery import build

    service = build("calendar", "v3", credentials=get_credentials(), cache_discovery=False)
    now = datetime.now(timezone.utc)
    items, page_token = [], None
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

    events = []
    for item in items:
        if item.get("status") == "cancelled":
            continue
        start, all_day = _parse(item["start"])
        end, _ = _parse(item["end"])
        events.append(Event(
            id=item["id"], title=item.get("summary", "(no title)"),
            start=start, end=end, all_day=all_day, calendar=calendar_id,
            location=(item.get("location") or "").strip(),
            description=_plain(item.get("description") or ""),
            link=item.get("htmlLink") or "",
        ))
    return events
