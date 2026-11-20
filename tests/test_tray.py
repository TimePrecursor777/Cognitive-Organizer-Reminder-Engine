import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

import pytest  # noqa: E402

from core import autostart, notifier, tray  # noqa: E402
from core.models import Event  # noqa: E402
from core.store import Store  # noqa: E402

TZ = timezone(timedelta(hours=13))
NOW = datetime(2026, 11, 23, 9, 0, tzinfo=TZ)


def make_store(tmp_path, *events):
    store = Store(tmp_path / "t.db")
    store.replace_events(list(events))
    return store


def lecture(minutes_away):
    s = NOW + timedelta(minutes=minutes_away)
    return Event("l1", "Lecture", s, s + timedelta(hours=1))


def test_fire_due_notifies_once(tmp_path):
    store = make_store(tmp_path, lecture(15))
    got = []
    first = notifier.fire_due(store, NOW - timedelta(minutes=1), NOW, got.append)
    assert [r.kind for r in first] == ["soon"] and len(got) == 1
    again = notifier.fire_due(store, NOW - timedelta(minutes=1), NOW, got.append)
    assert again == [] and len(got) == 1


def test_fire_due_skips_reminders_older_than_max_age(tmp_path):
    store = make_store(tmp_path, lecture(15))  # its 60-min reminder was 45 min ago
    got = []
    notifier.fire_due(store, NOW - timedelta(hours=5), NOW, got.append)
    assert [r.kind for r in got] == ["soon"]  # not the stale "heads-up"


def test_ring_colour_thresholds():
    assert tray.ring_colour(None) == tray.GREY
    assert tray.ring_colour(5) == tray.RED
    assert tray.ring_colour(20) == tray.AMBER
    assert tray.ring_colour(90) == tray.GREEN


def test_tooltip(tmp_path):
    assert tray.tooltip(make_store(tmp_path), NOW) == "CORE: nothing coming up"
    text = tray.tooltip(make_store(tmp_path, lecture(90)), NOW)
    assert text == "CORE: Lecture in 1 h 30 min" and len(text) <= 127


def test_icon_image_lit_leds():
    pytest.importorskip("PIL")
    img = tray.make_icon_image(0.5, tray.GREEN)
    assert img.size == (64, 64)
    assert img.getpixel((0, 0))[3] == 0  # transparent corners


def test_autostart_script_quotes_paths():
    text = autostart.build_script(r"C:\My Apps\venv\Scripts\pythonw.exe", r"C:\Users\me\CORE\desktop")
    assert 'sh.CurrentDirectory = "C:\\Users\\me\\CORE\\desktop"' in text
    assert '""C:\\My Apps\\venv\\Scripts\\pythonw.exe"" -m core tray' in text
    assert text.rstrip().endswith(", 0, False")


def test_autostart_enable_disable(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert not autostart.is_enabled()
    path = autostart.enable()
    assert path.exists() and autostart.is_enabled() and "core tray" in path.read_text()
    assert autostart.disable() is True and not autostart.is_enabled()
    assert autostart.disable() is False


def test_autostart_needs_windows(monkeypatch):
    monkeypatch.delenv("APPDATA", raising=False)
    with pytest.raises(RuntimeError):
        autostart.startup_dir()


def test_fire_due_includes_task_reminders(tmp_path):
    store = make_store(tmp_path)
    due = datetime(2026, 11, 24, 17, 0, tzinfo=TZ)  # tomorrow is "1 day left" at 9 AM
    store.add_task("Essay", due, NOW)
    got = []
    at_9 = datetime(2026, 11, 23, 9, 0, tzinfo=TZ)
    notifier.fire_due(store, at_9 - timedelta(minutes=1), at_9, got.append)
    assert [r.message for r in got] == ["Essay: 1 day left"]
    notifier.fire_due(store, at_9 - timedelta(minutes=1), at_9, got.append)
    assert len(got) == 1
