"""MessageLog append/read — durable wiring path used by MessageBus."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from domain.enums import OrderSide
from domain.events import OrderPlaced
from domain.value_objects import ComponentId, InstrumentId, OrderId, Quantity
from infrastructure.message_bus import InMemoryMessageLog, MessageBus, SQLiteMessageLog


@dataclass(frozen=True)
class LoggedEvent:
    name: str
    timestamp: datetime = datetime(2024, 6, 1, 12, 0, tzinfo=UTC)


def test_append_messages_and_read_back() -> None:
    log = InMemoryMessageLog()
    bus = MessageBus(message_log=log)

    a = LoggedEvent("a")
    b = LoggedEvent("b")
    bus.publish(a)
    bus.publish(b)

    got = list(log.read())
    assert got == [a, b]


def test_sqlite_round_trip_reconstructs_typed_domain_event(tmp_path: Path) -> None:
    log = SQLiteMessageLog(tmp_path / "messages.sqlite")
    event = OrderPlaced(
        timestamp=datetime(2024, 6, 1, 12, 0, tzinfo=UTC),
        correlation_id=UUID("550e8400-e29b-41d4-a716-446655440000"),
        source=ComponentId(value="execution"),
        order_id=OrderId(value="ord-1"),
        instrument_id=InstrumentId.equity("NSE", "RELIANCE"),
        side=OrderSide.BUY,
        quantity=Quantity(value=Decimal("100")),
    )

    log.append(event)

    [replayed] = list(log.read())
    assert isinstance(replayed, OrderPlaced)
    assert replayed == event
    assert isinstance(replayed.correlation_id, UUID)
    assert isinstance(replayed.source, ComponentId)
    assert isinstance(replayed.instrument_id, InstrumentId)
    assert isinstance(replayed.quantity, Quantity)
    assert replayed.quantity.value == Decimal("100")


def test_read_filters_by_timestamp_window() -> None:
    log = InMemoryMessageLog()
    early = LoggedEvent("early", timestamp=datetime(2024, 1, 1, tzinfo=UTC))
    mid = LoggedEvent("mid", timestamp=datetime(2024, 6, 1, tzinfo=UTC))
    late = LoggedEvent("late", timestamp=datetime(2024, 12, 1, tzinfo=UTC))
    for msg in (early, mid, late):
        log.append(msg)

    got = list(
        log.read(
            start=datetime(2024, 3, 1, tzinfo=UTC),
            end=datetime(2024, 9, 1, tzinfo=UTC),
        )
    )
    assert got == [mid]


def test_factory_attaches_log_when_persistent_log_enabled() -> None:
    from pathlib import Path

    from config.loader import load_config
    from runtime.factory import RuntimeFactory

    config_dir = Path(__file__).resolve().parents[2] / "config"
    # live profile sets persistent_log: true
    cfg = load_config(config_dir, profile="live")
    assert cfg.components.message_bus.persistent_log is True
    rt = RuntimeFactory.build(cfg)
    assert rt.bus._message_log is not None  # noqa: SLF001
    rt.bus._message_log.clear()  # noqa: SLF001 - clear persisted state from prior runs
    rt.bus.publish(LoggedEvent("logged"))
    got = list(rt.bus._message_log.read())  # noqa: SLF001
    assert len(got) == 1
    assert got[0].name == "logged"
    assert got[0].timestamp == LoggedEvent("logged").timestamp
