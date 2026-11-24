import json
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from core import panel, rules  # noqa: E402
from core.models import Event  # noqa: E402
from core.store import Store  # noqa: E402

TZ = timezone(timedelta(hours=13))
NOW = datetime(2026, 11, 23, 9, 0, tzinfo=TZ)


def ev(id, start_min, length=60, all_day=False):
    s = NOW + timedelta(minutes=start_min)
    return Event(id, id, s, s + timedelta(minutes=length), all_day)


def make_store(tmp_path, events):
    store = Store(tmp_path / "t.db")
    store.replace_events(events)
    return store


def test_state_next_and_issues(tmp_path):
    store = make_store(tmp_path, [ev("Lecture", 30), ev("Study", 60)])
    state = panel.build_state(store, NOW)
    assert state["next"]["title"] == "Lecture"
    assert state["next"]["minutes_left"] == 30
    assert state["next"]["fraction"] == 0.5
    assert [i["kind"] for i in state["issues"]] == ["overlap"]
    assert state["events"][0]["flags"] == ["overlap"]


def test_state_empty(tmp_path):
    state = panel.build_state(make_store(tmp_path, []), NOW)
    assert state["next"] is None and state["events"] == [] and state["active"] == []


def test_active_reminder_shows_latest_and_done_hides_it(tmp_path):
    store = make_store(tmp_path, [ev("Lecture", 10)])  # 15 min and 60 min reminders have fired
    (r,) = panel.active_reminders(store, NOW)
    assert r.kind == "soon"
    store.acknowledge(panel.done_key(r), NOW)
    assert panel.active_reminders(store, NOW) == []


def test_finished_events_have_no_active_reminders(tmp_path):
    store = make_store(tmp_path, [ev("Old", -300, 60)])
    assert panel.active_reminders(store, NOW) == []


def _serve(tmp_path, events):
    db = tmp_path / "srv.db"
    now = datetime.now().astimezone()
    s = Store(db)
    s.replace_events([Event("a", "Lecture", now + timedelta(minutes=10), now + timedelta(minutes=70))])
    server = panel.make_server(0, db)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _call(url, method="GET", headers=None, body=None):
    req = urllib.request.Request(url, method=method, headers=headers or {},
                                 data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_http_page_state_and_done_flow(tmp_path):
    server, url = _serve(tmp_path, None)
    try:
        code, body = _call(url + "/")
        assert code == 200 and b"CORE" in body
        code, body = _call(url + "/api/state")
        state = json.loads(body)
        assert code == 200 and state["next"]["title"] == "Lecture"
        key = state["active"][0]["key"]

        # POST without our header is refused
        assert _call(url + "/api/done", "POST", body={"key": key})[0] == 403
        # unknown key is refused
        h = {"X-CORE-Panel": "1"}
        assert _call(url + "/api/done", "POST", h, {"key": "nope"})[0] == 404
        assert _call(url + "/api/done", "POST", h, {"key": key})[0] == 200
        assert json.loads(_call(url + "/api/state")[1])["active"] == []
    finally:
        server.shutdown()
        server.server_close()


def test_http_rejects_wrong_host(tmp_path):
    server, url = _serve(tmp_path, None)
    try:
        code, _ = _call(url + "/api/state", headers={"Host": "evil.example.com"})
        assert code == 403
    finally:
        server.shutdown()
        server.server_close()


def test_http_task_flow(tmp_path):
    server, url = _serve(tmp_path, None)
    h = {"X-CORE-Panel": "1"}
    due = (datetime.now() + timedelta(days=12)).strftime("%Y-%m-%d")
    try:
        assert _call(url + "/api/task/add", "POST", body={"title": "x"})[0] == 403  # needs header
        assert _call(url + "/api/task/add", "POST", h, {"title": "  "})[0] == 400
        assert _call(url + "/api/task/add", "POST", h, {"title": "x", "due": "nonsense"})[0] == 400
        code, body = _call(url + "/api/task/add", "POST", h, {"title": "Chem essay", "due": due, "split": True})
        assert code == 200
        groups = json.loads(_call(url + "/api/state")[1])["tasks"]
        titles = [t["title"] for t in groups["upcoming"]]
        assert "Chem essay" in titles and "Write the first draft" in titles
        main_id = json.loads(body)["id"]
        assert _call(url + "/api/task/done", "POST", h, {"id": main_id})[0] == 200
        assert "Chem essay" not in [t["title"] for t in json.loads(_call(url + "/api/state")[1])["tasks"]["upcoming"]]
        assert _call(url + "/api/task/delete", "POST", h, {"id": main_id})[0] == 200
        assert _call(url + "/api/task/delete", "POST", h, {"id": main_id})[0] == 404
        assert _call(url + "/api/task/done", "POST", h, {"id": "abc"})[0] == 400
    finally:
        server.shutdown()
        server.server_close()


def test_http_done_stays_visible_and_bulk_actions(tmp_path):
    server, url = _serve(tmp_path, None)
    h = {"X-CORE-Panel": "1"}

    def state():
        return json.loads(_call(url + "/api/state")[1])["tasks"]

    try:
        ids = [json.loads(_call(url + "/api/task/add", "POST", h, {"title": t, "due": "tomorrow"})[1])["id"]
               for t in ("One", "Two", "Three")]
        assert _call(url + "/api/task/done", "POST", h, {"id": ids[0], "done": True})[0] == 200
        st = state()
        assert [t["title"] for t in st["done"]] == ["One"]          # stays visible
        assert "One" not in [t["title"] for t in st["upcoming"]]
        _call(url + "/api/task/done", "POST", h, {"id": ids[0], "done": False})
        assert state()["done"] == []                                  # can be un-ticked

        code, body = _call(url + "/api/task/bulk", "POST", h, {"ids": ids[:2], "action": "archive"})
        assert code == 200 and json.loads(body)["changed"] == 2
        st = state()
        assert [t["title"] for t in st["archived"]] == ["One", "Two"]
        assert [t["title"] for t in st["upcoming"]] == ["Three"]
        _call(url + "/api/task/bulk", "POST", h, {"ids": [ids[0]], "action": "restore"})
        assert [t["title"] for t in state()["archived"]] == ["Two"]
        _call(url + "/api/task/bulk", "POST", h, {"ids": ids, "action": "done"})
        assert [t["title"] for t in state()["done"]] == ["One", "Three"]  # archived Two stays archived
        assert json.loads(_call(url + "/api/task/bulk", "POST", h, {"ids": ids, "action": "delete"})[1])["changed"] == 3
        assert state()["done"] == [] and state()["archived"] == []
        assert _call(url + "/api/task/bulk", "POST", h, {"ids": ids, "action": "explode"})[0] == 400
        assert _call(url + "/api/task/bulk", "POST", h, {"ids": ["x"], "action": "done"})[0] == 400
        assert _call(url + "/api/task/bulk", "POST", body={"ids": ids, "action": "done"})[0] == 403
    finally:
        server.shutdown()
        server.server_close()


def test_http_quick_capture(tmp_path):
    server, url = _serve(tmp_path, None)
    h = {"X-CORE-Panel": "1"}
    try:
        assert _call(url + "/api/capture", "POST", body={"text": "x"})[0] == 403
        assert _call(url + "/api/capture", "POST", h, {"text": "  "})[0] == 400
        code, body = _call(url + "/api/capture", "POST", h, {"text": "Feed cats ~3m !leave #chore"})
        assert code == 200 and "finish before leaving" in json.loads(body)["summary"]
        code, body = _call(url + "/api/task/add", "POST", h, {"title": "Pack", "minutes": 10, "blocker": True, "priority": 1})
        assert code == 200
        tasks = json.loads(_call(url + "/api/state")[1])["tasks"]["someday"]
        cats = next(t for t in tasks if t["title"] == "Feed cats")
        assert (cats["minutes"], cats["blocker"], cats["category"], cats["location"]) == (3, True, "chore", "home_only")
        pack = next(t for t in tasks if t["title"] == "Pack")
        assert (pack["minutes"], pack["priority"], pack["blocker"]) == (10, 1, True)
    finally:
        server.shutdown()
        server.server_close()


def test_state_has_runway(tmp_path):
    store = Store(tmp_path / "r.db")
    now = datetime.now().astimezone()
    store.add_task("Bus", now + timedelta(hours=2), now, is_anchor=True, estimated_minutes=0)
    store.add_task("Feed cats", None, now, estimated_minutes=3, departure_blocker=True)
    r = panel.build_state(store, now)["runway"]
    assert r["mode"] == "normal" and r["prep_minutes"] == 3 and r["anchor"] == "Bus"
    assert r["label"].startswith("RUNWAY:") and r["top"]["title"] == "Feed cats"


def test_http_capture_asks_then_saves(tmp_path, monkeypatch):
    from core import smart
    from test_smart import FakeClient, METAL
    monkeypatch.setattr(smart, "get_client", lambda store: FakeClient(dict(METAL, event=None, before_event=False)))
    server, url = _serve(tmp_path, None)
    h = {"X-CORE-Panel": "1"}
    try:
        code, body = _call(url + "/api/capture", "POST", h, {"text": "take the parts to the workshop"})
        need = json.loads(body)["needs"][0]  # it asks how long first, instead of guessing
        assert code == 200 and need["place"] == "__length__" and "How long" in need["question"]
        code, body = _call(url + "/api/capture", "POST", h,
                           {"text": "take the parts to the workshop", "answers": {"__length__": "10"}})
        assert code == 200 and json.loads(body)["needs"][0]["place"] == "workshop"
        code, body = _call(url + "/api/capture", "POST", h,
                           {"text": "take the parts to the workshop", "answers": {"__length__": "10m", "workshop": 12}})
        data = json.loads(body)
        assert code == 200 and data["needs"] == [] and "34m" in data["summary"]
        assert _call(url + "/api/capture", "POST", h, {"text": "x", "answers": {"w": "abc"}})[0] == 400
    finally:
        server.shutdown()
        server.server_close()


def test_http_warm_endpoint(tmp_path, monkeypatch):
    from core import smart
    called = []
    monkeypatch.setattr(smart, "warm_up", lambda store: called.append(1))
    server, url = _serve(tmp_path, None)
    try:
        assert _call(url + "/api/warm", "POST")[0] == 403
        assert _call(url + "/api/warm", "POST", {"X-CORE-Panel": "1"})[0] == 200
        assert called == [1]
    finally:
        server.shutdown()
        server.server_close()


def test_next_up_includes_tasks_due_soon_but_not_far_ones(tmp_path):
    store = Store(tmp_path / "n.db")
    now = datetime.now().astimezone()
    store.replace_events([Event("e1", "Far event", now + timedelta(days=9), now + timedelta(days=9, hours=1))])
    store.add_task("Later task", now + timedelta(days=3), now)
    assert panel.build_state(store, now)["next"]["title"] == "Far event"
    store.add_task("Urgent meeting", now + timedelta(hours=3), now)
    nxt = panel.build_state(store, now)["next"]
    assert (nxt["title"], nxt["source"]) == ("Urgent meeting", "task")
    store.set_task_done(1 + 1, True, now)  # task 2 is the urgent meeting
    assert panel.build_state(store, now)["next"]["title"] == "Far event"


def test_sync_without_google_packages_gives_a_helpful_message(tmp_path, monkeypatch):
    import builtins
    real = builtins.__import__

    def fake(name, *a, **k):
        if name.endswith("gcal"):
            raise ModuleNotFoundError("No module named 'googleapiclient'", name="googleapiclient")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fake)
    import pytest
    with pytest.raises(RuntimeError, match="missing 'googleapiclient'"):
        panel.sync_now(Store(tmp_path / "s.db"))


def test_calendar_endpoint_returns_events_and_tasks_in_range(tmp_path):
    store = make_store(tmp_path, [ev("In", 60), ev("Out", 60 * 24 * 40)])
    store.add_task("Essay", NOW + timedelta(days=2), NOW)
    store.add_task("Later", NOW + timedelta(days=60), NOW)
    c = panel.calendar_state(store, NOW - timedelta(days=1), NOW + timedelta(days=30))
    assert [e["title"] for e in c["events"]] == ["In"]
    assert [t["title"] for t in c["tasks"]] == ["Essay"]


def test_happening_now_is_only_what_has_started(tmp_path):
    store = make_store(tmp_path, [ev("Lecture", -10, 60), ev("Later", 30)])
    s = panel.build_state(store, NOW)
    assert s["now"]["title"] == "Lecture"       # under way
    assert s["next"]["title"] == "Later"        # not started yet, so it is Next up, not Focus
    store.add_task("Break with Jimmy", NOW - timedelta(minutes=5), NOW, estimated_minutes=30)
    assert [panel.happening_now(store, store.events(), NOW)["title"]] == ["Lecture"]  # earliest start first
    quiet = make_store(tmp_path / "x", [ev("Later", 30)]) if (tmp_path / "x").mkdir() is None else None
    assert panel.happening_now(quiet, quiet.events(), NOW) is None
    store.add_task("Tea", NOW - timedelta(minutes=2), NOW, estimated_minutes=10)
    assert panel.happening_now(quiet, quiet.events(), NOW) is None


def test_event_location_and_description_round_trip(tmp_path):
    e = Event("loc", "Catchup", NOW + timedelta(minutes=30), NOW + timedelta(minutes=90), False, "primary",
              "Wintec, Hamilton", "Bring the notes", "https://www.google.com/calendar/event?eid=x")
    store = make_store(tmp_path, [e])
    again = Store(tmp_path / "t.db").events()[0]
    assert (again.location, again.description, again.link) == ("Wintec, Hamilton", "Bring the notes", e.link)
    s = panel.build_state(store, NOW)
    assert s["next"]["location"] == "Wintec, Hamilton" and s["events"][0]["description"] == "Bring the notes"
    c = panel.calendar_state(store, NOW - timedelta(days=1), NOW + timedelta(days=1))
    assert c["events"][0]["link"] == e.link and c["events"][0]["id"] == "loc"


def test_old_event_tables_gain_the_new_columns(tmp_path):
    import sqlite3
    db = tmp_path / "old.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE events (id TEXT PRIMARY KEY, title TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL, all_day INTEGER NOT NULL, calendar TEXT NOT NULL)")
    c.execute("INSERT INTO events VALUES ('a','Old',?,?,0,'primary')", (NOW.isoformat(), (NOW + timedelta(hours=1)).isoformat()))
    c.commit(); c.close()
    assert Store(db).events()[0].location == ""


def test_save_event_adds_and_edits(tmp_path, monkeypatch):
    from core import gcal
    store = make_store(tmp_path, [])
    seen = {}

    def fake_save(title, start, end, all_day=False, location="", description="", event_id=None, calendar_id="primary"):
        seen.update(title=title, all_day=all_day, event_id=event_id, location=location)
        return Event(event_id or "new1", title, start, end, all_day, "primary", location, description, "")

    monkeypatch.setattr(gcal, "save_event", fake_save)
    body = {"title": " Dentist ", "start": "2026-11-24T10:00:00+13:00", "end": "2026-11-24T11:00:00+13:00",
            "location": "Hamilton"}
    ev = panel.save_event_now(store, body)
    assert ev.id == "new1" and store.events()[0].title == "Dentist" and seen["event_id"] is None
    panel.save_event_now(store, {**body, "id": "new1", "title": "Dentist 2"})
    assert [e.title for e in store.events()] == ["Dentist 2"] and seen["event_id"] == "new1"
    day = panel.save_event_now(store, {"title": "Trip", "all_day": True, "start": "2026-11-25", "end": "2026-11-25"})
    assert day.all_day and day.end - day.start == timedelta(days=1) and day.start.tzinfo
    assert panel.calendar_state(store, NOW, NOW + timedelta(days=5))["events"]


def test_save_event_rejects_bad_forms(tmp_path):
    import pytest
    store = make_store(tmp_path, [])
    good = {"title": "x", "start": "2026-11-24T10:00:00+13:00", "end": "2026-11-24T11:00:00+13:00"}
    for bad in ({**good, "title": " "}, {**good, "end": good["start"]}, {**good, "start": "nope"},
                {**good, "start": "2026-11-24T10:00:00"}):
        with pytest.raises(ValueError):
            panel.save_event_now(store, bad)


def test_old_read_only_token_triggers_new_sign_in(tmp_path, monkeypatch):
    from core import gcal
    tok = tmp_path / "token.json"
    monkeypatch.setattr(gcal, "token_path", lambda: tok)
    tok.write_text(json.dumps({"scopes": ["https://www.googleapis.com/auth/calendar.readonly"]}))
    assert not gcal._token_has_scopes()
    tok.write_text(json.dumps({"scopes": gcal.SCOPES}))
    assert gcal._token_has_scopes()


class FakeTimetable:
    def __init__(self):
        import sqlite3
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute("CREATE TABLE stops (stop_id TEXT, name TEXT, code TEXT)")
        self.conn.executemany("INSERT INTO stops VALUES (?,?,?)", [("14001147", "120 Killarney Rd", "x"), ("14002124", "Opp 187 Ward St", "y")])


def test_setup_tab_routines_settings_places_and_bus(tmp_path):
    import pytest
    store = make_store(tmp_path, [])
    tt = FakeTimetable()
    act = lambda path, body: panel.setup_action(store, path, body, tt)  # noqa: E731
    act("/api/routine/add", {"title": "Feed cats", "time": "07:30", "minutes": 3, "blocker": True, "weekdays": [0, 1]})
    act("/api/setting", {"key": "default_walk_buffer_minutes", "value": 12})
    act("/api/place/set", {"name": "Gym", "minutes": 15})
    act("/api/bus/home", {"stop_id": "14001147"})
    act("/api/bus/dest", {"name": "Work", "stop_id": "14002124", "walk": 9})
    s = panel.setup_state(store, tt)
    assert s["routines"][0]["title"] == "Feed cats" and s["routines"][0]["weekdays"] == "0,1" and s["routines"][0]["blocker"]
    assert s["settings"]["walk"] == 12
    assert s["places"] == [{"name": "gym", "minutes": 15}]
    assert s["bus"]["home"]["name"] == "120 Killarney Rd"
    assert s["bus"]["destinations"] == [{"name": "work", "stop_id": "14002124", "stop": "Opp 187 Ward St", "walk": 9}]
    for path, body in (("/api/routine/add", {"title": "", "minutes": 5}), ("/api/routine/add", {"title": "x", "time": "7pm", "minutes": 5}),
                       ("/api/setting", {"key": "ai_model", "value": 1}), ("/api/setting", {"key": "default_walk_buffer_minutes", "value": 999}),
                       ("/api/bus/home", {"stop_id": "nope"}), ("/api/bus/dest", {"stop_id": "14002124", "walk": 5})):
        with pytest.raises(ValueError):
            act(path, body)
    act("/api/routine/delete", {"id": s["routines"][0]["id"]}); act("/api/place/delete", {"name": "gym"}); act("/api/bus/dest/delete", {"name": "work"})
    s = panel.setup_state(store, tt)
    assert not s["routines"] and not s["places"] and not s["bus"]["destinations"]


def test_delete_event(tmp_path, monkeypatch):
    import pytest
    from core import gcal
    store = make_store(tmp_path, [ev("a", 60), ev("b", 120)])
    gone = []
    monkeypatch.setattr(gcal, "delete_event", lambda event_id, calendar_id="primary": gone.append(event_id))
    assert panel.delete_event_now(store, "a") and gone == ["a"]
    assert [e.id for e in store.events()] == ["b"]
    with pytest.raises(ValueError):
        panel.delete_event_now(store, "")


def test_maps_settings_and_lookup(tmp_path):
    import pytest
    from core import maps
    store = make_store(tmp_path, [])
    assert maps.trip_minutes(store, "gym") is None  # off until set up
    panel.setup_action(store, "/api/maps", {"home": "1 Example St", "region": "Hamilton, New Zealand", "key": "AIza" + "x" * 35}, FakeTimetable())
    st = panel.setup_state(store, FakeTimetable())["maps"]
    assert st == {"has_key": True, "key_ok": True, "home": "1 Example St", "region": "Hamilton, New Zealand"} and "xxxx" not in str(st)
    panel.setup_action(store, "/api/maps", {"home": "1 Example St", "region": "", "key": ""}, FakeTimetable())  # blank keeps key
    assert store.get_setting("maps_api_key") == "AIza" + "x" * 35
    with pytest.raises(ValueError):  # a password autofilled into the box must not be saved as the key
        panel.setup_action(store, "/api/maps", {"home": "x", "key": "my Google password"}, FakeTimetable())
    sent = {}

    def fake_post(body, key):
        sent.update(body=body, key=key)
        return {"routes": [{"duration": "1290s"}]}

    store.set_setting("maps_region_hint", "Hamilton, New Zealand")
    assert maps.trip_minutes(store, "gym", post=fake_post) == 22
    assert sent["body"]["destination"]["address"] == "gym, Hamilton, New Zealand" and sent["key"] == "AIza" + "x" * 35
    assert sent["body"]["travelMode"] == "TRANSIT" and sent["body"]["departureTime"].endswith("Z")
    assert maps.trip_minutes(store, "x", post=lambda b, k: {}) is None
    calls = []
    def transit_empty(b, k):
        calls.append(b["travelMode"])
        return {} if b["travelMode"] == "TRANSIT" else {"routes": [{"duration": "600s"}]}
    assert maps.trip(store, "gym", post=transit_empty) == (10, "DRIVE") and calls == ["TRANSIT", "DRIVE"]
    panel.setup_action(store, "/api/maps", {"clear_key": True}, FakeTimetable())
    assert not maps.configured(store)
    with pytest.raises(ValueError):
        panel.setup_action(store, "/api/maps/test", {}, FakeTimetable())


def test_typical_departure_is_next_weekday_8am():
    from core import maps
    sat = datetime(2026, 11, 21, 11, 0, tzinfo=TZ)
    assert maps._typical_departure(sat) == "2026-11-22T19:00:00Z"  # Monday 8am NZ
    assert maps._typical_departure(datetime(2026, 11, 24, 9, 0, tzinfo=TZ)) == "2026-11-24T19:00:00Z"  # Wed 8am NZ


def test_background_sync_never_opens_a_browser(tmp_path, monkeypatch):
    import pytest
    from core import gcal
    tok = tmp_path / "token.json"
    tok.write_text(json.dumps({"scopes": ["https://www.googleapis.com/auth/calendar.readonly"]}))
    monkeypatch.setattr(gcal, "token_path", lambda: tok)
    with pytest.raises(gcal.SignInNeeded):
        gcal.get_credentials(interactive=False)
