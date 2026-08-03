"""Principal-engineer regression contracts for high-risk v3 fixes.

These tests intentionally cover behavior that ordinary happy-path adapter tests
can miss: external durable-token generations, business invalid-token recovery,
write retry safety, cache freshness after writes, and single OMS projection.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.brokers.dhan_client import DhanApiClient
from tradex_v3.brokers.paper import PaperBroker
from tradex_v3.domain import Equity, OrderRequest, OrderSide, OrderType, Price, Quantity
from tradex_v3.domain.value_objects import CorrelationId
from tradex_v3.execution.engine import ExecutionEngine
from tradex_v3.execution.fill_sources import BrokerFillSource
from tradex_v3.execution.position_manager import PositionManager
from tradex_v3.execution.trading_cache import TradingCache
from tradex_v3.infra.provider_client import ProviderHttpClient
from tradex_v3.infra.token_lifecycle import DurableTokenManager


def _request(instrument: Equity, quantity: int = 10) -> OrderRequest:
    return OrderRequest(
        instrument=instrument,
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=Quantity(value=Decimal(quantity)),
        correlation_id=CorrelationId(value=f"corr-{quantity}-{id(instrument)}"),
    )


def test_manager_observes_newer_external_generation(tmp_path: Path) -> None:
    path = tmp_path / "token.json"
    minted = [0]

    def mint() -> str:
        minted[0] += 1
        return f"local-{minted[0]}"

    manager = DurableTokenManager(path, mint=mint)
    assert manager.ensure_token() == "local-1"

    path.write_text(
        json.dumps(
            {
                "generation": 2,
                "token": "external-2",
                "issued_at": "2026-08-03T00:00:00+00:00",
                "expires_at": None,
            }
        )
    )

    assert manager.current() == "external-2"
    assert manager.ensure_token() == "external-2"
    assert minted == [1]


def test_business_invalid_token_refreshes_safe_read_once() -> None:
    calls: list[tuple[str, str]] = []
    minted = iter(("token-1", "token-2"))
    manager = DurableTokenManager(None, mint=lambda: next(minted))

    def fetch(method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        token = str((kwargs.get("headers") or {}).get("access-token", ""))
        calls.append((method, token))
        if token == "token-1":
            return 400, {"errorMessage": "Invalid Token DH-906"}
        return 200, {"ok": True}

    client = ProviderHttpClient(
        fetch=fetch,
        token_provider=manager.ensure_token,
        on_auth_failure=lambda rejected: manager.ensure_token(rejected_token=rejected),
        auth_headers=lambda token: {"access-token": token or ""},
        token_rejection=lambda status, body: status == 400 and "DH-906" in str(body),
    )

    assert client.get("/fundlimit") == (200, {"ok": True})
    assert calls == [("GET", "token-1"), ("GET", "token-2")]


def test_invalid_token_does_not_retry_write() -> None:
    calls: list[str] = []
    minted = [0]

    def fetch(method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        calls.append(method)
        return 401, {"error": "invalid token"}

    def token_provider() -> str:
        minted[0] += 1
        return f"token-{minted[0]}"

    client = ProviderHttpClient(
        fetch=fetch,
        token_provider=token_provider,
        on_auth_failure=lambda _rejected: token_provider(),
    )

    assert client.post("/orders", json={"quantity": 1}) == (401, {"error": "invalid token"})
    assert calls == ["POST"]
    assert minted == [1]


def test_cache_flag_does_not_make_write_auth_retryable() -> None:
    calls: list[str] = []

    def fetch(method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        calls.append(method)
        return 401, {"error": "invalid token"}

    client = ProviderHttpClient(
        fetch=fetch,
        token_provider=lambda: "token",
        on_auth_failure=lambda _rejected: (_ for _ in ()).throw(RuntimeError("refresh blocked")),
        cache_ttl_seconds=60.0,
    )

    assert client.post("/orders", cache_read=True) == (401, {"error": "invalid token"})
    assert calls == ["POST"]


def test_dhan_write_invalidates_cached_reads() -> None:
    instrument = Equity.of("NSE", "RELIANCE")
    registry = InstrumentRegistry()
    registry.register(instrument.instrument_id, {"key": "2885"})
    calls: list[str] = []

    def fetch(method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        calls.append(url)
        if url.endswith("/fundlimit"):
            return 200, {"data": {"availabelBalance": len(calls)}}
        if url.endswith("/orders"):
            return 200, {"orderId": "order-1"}
        raise AssertionError(url)

    http = ProviderHttpClient(fetch=fetch, cache_ttl_seconds=60.0)
    client = DhanApiClient(http=http, registry=registry, client_id="client-1")

    assert client.get_account().balance.amount == Decimal("1")
    assert client.get_account().balance.amount == Decimal("1")
    assert client.submit_order(_request(instrument))
    assert client.get_account().balance.amount == Decimal("3")
    assert calls == ["/fundlimit", "/orders", "/fundlimit"]


def test_broker_owned_paper_projection_is_not_applied_twice() -> None:
    cache = TradingCache()
    broker = PaperBroker(
        starting_cash=Decimal("1000000"),
        cache=cache,
        project_positions=True,
    )
    instrument = Equity.of("NSE", "RELIANCE")
    broker.set_quote(instrument, ltp=Price(value=Decimal("100")))
    engine = ExecutionEngine(
        fill_source=BrokerFillSource(broker),
        position_manager=PositionManager(cache),
        position_cache=cache,
    )

    engine.submit(_request(instrument))

    position = cache.get_position(instrument)
    assert position is not None
    assert position.quantity.value == Decimal("10")


def test_paper_concurrent_orders_keep_cash_and_positions_consistent() -> None:
    cache = TradingCache()
    broker = PaperBroker(
        starting_cash=Decimal("1000000"),
        cache=cache,
        project_positions=True,
    )
    instrument = Equity.of("NSE", "RELIANCE")
    broker.set_quote(instrument, ltp=Price(value=Decimal("100")))
    engine = ExecutionEngine(fill_source=BrokerFillSource(broker))

    with ThreadPoolExecutor(max_workers=8) as pool:
        receipts = list(
            pool.map(lambda index: engine.submit(_request(instrument, index + 1)), range(8))
        )

    assert len(receipts) == 8
    position = broker.get_positions()[0]
    assert position.quantity.value == Decimal(sum(range(1, 9)))
    assert broker.get_account().balance.amount == Decimal("996400")
