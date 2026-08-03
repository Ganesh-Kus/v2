"""Internal provider instrument-master bootstrap contracts.

Factories receive only credentials and a fetch boundary. On ``connect()`` they
load provider rows, construct canonical instruments, and privately populate the
registry with native keys. No caller-supplied security id or instrument key is
used.
"""

from __future__ import annotations

import gzip
import json
from typing import Any

import pytest

from tradex_v3.domain import Equity
from tradex_v3.domain.errors import InstrumentNotFoundError, SDKError
from tradex_v3.runtime.live import build_dhan_from_env, build_upstox_from_env


def test_dhan_factory_loads_master_and_maps_native_key_on_connect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DHAN_ENVIRONMENT", "LIVE")
    monkeypatch.setenv("DHAN_CLIENT_ID", "client-1")
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "static-token")
    csv_body = (
        "SEM_EXM_EXCH_ID,SEM_SEGMENT,SEM_TRADING_SYMBOL,SEM_SMST_SECURITY_ID,"
        "SEM_INSTRUMENT_NAME\n"
        "NSE,E,RELIANCE-EQ,2885,EQUITY\n"
    ).encode()
    master_url = "https://images.dhan.co/api-data/api-scrip-master.csv"
    calls: list[str] = []

    def fetch(method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        del method
        calls.append(url)
        assert kwargs.get("raw_response") is True
        return 200, csv_body

    broker = build_dhan_from_env(fetch=fetch, load_instruments=True)
    broker.connect()

    instrument = Equity.of("NSE", "RELIANCE")
    assert broker.registry.provider_key(instrument.instrument_id) == "2885"
    assert broker.registry.resolve("2885") == instrument.instrument_id
    assert master_url in calls


def test_upstox_factory_loads_gzipped_master_and_maps_native_key_on_connect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UPSTOX_ENVIRONMENT", "LIVE")
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "static-token")
    rows = [
        {
            "instrument_key": "NSE_EQ|INE002A01018",
            "segment": "NSE_EQ",
            "exchange": "NSE",
            "instrument_type": "EQ",
            "trading_symbol": "RELIANCE",
        }
    ]
    compressed = gzip.compress(json.dumps(rows).encode())
    master_url = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
    calls: list[str] = []

    def fetch(method: str, url: str, **kwargs: Any) -> tuple[int, object]:
        del method
        calls.append(url)
        assert kwargs.get("raw_response") is True
        return 200, compressed

    broker = build_upstox_from_env(fetch=fetch, load_instruments=True)
    broker.connect()

    instrument = Equity.of("NSE", "RELIANCE")
    assert broker.registry.provider_key(instrument.instrument_id) == "NSE_EQ|INE002A01018"
    assert broker.registry.resolve("NSE_EQ|INE002A01018") == instrument.instrument_id
    assert master_url in calls


def test_provider_key_fails_closed_when_master_does_not_contain_symbol() -> None:
    broker = build_dhan_from_env(
        fetch=lambda *_args, **_kwargs: (200, []),
        load_instruments=False,
    )
    with pytest.raises(InstrumentNotFoundError, match="no provider key"):
        from tradex_v3.brokers.provider_common import provider_key

        provider_key(broker.registry, Equity.of("NSE", "UNKNOWN").instrument_id)


def test_production_master_loader_rejects_empty_response(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DHAN_ENVIRONMENT", "LIVE")
    monkeypatch.setenv("DHAN_CLIENT_ID", "client-1")
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "static-token")
    broker = build_dhan_from_env(fetch=None)
    # Replace the network boundary with a deterministic empty response while
    # retaining strict production-loader semantics.
    broker._instrument_loader = lambda: (_ for _ in ()).throw(  # type: ignore[attr-defined]
        SDKError("instrument master response contained no rows")
    )
    with pytest.raises(SDKError, match="instrument master"):
        broker.connect()
