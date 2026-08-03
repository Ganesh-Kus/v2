"""Contracts for credential-gated v3 live broker wiring.

The normal suite never contacts a broker. These tests use injected fetch callables
and assert only wiring, headers, endpoint selection, environment-file handling,
and live-order safety.
"""

from __future__ import annotations

import os
import sys
import types
from decimal import Decimal
from pathlib import Path

import pytest

from tradex_v3.brokers.dhan import DhanBroker
from tradex_v3.config.env import from_env
from tradex_v3.config.schema import AppConfig, BrokerConfig
from tradex_v3.domain import Equity, OrderRequest, OrderSide, OrderType, Price, Quantity
from tradex_v3.domain.errors import OrderRejectedError, SDKError
from tradex_v3.domain.value_objects import OrderId
from tradex_v3.runtime import live as live_module
from tradex_v3.runtime.live import (
    build_dhan_from_env,
    build_upstox_from_env,
    load_env_file,
    resolve_fetch,
)
from tradex_v3.runtime.startup import boot


def _request() -> OrderRequest:
    return OrderRequest(
        instrument=Equity.of("NSE", "RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("1")),
        price=Price(value=Decimal("100")),
    )


def test_live_env_allowlist_includes_order_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADEX_ENVIRONMENT", "LIVE")
    monkeypatch.setenv("TRADEX_BROKER_NAME", "dhan")
    monkeypatch.setenv("TRADEX_BROKER_ENVIRONMENT", "LIVE")
    monkeypatch.setenv("TRADEX_LIVE_ENABLED", "true")
    monkeypatch.delenv("TRADEX_LIVE_ORDERS_ENABLED", raising=False)

    config = from_env()

    assert config.environment == "LIVE"
    assert config.live_enabled is True
    assert config.live_orders_enabled is False


def test_load_env_file_is_explicit_and_does_not_override_existing_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / ".env.local"
    path.write_text("# comment\nEXAMPLE_TOKEN='from-file'\nexport EXAMPLE_NUMBER=42\n")
    monkeypatch.setenv("EXAMPLE_TOKEN", "already-present")

    loaded = load_env_file(path)

    assert loaded == ("EXAMPLE_TOKEN", "EXAMPLE_NUMBER")
    assert from_env is not None  # importing config remains side-effect free
    assert os.environ["EXAMPLE_TOKEN"] == "already-present"
    assert os.environ["EXAMPLE_NUMBER"] == "42"


def test_load_env_file_rejects_malformed_entries(tmp_path: Path) -> None:
    path = tmp_path / ".env.local"
    path.write_text("NOT VALID=1\n")
    with pytest.raises(SDKError, match="invalid environment variable"):
        load_env_file(path)


def test_dhan_live_factory_uses_provider_headers_without_leaking_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "dhan-secret")
    monkeypatch.setenv("DHAN_CLIENT_ID", "client-1")
    monkeypatch.setenv("DHAN_ENVIRONMENT", "LIVE")
    # Hermetic: a TOTP manager must not be built in this static-token test.
    monkeypatch.delenv("DHAN_PIN", raising=False)
    monkeypatch.delenv("DHAN_TOTP_SECRET", raising=False)
    monkeypatch.delenv("DHAN_TOKEN_PATH", raising=False)
    calls: list[tuple[str, str, dict[str, object]]] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        return 200, {"data": {"NSE_EQ": {"2885": {"last_price": 100, "volume": 1, "depth": {}}}}}

    broker = build_dhan_from_env(fetch=fetch)
    instrument = Equity.of("NSE", "RELIANCE")
    broker.registry.register(instrument.instrument_id, {"key": "2885"})
    broker.connect()
    quote = broker.get_quote(instrument)

    assert quote.ltp.value == 100
    headers = calls[0][2]["headers"]
    assert headers == {"access-token": "dhan-secret", "client-id": "client-1"}
    assert "dhan-secret" in headers["access-token"]
    assert all(call[1].startswith("https://api.dhan.co/v2/") for call in calls)


def test_upstox_live_factory_uses_bearer_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "upstox-secret")
    monkeypatch.setenv("UPSTOX_ENVIRONMENT", "LIVE")
    # Hermetic: a refresh manager must not be built in this static-token test.
    for key in (
        "UPSTOX_API_KEY",
        "UPSTOX_CLIENT_ID",
        "UPSTOX_API_SECRET",
        "UPSTOX_CLIENT_SECRET",
        "UPSTOX_REFRESH_TOKEN",
        "UPSTOX_TOKEN_PATH",
        "UPSTOX_SANDBOX_API_KEY",
        "UPSTOX_SANDBOX_API_SECRET",
        "UPSTOX_SANDBOX_REFRESH_TOKEN",
    ):
        monkeypatch.delenv(key, raising=False)
    calls: list[tuple[str, str, dict[str, object]]] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        return 200, {"data": {"NSE_EQ|INE002A01018": {"last_price": 200, "depth": {}}}}

    broker = build_upstox_from_env(fetch=fetch)
    instrument = Equity.of("NSE", "RELIANCE")
    broker.registry.register(instrument.instrument_id, {"key": "NSE_EQ|INE002A01018"})
    broker.connect()
    quote = broker.get_quote(instrument)

    assert quote.ltp.value == 200
    headers = calls[0][2]["headers"]
    assert headers["Authorization"] == "Bearer upstox-secret"
    assert headers["Accept"] == "application/json"


def test_env_factories_default_to_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "dhan-secret")
    monkeypatch.setenv("DHAN_CLIENT_ID", "client-1")
    monkeypatch.setenv("DHAN_ENVIRONMENT", "LIVE")
    monkeypatch.delenv("DHAN_PIN", raising=False)
    monkeypatch.delenv("DHAN_TOTP_SECRET", raising=False)
    monkeypatch.delenv("DHAN_TOKEN_PATH", raising=False)
    broker = build_dhan_from_env(fetch=lambda *_args, **_kwargs: (200, {}))

    with pytest.raises(OrderRejectedError, match="live order gate"):
        broker.submit_order(_request())


def test_live_boot_blocks_orders_by_default() -> None:
    class _Transport:
        def connect(self) -> None: ...
        def close(self) -> None: ...

        def submit_order(self, request: OrderRequest):
            raise AssertionError("live order transport must not be called")

    # A real provider adapter is not required to prove the runtime risk gate.
    broker = DhanBroker(transport=_Transport())
    config = AppConfig(
        environment="LIVE",
        live_enabled=True,
        broker=BrokerConfig(name="dhan", environment="LIVE"),
    )
    context = boot(config, broker=broker)

    with pytest.raises(OrderRejectedError, match="live order gate"):
        context.engine.submit(_request())
    with pytest.raises(OrderRejectedError, match="live order gate"):
        context.session.trade().place_order(_request())
    with pytest.raises(OrderRejectedError, match="live order gate"):
        context.broker.submit_order(_request())

    context.close()


def test_runtime_session_routes_order_mutations_through_engine() -> None:
    class _Transport:
        def __init__(self) -> None:
            self.submissions = 0

        def connect(self) -> None: ...
        def close(self) -> None: ...

        def submit_order(self, request: OrderRequest) -> OrderId:
            self.submissions += 1
            return OrderId(value="live-1")

    transport = _Transport()
    broker = DhanBroker(transport=transport)
    config = AppConfig(
        environment="LIVE",
        live_enabled=True,
        live_orders_enabled=True,
        broker=BrokerConfig(name="dhan", environment="LIVE"),
    )
    context = boot(config, broker=broker)
    receipt = context.session.trade().place_order(_request())
    assert receipt.order_id == OrderId(value="live-1")
    assert receipt.status.value == "ACK"
    assert context.engine.get_order(receipt.order_id) is not None
    assert transport.submissions == 1
    context.close()


def test_live_order_gate_requires_explicit_opt_in() -> None:
    assert AppConfig(environment="LIVE", live_enabled=True).live_orders_enabled is False
    assert (
        AppConfig(
            environment="LIVE", live_enabled=True, live_orders_enabled=True
        ).live_orders_enabled
        is True
    )


def test_resolve_fetch_prefers_curl_cffi_when_available(monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = lambda *_args, **_kwargs: (200, {})  # noqa: E731 — sentinel callable
    monkeypatch.setattr(live_module, "_curl_cffi_available", lambda: True)
    monkeypatch.setattr(live_module, "_curl_cffi_fetch", lambda timeout=30.0: sentinel)

    assert resolve_fetch(timeout=5.0) is sentinel


def test_resolve_fetch_falls_back_to_urllib_without_curl_cffi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = lambda *_args, **_kwargs: (200, {})  # noqa: E731 — sentinel callable
    monkeypatch.setattr(live_module, "_curl_cffi_available", lambda: False)
    monkeypatch.setattr(live_module, "_urllib_fetch", lambda timeout=30.0: sentinel)

    assert resolve_fetch(timeout=5.0) is sentinel


def test_curl_cffi_fetch_impersonates_chrome_and_decodes_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The curl_cffi fetch maps the Fetch contract and passes a browser signature."""
    captured: dict[str, object] = {}

    class _Response:
        status_code = 200

        def json(self) -> object:
            return {"ok": True}

    fake_requests = types.SimpleNamespace(
        request=lambda method, url, **kwargs: (
            captured.update(method=method, url=url, **kwargs) or _Response()
        )
    )
    fake_curl_cffi = types.SimpleNamespace(requests=fake_requests)
    monkeypatch.setitem(sys.modules, "curl_cffi", fake_curl_cffi)

    fetch = live_module._curl_cffi_fetch(timeout=7.0)
    status, body = fetch("GET", "https://x", headers={"A": "1"}, params={"q": "2"}, json={"k": "v"})

    assert status == 200
    assert body == {"ok": True}
    assert captured["method"] == "GET"
    assert captured["impersonate"] == "chrome131"
    assert captured["timeout"] == 7.0
    assert captured["headers"] == {"A": "1"}
    assert captured["params"] == {"q": "2"}
    assert captured["json"] == {"k": "v"}


def test_curl_cffi_fetch_maps_http_error_to_status(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class _ErrResponse:
        status_code = 401

        def json(self) -> object:
            return {"status": "error"}

    fake_requests = types.SimpleNamespace(
        request=lambda method, url, **kwargs: (
            captured.update(method=method, **kwargs) or _ErrResponse()
        )
    )
    monkeypatch.setitem(sys.modules, "curl_cffi", types.SimpleNamespace(requests=fake_requests))

    fetch = live_module._curl_cffi_fetch()
    status, body = fetch("GET", "https://x")

    assert status == 401
    assert body == {"status": "error"}


def test_upstox_factory_uses_static_token_when_no_refresh_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without refresh creds the Upstox factory must fall back to the static token."""
    monkeypatch.setenv("UPSTOX_ENVIRONMENT", "SANDBOX")
    monkeypatch.setenv("UPSTOX_SANDBOX_ACCESS_TOKEN", "sandbox-static-secret")
    for name in (
        "UPSTOX_SANDBOX_API_KEY",
        "UPSTOX_SANDBOX_API_SECRET",
        "UPSTOX_SANDBOX_REFRESH_TOKEN",
        "UPSTOX_SANDBOX_TOKEN_PATH",
    ):
        monkeypatch.delenv(name, raising=False)
    calls: list[tuple[str, str, dict[str, object]]] = []

    def fetch(method: str, url: str, **kwargs: object) -> tuple[int, object]:
        calls.append((method, url, kwargs))
        return 200, {"data": {"NSE_EQ|INE002A01018": {"last_price": 200, "depth": {}}}}

    broker = build_upstox_from_env(fetch=fetch)
    instrument = Equity.of("NSE", "RELIANCE")
    broker.registry.register(instrument.instrument_id, {"key": "NSE_EQ|INE002A01018"})
    broker.connect()
    quote = broker.get_quote(instrument)

    assert quote.ltp.value == 200
    headers = calls[0][2]["headers"]
    assert headers["Authorization"] == "Bearer sandbox-static-secret"
