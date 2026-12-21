"""An expired Google sign-in (invalid_grant) is cleared and CORE asks you to sign in again."""
import json
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

pytest.importorskip("google.oauth2.credentials")
from google.auth.exceptions import RefreshError  # noqa: E402
from google.oauth2.credentials import Credentials  # noqa: E402

from core import gcal, panel  # noqa: E402
from core.config import token_path  # noqa: E402
from core.store import Store  # noqa: E402

INVALID_GRANT = RefreshError("invalid_grant: Token has been expired or revoked.")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CORE_HOME", str(tmp_path))
    gcal.status.update(needed=False, signing_in=False, message="")
    yield tmp_path
    gcal.status.update(needed=False, signing_in=False, message="")


def write_expired_token():
    expiry = (datetime.now(timezone.utc) - timedelta(hours=1)).replace(tzinfo=None)
    token_path().write_text(json.dumps({
        "token": "old", "refresh_token": "stale", "client_id": "id", "client_secret": "secret",
        "token_uri": "https://oauth2.googleapis.com/token", "scopes": gcal.SCOPES,
        "expiry": expiry.isoformat() + "Z",
    }))


def refresh_fails(monkeypatch):
    def boom(self, request):
        raise INVALID_GRANT
    monkeypatch.setattr(Credentials, "refresh", boom)


class FakeCreds:
    valid = True

    def to_json(self):
        return json.dumps({"token": "new", "scopes": gcal.SCOPES})


def test_background_refresh_failure_deletes_token_and_asks(monkeypatch):
    write_expired_token()
    refresh_fails(monkeypatch)
    monkeypatch.setattr(gcal, "_browser_sign_in", lambda: pytest.fail("must not open the browser"))
    with pytest.raises(gcal.SignInNeeded, match="expired"):
        gcal.get_credentials(interactive=False)
    assert not token_path().exists()
    assert gcal.status["needed"] is True


def test_interactive_refresh_failure_signs_in_again(monkeypatch):
    write_expired_token()
    refresh_fails(monkeypatch)
    gcal.status["needed"] = True
    monkeypatch.setattr(gcal, "_browser_sign_in", FakeCreds)
    gcal.get_credentials(interactive=True)
    assert json.loads(token_path().read_text())["token"] == "new"
    assert gcal.status["needed"] is False


def test_no_sign_in_yet_does_not_open_browser_in_background(monkeypatch):
    monkeypatch.setattr(gcal, "_browser_sign_in", lambda: pytest.fail("must not open the browser"))
    with pytest.raises(gcal.SignInNeeded, match="isn't signed in"):
        gcal.get_credentials(interactive=False)


def test_rejected_during_api_call_is_treated_as_expired(monkeypatch):
    import googleapiclient.discovery

    token_path().write_text("{}")
    monkeypatch.setattr(gcal, "get_credentials", lambda interactive=True: object())

    class Request:
        def execute(self):
            raise INVALID_GRANT

    class Service:
        def events(self):
            return self

        def list(self, **_):
            return Request()

    monkeypatch.setattr(googleapiclient.discovery, "build", lambda *a, **k: Service())
    with pytest.raises(gcal.SignInNeeded):
        gcal.fetch_events(interactive=False)
    assert not token_path().exists()
    assert gcal.status["needed"] is True


def test_panel_sync_never_opens_browser(monkeypatch, home):
    seen = {}
    monkeypatch.setattr(gcal, "fetch_events", lambda **k: seen.update(k) or [])
    assert panel.sync_now(Store(home / "t.db")) == 0
    assert seen["interactive"] is False


def _post(url, path):
    req = urllib.request.Request(url + path, method="POST", data=b"{}",
                                 headers={"X-CORE-Panel": "1", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_http_sync_reports_sign_in_needed_and_sign_in_fixes_it(monkeypatch, home):
    def expired(**_):
        raise gcal._mark_needed(gcal.EXPIRED_MESSAGE)

    monkeypatch.setattr(gcal, "fetch_events", expired)
    server = panel.make_server(0, home / "srv.db")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        code, data = _post(url, "/api/sync")
        assert code == 401 and data["signin"] is True
        with urllib.request.urlopen(url + "/api/state") as r:
            assert json.loads(r.read())["google"]["signin_needed"] is True

        signed_in = threading.Event()

        def fake_sign_in():
            gcal.status.update(needed=False, message="")
            signed_in.set()

        monkeypatch.setattr(gcal, "sign_in", fake_sign_in)
        monkeypatch.setattr(gcal, "fetch_events", lambda **_: [])
        code, data = _post(url, "/api/signin")
        assert code == 200 and data["started"] is True
        assert signed_in.wait(5)
        with urllib.request.urlopen(url + "/api/state") as r:
            assert json.loads(r.read())["google"]["signin_needed"] is False
    finally:
        server.shutdown()
        server.server_close()


def test_start_sign_in_only_one_window_at_a_time(monkeypatch, home):
    release, done = threading.Event(), threading.Event()
    monkeypatch.setattr(gcal, "sign_in", lambda: release.wait(5))
    monkeypatch.setattr(gcal, "fetch_events", lambda **_: [])
    assert panel.start_sign_in(home / "t.db", on_done=lambda err: done.set()) is True
    assert panel.start_sign_in(home / "t.db") is False
    release.set()
    assert done.wait(5)
    assert gcal.status["signing_in"] is False
