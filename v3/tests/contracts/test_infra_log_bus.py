"""MessageLog + EventBus branch contract tests (F23, D-22).

Closes the coverage gaps in ``infra/message_log.py`` (was 64%) and
``infra/bus.py`` (was 77%): SQLite read-range/session/clear, repr-fallback
serialization, the _deserialize fallback, InMemory read filters, bus
publish-with-log append, replay with/without a log, type-mismatch skip, and
inactive-subscription cancel.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tradex_v3.infra.bus import EventBus
from tradex_v3.infra.message_log import (
    InMemoryMessageLog,
    MessageEnvelope,
    SQLiteMessageLog,
    _deserialize,
)


def _now() -> datetime:
    """Real-now-relative helper; both logs stamp rows with datetime.now(UTC)."""
    return datetime.now(UTC)


# ---------------------------------------------------------------------------
# MessageLog — serialization helpers + InMemory filters
# ---------------------------------------------------------------------------


def test_deserialize_invalid_json_falls_back_to_raw() -> None:
    assert _deserialize("not-json{{") == "not-json{{"
    assert _deserialize('{"ok": true}') == {"ok": True}


def test_in_memory_read_with_start_end_filters() -> None:
    log = InMemoryMessageLog()
    log.append({"m": 1})
    log.append({"m": 2})
    entries = list(log.read(start=_now() - timedelta(minutes=1), end=_now()))
    assert len(entries) == 2
    assert all(isinstance(e, MessageEnvelope) for e in entries)


def test_in_memory_read_session_filters_by_id() -> None:
    log = InMemoryMessageLog()
    log.append({"session_id": "s1", "m": 1})
    log.append({"session_id": "s2", "m": 2})
    log.append({"m": 3})  # no session_id -> None
    assert [e["m"] for e in log.read_session("s1")] == [1]
    assert [e["m"] for e in log.read_session("s2")] == [2]
    assert list(log.read_session("missing")) == []


# ---------------------------------------------------------------------------
# MessageLog — SQLite: append variants + range/session/clear
# ---------------------------------------------------------------------------


def test_sqlite_serialization_variants(tmp_path) -> None:
    log = SQLiteMessageLog(tmp_path / "variants.db")
    log.append({"session_id": "s1", "payload": 10})  # dict
    log.append({"no_session": True})  # dict without session_id
    log.append("plain-string")  # no to_dict -> repr fallback
    entries = list(log.read())
    assert len(entries) == 3
    assert entries[2].message == {"__repr__": "'plain-string'"}
    assert list(log.read_session("s1"))[0] == {"session_id": "s1", "payload": 10}
    log.close()


def test_sqlite_read_with_range_and_clear(tmp_path) -> None:
    log = SQLiteMessageLog(tmp_path / "range.db")
    log.append({"m": 1})
    log.append({"m": 2})
    start = _now() - timedelta(minutes=1)
    end = _now() + timedelta(minutes=1)
    assert len(list(log.read(start=start, end=end))) == 2
    log.clear()
    assert list(log.read()) == []
    log.close()


# ---------------------------------------------------------------------------
# EventBus — log append, replay, type mismatch, inactive cancel
# ---------------------------------------------------------------------------


def test_bus_publish_appends_to_log_and_replay_delivers() -> None:
    log = InMemoryMessageLog()
    bus = EventBus(message_log=log)
    received: list[object] = []
    bus.subscribe(int, received.append)
    bus.publish(42)
    assert len(list(log.read())) == 1
    # replay through a fresh bus bound to the same log
    bus2 = EventBus(message_log=log)
    replayed: list[object] = []
    bus2.subscribe(int, replayed.append)
    bus2.replay()
    assert replayed == [42]
    # replay must not re-append history into the same log it reads from
    assert len(list(log.read())) == 1


def test_bus_replay_without_log_is_noop() -> None:
    bus = EventBus()
    bus.replay()  # must not raise
    assert bus.stopped is False


def test_bus_type_mismatch_is_skipped() -> None:
    bus = EventBus()
    received: list[object] = []
    bus.subscribe(int, received.append)
    bus.publish("not-an-int")
    assert received == []


def test_bus_inactive_cancel_is_idempotent() -> None:
    bus = EventBus()
    received: list[object] = []
    sub = bus.subscribe(int, received.append)
    sub.cancel()
    sub.cancel()  # already inactive -> no-op
    bus.publish(1)
    assert received == []
    assert sub.active is False
