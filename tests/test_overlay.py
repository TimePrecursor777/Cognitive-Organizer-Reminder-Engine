import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from core import notifier, overlay  # noqa: E402
from core.store import Store  # noqa: E402

TZ = timezone(timedelta(hours=13))
NOW = datetime(2026, 11, 23, 7, 0, tzinfo=TZ)


def store_with_bus(minutes_away=40):
    s = Store(":memory:")
    s.add_task("Bus 3", NOW + timedelta(minutes=minutes_away), NOW, is_anchor=True)
    return s  # walk buffer 8, so the door is 8 minutes before the bus


def test_countdown_text():
    t = NOW + timedelta(minutes=5, seconds=20)
    assert overlay.countdown_text(t, NOW) == "5 min"
    assert overlay.countdown_text(NOW + timedelta(seconds=30), NOW) == "under 1 min"
    assert overlay.countdown_text(NOW - timedelta(seconds=1), NOW) == "now"


def test_heads_up_then_leave_card_once_each():
    s = store_with_bus(40)  # bus 07:40, door 07:32, heads-up 07:22
    assert overlay.cards_due(s, NOW + timedelta(minutes=10)) == []
    heads = overlay.cards_due(s, NOW + timedelta(minutes=22))
    assert [c.kind for c in heads] == ["headsup"]
    assert "Bus 3 leaves at 07:40" in heads[0].detail and heads[0].deadline == NOW + timedelta(minutes=32)
    assert overlay.cards_due(s, NOW + timedelta(minutes=23)) == []  # only once
    go = overlay.cards_due(s, NOW + timedelta(minutes=32))
    assert [c.kind for c in go] == ["leave"] and go[0].deadline == NOW + timedelta(minutes=40)
    assert go[0].button == "I'm going"


def test_woken_from_sleep_shows_only_the_newest_card():
    s = store_with_bus(40)
    cards = overlay.cards_due(s, NOW + timedelta(minutes=33))
    assert [c.kind for c in cards] == ["leave"]


def test_nothing_stale_pops_up_after_the_bus_has_gone():
    s = store_with_bus(40)
    assert overlay.cards_due(s, NOW + timedelta(minutes=70)) == []


def test_runway_skips_go_when_the_card_announces_it():
    s = store_with_bus(40)
    seen = []
    notifier.fire_runway(s, NOW + timedelta(minutes=33), seen.append, skip=("go",))
    assert not any("Time to go" in t for t in seen)
    notifier.fire_runway(s, NOW + timedelta(minutes=34), seen.append)
    assert any("Time to go" in t for t in seen)
