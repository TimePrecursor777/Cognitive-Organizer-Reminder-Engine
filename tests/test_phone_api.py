import json
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from core import panel, phone_api  # noqa: E402
from core.models import Event  # noqa: E402
from core.store import Store  # noqa: E402

TZ = timezone(timedelta(hours=13))
NOW = datetime(2026, 12, 7, 9, 0, tzinfo=TZ)


def test_state_has_tasks_events_and_future_reminders(tmp_path):
    store = Store(tmp_path / "t.db")
    store.replace_events([Event("e1", "Lecture", NOW + timedelta(hours=2), NOW + timedelta(hours=3)),
                          Event("old", "Gone", NOW - timedelta(hours=3), NOW - timedelta(hours=2)),
                          Event("far", "Far", NOW + timedelta(days=30), NOW + timedelta(days=30, hours=1))])
    store.add_task("Buy milk", NOW + timedelta(hours=5), NOW)
    s = phone_api.phone_state(store, NOW)
    assert [e["title"] for e in s["events"]] == ["Lecture"]
    assert [t["title"] for t in s["tasks"]] == ["Buy milk"]
    assert s["reminders"] and all(r["at"] > NOW.isoformat() for r in s["reminders"])
    assert any(r["title"] == "Lecture" and r["task_id"] is None for r in s["reminders"])
    assert any(r["task_id"] for r in s["reminders"])
    json.dumps(s)


def test_pair_and_unpair(tmp_path):
    store = Store(tmp_path / "t.db")
    assert not phone_api.info(store)["paired"]
    code = phone_api.pair(store)
    assert len(code) >= 12 and phone_api.info(store)["code"] == code
    assert phone_api.pair(store) != code  # new code each time
    phone_api.unpair(store)
    assert not phone_api.info(store)["paired"]


def _call(port, path, code=None, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 method="POST" if body is not None else "GET")
    if code:
        req.add_header("Authorization", f"Bearer {code}")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_server_needs_the_code(tmp_path):
    db = tmp_path / "t.db"
    store = Store(db)
    server = phone_api.make_server(0, db, host="127.0.0.1")
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert _call(port, "/phone/state")[0] == 401  # nothing paired: refuse everything
        code = phone_api.pair(store)
        assert _call(port, "/phone/state")[0] == 401
        assert _call(port, "/phone/state", "wrong")[0] == 401
        status, data = _call(port, "/phone/state", code)
        assert status == 200 and data["tasks"] == []
        status, data = _call(port, "/phone/task/add", code, {"title": "Call mum", "due": "2026-12-20 15:00"})
        assert status == 200
        tid = data["id"]
        assert [t["title"] for t in _call(port, "/phone/state", code)[1]["tasks"]] == ["Call mum"]
        assert _call(port, "/phone/task/add", code, {"title": " "})[0] == 400
        assert _call(port, "/phone/task/done", code, {"id": tid, "done": True}) == (200, {"ok": True})
        assert _call(port, "/phone/state", code)[1]["tasks"] == []
        assert _call(port, "/api/state", code)[0] == 404  # the full panel isn't on this port
    finally:
        server.shutdown()
        server.server_close()


def test_panel_pairing_via_setup(tmp_path, monkeypatch):
    store = Store(tmp_path / "t.db")
    monkeypatch.setattr(phone_api, "ensure_running", lambda s: True)
    info = panel.setup_action(store, "/api/phone/pair", {})
    assert info["paired"] and panel.setup_state(store, timetable=False)["phone"]["paired"]
    assert not panel.setup_action(store, "/api/phone/unpair", {})["paired"]
