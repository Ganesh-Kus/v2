"""P1: honest per-broker BrokerCapabilities flags.

Each flag must match what the v2 gateway actually implements as of the
broker_gap_fill_p0-p3 pass — not what the real broker API supports in the
abstract. In particular: Upstox has no super-order product at all (must
stay False, unlike Dhan); Dhan has no order-update WebSocket (portfolio
stream stays False, unlike Upstox).
"""

from __future__ import annotations

from plugins.brokers.dhan.gateway import DHAN_CAPABILITIES
from plugins.brokers.paper.gateway import PAPER_CAPABILITIES
from plugins.brokers.upstox.gateway import UPSTOX_CAPABILITIES


def test_dhan_capabilities_honest_flags() -> None:
    assert DHAN_CAPABILITIES.supports_super_order is True
    assert DHAN_CAPABILITIES.supports_forever_order is True
    assert DHAN_CAPABILITIES.supports_slice_order is True
    assert DHAN_CAPABILITIES.supports_edis is True
    assert DHAN_CAPABILITIES.supports_kill_switch is True
    assert DHAN_CAPABILITIES.supports_portfolio_stream is False
    assert DHAN_CAPABILITIES.supports_batch_market_data is True
    assert DHAN_CAPABILITIES.supports_future_chain is True
    assert DHAN_CAPABILITIES.supports_news is False
    assert DHAN_CAPABILITIES.supports_fundamentals is False
    assert DHAN_CAPABILITIES.max_batch_size == 1000


def test_upstox_capabilities_honest_flags() -> None:
    # Upstox has no super-order product — must never claim it, unlike Dhan.
    assert UPSTOX_CAPABILITIES.supports_super_order is False
    assert UPSTOX_CAPABILITIES.supports_edis is False
    assert UPSTOX_CAPABILITIES.supports_forever_order is True
    assert UPSTOX_CAPABILITIES.supports_slice_order is True
    assert UPSTOX_CAPABILITIES.supports_kill_switch is True
    assert UPSTOX_CAPABILITIES.supports_portfolio_stream is True
    assert UPSTOX_CAPABILITIES.supports_batch_market_data is True
    assert UPSTOX_CAPABILITIES.supports_future_chain is True
    assert UPSTOX_CAPABILITIES.supports_news is True
    assert UPSTOX_CAPABILITIES.supports_fundamentals is True
    assert UPSTOX_CAPABILITIES.max_batch_size == 500


def test_paper_capabilities_defaults_conservative() -> None:
    # Paper has none of the broker-specific advanced surfaces.
    assert PAPER_CAPABILITIES.supports_super_order is False
    assert PAPER_CAPABILITIES.supports_forever_order is False
    assert PAPER_CAPABILITIES.supports_slice_order is False
    assert PAPER_CAPABILITIES.supports_edis is False
    assert PAPER_CAPABILITIES.supports_kill_switch is False
    assert PAPER_CAPABILITIES.supports_portfolio_stream is False
    assert PAPER_CAPABILITIES.supports_batch_market_data is False
    assert PAPER_CAPABILITIES.supports_future_chain is False


def test_dhan_and_upstox_super_order_diverge() -> None:
    # The exact asymmetry the P0 pass was fixing: Upstox super-order support
    # was a copy-paste of Dhan's real feature onto a broker that has none.
    assert DHAN_CAPABILITIES.supports_super_order != UPSTOX_CAPABILITIES.supports_super_order


def test_dhan_and_upstox_portfolio_stream_diverge() -> None:
    assert DHAN_CAPABILITIES.supports_portfolio_stream != UPSTOX_CAPABILITIES.supports_portfolio_stream
