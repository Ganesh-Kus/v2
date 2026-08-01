"""Contracts for the remaining locally verifiable integration work.

No network or credentials are used: provider HTTP behavior is driven by an
injected sender and instrument masters are represented by fixture rows.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.brokers.dhan_instruments import load_dhan_rows
from tradex_v3.brokers.upstox_instruments import load_upstox_rows
from tradex_v3.config import AppConfig, PersistenceConfig
from tradex_v3.domain import (
    CorrelationId,
    Equity,
    Order,
    OrderId,
    OrderSide,
    OrderStatus,
    OrderType,
    Price,
    Quantity,
    TimeInForce,
)
from tradex_v3.domain.errors import SDKError
from tradex_v3.execution import SQLiteIdempotencyGuard, SQLiteOrderStore
from tradex_v3.execution.engine import IdempotencyDuplicate, OrderStore
from tradex_v3.infra.provider_client import ProviderHttpClient
from tradex_v3.runtime.startup import boot


def _order(order_id: str = "o-1") -> Order:
    return Order(
        order_id=OrderId(value=order_id),
        instrument=Equity.of("NSE", "RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("2")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
        status=OrderStatus.FILLED,
        filled_quantity=Quantity(value=Decimal("2")),
    )


def test_sqlite_order_store_round_trips_and_reopens(tmp_path: Path) -> None:
    path = tmp_path / "orders.db"
    store: OrderStore = SQLiteOrderStore(path)
    store.upsert(_order())
    store.close()

    reopened = SQLiteOrderStore(path)
    restored = reopened.get(OrderId(value="o-1"))
    assert restored == _order()
    assert reopened.all_orders() == [_order()]
    reopened.close()
    reopened.close()
    with pytest.raises(RuntimeError, match="closed"):
        reopened.all_orders()


def test_sqlite_idempotency_survives_reopen(tmp_path: Path) -> None:
    path = tmp_path / "idempotency.db"
    correlation = CorrelationId(value="corr-1")
    guard = SQLiteIdempotencyGuard(path)
    assert guard.check_and_reserve(correlation) is None
    guard.record_result(correlation, {"order_id": "o-1"})
    guard.close()

    reopened = SQLiteIdempotencyGuard(path)
    duplicate = reopened.check_and_reserve(correlation)
    assert isinstance(duplicate, IdempotencyDuplicate)
    assert duplicate.result == {"order_id": "o-1"}
    reopened.close()
    reopened.close()
    with pytest.raises(RuntimeError, match="closed"):
        reopened.check_and_reserve(correlation)


def test_sqlite_idempotency_releases_failed_reservation(tmp_path: Path) -> None:
    guard = SQLiteIdempotencyGuard(tmp_path / "idempotency.db")
    correlation = CorrelationId(value="corr-2")
    assert guard.check_and_reserve(correlation) is None
    guard.release(correlation)
    assert guard.check_and_reserve(correlation) is None
    guard.close()


def test_provider_client_composes_auth_retry_rate_and_circuit() -> None:
    responses = iter([(503, {}), (200, {"ok": True})])
    calls: list[str] = []
    tokens = iter(["token-1", "token-1"])

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append(str((kwargs.get("headers") or {}).get("Authorization")))
        return next(responses)

    client = ProviderHttpClient(
        fetch=fetch,
        token_provider=lambda: next(tokens),
        rate_config={"market": {"rate_per_second": 100.0, "capacity": 2}},
        retry_max_attempts=2,
        retry_base_delay=0.0,
        circuit_failure_threshold=2,
    )

    status, body = client.request("GET", "/market", category="market")
    assert (status, body) == (200, {"ok": True})
    assert calls == ["token-1", "token-1"]


def test_provider_client_refreshes_token_on_401() -> None:
    calls: list[str] = []
    tokens = iter(["stale", "fresh"])

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        token = str((kwargs.get("headers") or {}).get("Authorization"))
        calls.append(token)
        return (401, {}) if token == "stale" else (200, {"ok": True})

    rejected: list[str] = []
    client = ProviderHttpClient(
        fetch=fetch,
        token_provider=lambda: next(tokens),
        on_auth_failure=lambda token: rejected.append(token),
    )

    assert client.request("GET", "/orders") == (200, {"ok": True})
    assert calls == ["stale", "fresh"]
    assert rejected == ["stale"]


def test_persistence_enabled_boot_uses_durable_stores(tmp_path: Path) -> None:
    path = tmp_path / "runtime.db"
    context = boot(AppConfig(persistence=PersistenceConfig(path=str(path))))
    assert isinstance(context.order_store, SQLiteOrderStore)
    assert isinstance(context.idempotency_guard, SQLiteIdempotencyGuard)
    context.close()
    context.close()
    assert path.exists()


def test_persistence_is_orders_and_idempotency_only() -> None:
    # Positions/cash are broker-owned and are intentionally not reconstructed
    # from the execution SQLite file yet; this prevents a false durability claim.
    context = boot(AppConfig())
    assert context.cache.all_positions() == []
    context.close()


def test_dhan_rows_map_security_ids_and_derivatives() -> None:
    registry = InstrumentRegistry()
    instruments = load_dhan_rows(
        [
            {
                "SEM_EXM_EXCH_ID": "NSE",
                "SEM_SEGMENT": "E",
                "SEM_TRADING_SYMBOL": "RELIANCE-EQ",
                "SEM_SMST_SECURITY_ID": "2885",
            },
            {
                "SEM_EXM_EXCH_ID": "NSE",
                "SEM_SEGMENT": "D",
                "SEM_TRADING_SYMBOL": "NIFTY",
                "SEM_EXPIRY_DATE": "2026-07-30",
                "SEM_STRIKE_PRICE": "25000",
                "SEM_OPTION_TYPE": "CE",
                "SEM_SMST_SECURITY_ID": "999",
            },
        ],
        registry,
    )
    assert [type(item).__name__ for item in instruments] == ["Equity", "Option"]
    assert registry.resolve("2885") == instruments[0].instrument_id
    assert registry.resolve("999") == instruments[1].instrument_id
    assert instruments[1].expiry == date(2026, 7, 30)


def test_dhan_rows_reject_duplicate_native_key() -> None:
    registry = InstrumentRegistry()
    rows = [
        {"exchange": "NSE", "symbol": "AAA", "security_id": "same"},
        {"exchange": "NSE", "symbol": "BBB", "security_id": "same"},
    ]
    with pytest.raises(SDKError, match="collision"):
        load_dhan_rows(rows, registry)


def test_upstox_rows_reject_incomplete_option() -> None:
    with pytest.raises(ValueError, match="incomplete Upstox option"):
        load_upstox_rows(
            [
                {
                    "instrument_key": "NSE_FO|broken",
                    "exchange": "NSE",
                    "segment": "NSE_FO",
                    "trading_symbol": "NIFTY",
                    "instrument_type": "OPT",
                    "expiry": "2026-07-30",
                }
            ],
            InstrumentRegistry(),
        )


def test_upstox_rows_map_instrument_keys_and_future() -> None:
    registry = InstrumentRegistry()
    instruments = load_upstox_rows(
        [
            {
                "instrument_key": "NSE_EQ|INE002A01018",
                "exchange": "NSE",
                "segment": "NSE_EQ",
                "trading_symbol": "RELIANCE",
                "instrument_type": "EQ",
            },
            {
                "instrument_key": "NSE_FO|123",
                "exchange": "NFO",
                "segment": "NSE_FO",
                "trading_symbol": "NIFTY FUT",
                "instrument_type": "FUT",
                "expiry": "2026-07-30",
            },
        ],
        registry,
    )
    assert [type(item).__name__ for item in instruments] == ["Equity", "Future"]
    assert registry.resolve("NSE_EQ|INE002A01018") == instruments[0].instrument_id
    assert registry.resolve("NSE_FO|123") == instruments[1].instrument_id
