"""Frozen broker capability flags."""

from __future__ import annotations

from dataclasses import dataclass

from domain.enums import AssetClass
from domain.value_objects import Price, Quantity


@dataclass(frozen=True, slots=True)
class BrokerCapabilities:
    supports_market_order: bool = True
    supports_limit_order: bool = True
    supports_stop_order: bool = False
    supports_modify: bool = True
    supports_cancel: bool = True
    supported_asset_classes: frozenset[AssetClass] = frozenset()
    max_order_quantity: Quantity | None = None
    max_order_value: Price | None = None

    # ── Advanced order/account surfaces (honest per-broker; default False) ──
    #
    # Defaults are conservative (False/None) so brokers that haven't wired a
    # surface yet — and Paper, which has none of these — don't silently
    # claim it. Each flag only flips True once the corresponding v2 gateway
    # method actually exists and is verified against the real broker API
    # (see broker_gap_fill_p0-p3 plan) — not merely because the broker's
    # real API supports it in the abstract.
    supports_super_order: bool = False
    supports_forever_order: bool = False
    supports_slice_order: bool = False
    supports_edis: bool = False
    supports_kill_switch: bool = False
    supports_portfolio_stream: bool = False
    supports_batch_market_data: bool = False
    supports_future_chain: bool = False
    supports_news: bool = False
    supports_fundamentals: bool = False
    max_batch_size: int | None = None
