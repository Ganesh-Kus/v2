"""P1: DhanGateway.future_chain / UpstoxGateway.future_chain — delegation to
the instrument adapter's list_futures (no live REST endpoint for either broker)."""

from __future__ import annotations

from unittest.mock import MagicMock

from domain.value_objects import InstrumentId
from plugins.brokers.dhan.config import DhanConfig
from plugins.brokers.dhan.gateway import DhanGateway
from plugins.brokers.upstox.config import UpstoxConfig
from plugins.brokers.upstox.gateway import UpstoxGateway


def test_dhan_gateway_future_chain_delegates() -> None:
    gateway = DhanGateway(config=DhanConfig(allow_live_orders=True))
    mock_conn = MagicMock()
    mock_conn.instruments.list_futures.return_value = ["fake-future"]
    gateway.connection = mock_conn
    underlying = InstrumentId.index("NSE", "NIFTY")
    result = gateway.future_chain(underlying)
    mock_conn.instruments.list_futures.assert_called_once_with(underlying)
    assert result == ["fake-future"]


def test_upstox_gateway_future_chain_delegates() -> None:
    gateway = UpstoxGateway(config=UpstoxConfig(allow_live_orders=True))
    mock_conn = MagicMock()
    mock_conn.instruments.list_futures.return_value = ["fake-future"]
    gateway.connection = mock_conn
    underlying = InstrumentId.index("NSE", "NIFTY")
    result = gateway.future_chain(underlying)
    mock_conn.instruments.list_futures.assert_called_once_with(underlying)
    assert result == ["fake-future"]
