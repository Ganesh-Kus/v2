"""Single-source-of-truth contracts for broker protocol values."""

from __future__ import annotations

from domain.value_objects import InstrumentId
from plugins.brokers.dhan.config import DhanConfig
from plugins.brokers.dhan.constants import (
    DHAN_DEFAULT_BASE_URL,
    DHAN_DEFAULT_GENERATE_TOKEN_URL,
    DHAN_DEFAULT_WS_URL,
    DHAN_DEPTH_20_LEVELS,
    DHAN_DEPTH_20_MAX_INSTRUMENTS,
    DHAN_DEPTH_20_URL,
    DHAN_DEPTH_200_LEVELS,
    DHAN_DEPTH_200_MAX_INSTRUMENTS,
    DHAN_DEPTH_200_URL,
    DHAN_SEGMENT_BY_EXCHANGE,
)
from plugins.brokers.dhan.extensions import DhanDepth20Extension, DhanDepth200Extension
from plugins.brokers.dhan.wire import DhanWire
from plugins.brokers.upstox.adapters.streaming import UpstoxStreamingAdapter
from plugins.brokers.upstox.config import UpstoxConfig
from plugins.brokers.upstox.constants import (
    UPSTOX_DEFAULT_BASE_HFT_URL,
    UPSTOX_DEFAULT_BASE_URL,
    UPSTOX_DEFAULT_BASE_V3_URL,
    UPSTOX_DEFAULT_FEED_AUTHORIZE_URL,
    UPSTOX_DEFAULT_PORTFOLIO_STREAM_AUTHORIZE_URL,
    UPSTOX_DEFAULT_TOKEN_URL,
    UPSTOX_DEFAULT_WS_URL,
    UPSTOX_DEPTH_20_LEVELS,
    UPSTOX_DEPTH_30_LEVELS,
    UPSTOX_ORDER_SEGMENT_BY_EXCHANGE,
    UPSTOX_SEGMENT_BY_EXCHANGE,
    UpstoxMarketMode,
)
from plugins.brokers.upstox.extensions import UpstoxDepth20Extension, UpstoxDepth30Extension
from plugins.brokers.upstox.instrument_adapter import from_instrument_id
from plugins.brokers.upstox.wire import UpstoxWire


def test_dhan_config_defaults_are_provider_constants() -> None:
    config = DhanConfig()
    assert config.base_url == DHAN_DEFAULT_BASE_URL
    assert config.generate_token_url == DHAN_DEFAULT_GENERATE_TOKEN_URL
    assert config.ws_url == DHAN_DEFAULT_WS_URL
    assert config.depth_20_url == DHAN_DEPTH_20_URL
    assert config.depth_200_url == DHAN_DEPTH_200_URL


def test_upstox_config_defaults_are_provider_constants() -> None:
    config = UpstoxConfig()
    assert config.base_url == UPSTOX_DEFAULT_BASE_URL
    assert config.base_hft == UPSTOX_DEFAULT_BASE_HFT_URL
    assert config.base_v3 == UPSTOX_DEFAULT_BASE_V3_URL
    assert config.token_url == UPSTOX_DEFAULT_TOKEN_URL
    assert config.ws_url == UPSTOX_DEFAULT_WS_URL
    assert config.feed_authorize_url == UPSTOX_DEFAULT_FEED_AUTHORIZE_URL
    assert config.portfolio_stream_authorize_url == UPSTOX_DEFAULT_PORTFOLIO_STREAM_AUTHORIZE_URL


def test_depth_extensions_use_canonical_levels() -> None:
    assert DhanDepth20Extension._levels == DHAN_DEPTH_20_LEVELS
    assert DhanDepth200Extension._levels == DHAN_DEPTH_200_LEVELS
    assert UpstoxDepth20Extension._levels == UPSTOX_DEPTH_20_LEVELS
    assert UpstoxDepth30Extension._levels == UPSTOX_DEPTH_30_LEVELS
    assert DHAN_DEPTH_20_MAX_INSTRUMENTS > DHAN_DEPTH_200_MAX_INSTRUMENTS


def test_upstox_stream_modes_are_canonical() -> None:
    wire = UpstoxWire()
    instrument = InstrumentId.parse("NSE:RELIANCE")
    wire.register_key(instrument, "NSE_EQ|RELIANCE")
    adapter = UpstoxStreamingAdapter(wire=wire)
    adapter.stream_depth(instrument, levels=UPSTOX_DEPTH_30_LEVELS)
    adapter.stream(InstrumentId.parse("NSE:RELIANCE"))
    assert adapter._depth_modes["NSE:RELIANCE"] == UpstoxMarketMode.FULL_D30.value


def test_segment_projections_are_canonical() -> None:
    dhan = DhanWire()
    upstox = UpstoxWire()
    instrument = InstrumentId.parse("NSE:RELIANCE")
    assert dhan.get_segment(instrument) == DHAN_SEGMENT_BY_EXCHANGE["NSE"]
    assert upstox.get_segment(instrument) == UPSTOX_SEGMENT_BY_EXCHANGE["NSE"]
    assert (
        from_instrument_id(instrument)["exchange_segment"]
        == UPSTOX_ORDER_SEGMENT_BY_EXCHANGE["NSE"]
    )
