"""Tests for SQLite MessageLog."""

from __future__ import annotations

import tempfile
from datetime import datetime, timedelta, UTC
from decimal import Decimal
from pathlib import Path

import pytest

from domain.events import OrderPlaced, OrderFilled
from domain.enums import OrderSide
from domain.value_objects import CorrelationId, InstrumentId, OrderId, Price, Quantity
from infrastructure.message_log import MessageLog


class TestMessageLog:
    def test_append_and_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = MessageLog(Path(tmp) / "test.db")
            try:
                msg = OrderPlaced(
                    timestamp=datetime.now(UTC),
                    correlation_id=CorrelationId(value="550e8400-e29b-41d4-a716-446655440000"),
                    order_id=OrderId(value="ord-1"),
                    instrument_id=InstrumentId.parse("NSE:RELIANCE"),
                    side=OrderSide.BUY,
                    quantity=Quantity(value=Decimal("100")),
                )
                log.append(msg)

                messages = list(log.read())
                assert len(messages) == 1
                assert isinstance(messages[0], OrderPlaced)
                assert messages[0].order_id == OrderId(value="ord-1")
                assert messages[0].instrument_id == InstrumentId.parse("NSE:RELIANCE")
            finally:
                log.close()

    def test_read_time_range(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = MessageLog(Path(tmp) / "test.db")
            try:
                base = datetime(2026, 1, 1, 9, 15, tzinfo=UTC)
                for i in range(5):
                    msg = OrderFilled(
                        timestamp=base + timedelta(seconds=i),
                        correlation_id=CorrelationId(value="550e8400-e29b-41d4-a716-446655440000"),
                        order_id=OrderId(value=f"ord-{i}"),
                        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
                        side=OrderSide.BUY,
                        filled_qty=Quantity(value=Decimal("100")),
                        avg_price=Price(value=Decimal("2500.00")),
                    )
                    log.append(msg)

                # Read only middle 3
                start = base + timedelta(seconds=1)
                end = base + timedelta(seconds=3)
                messages = list(log.read(start=start, end=end))
                assert len(messages) == 3
                assert isinstance(messages[0], OrderFilled)
            finally:
                log.close()

    def test_multiple_appends_persist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            log = MessageLog(path)
            try:
                msg1 = OrderPlaced(
                    timestamp=datetime.now(UTC),
                    correlation_id=CorrelationId(value="550e8400-e29b-41d4-a716-446655440000"),
                    order_id=OrderId(value="ord-1"),
                    instrument_id=InstrumentId.parse("NSE:RELIANCE"),
                    side=OrderSide.BUY,
                    quantity=Quantity(value=Decimal("100")),
                )
                log.append(msg1)
            finally:
                log.close()

            # Reopen and verify
            log2 = MessageLog(path)
            try:
                messages = list(log2.read())
                assert len(messages) == 1
            finally:
                log2.close()

    def test_wal_mode_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = MessageLog(Path(tmp) / "test.db")
            try:
                # Verify WAL mode is active without reaching into implementation state.
                import sqlite3

                with sqlite3.connect(Path(tmp) / "test.db") as conn:
                    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
                assert mode == "wal"
            finally:
                log.close()