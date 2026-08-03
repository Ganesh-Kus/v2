"""UpstoxGateway — BrokerAdapter facade."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from domain.commands import PlaceOrderCommand
from domain.entities import Account, Bar, Instrument, MarketDepth, Order, Position, Quote
from domain.enums import AssetClass
from domain.ports.types import BrokerSnapshot
from domain.value_objects import InstrumentId, OrderId, Price, TimeFrame
from plugins.brokers.common.capabilities import BrokerCapabilities
from plugins.brokers.common.extensions import BrokerExtensions
from plugins.brokers.common.transport import BaseTransport
from plugins.brokers.upstox.auth import UpstoxTokenManager
from plugins.brokers.upstox.config import UpstoxConfig
from plugins.brokers.upstox.connection import UpstoxConnection
from plugins.brokers.upstox.constants import UPSTOX_MAX_BATCH_SIZE
from plugins.brokers.upstox.extensions import (
    UpstoxCommonExtensions,
    UpstoxDepth20Extension,
    UpstoxDepth30Extension,
    UpstoxForeverOrderExtension,
)

UPSTOX_CAPABILITIES = BrokerCapabilities(
    supports_market_order=True,
    supports_limit_order=True,
    supports_stop_order=True,
    supports_modify=True,
    supports_cancel=True,
    # Reflects the real wire surface (verified in upstox/wire.py + adapters):
    # NSE/BSE equity+derivatives, NFO/BFO F&O, MCX commodity futures/options,
    # NCD_FO currency. Historical + live market data supported for all.
    supported_asset_classes=frozenset(
        {AssetClass.EQUITY, AssetClass.DERIVATIVE, AssetClass.COMMODITY, AssetClass.CURRENCY}
    ),
    # Honest per-broker flags (verified against real Upstox API in the P0-P1
    # broker gap-fill pass — see broker_gap_fill_p0-p3 plan). Upstox has no
    # super-order product at all — supports_super_order stays False (the
    # base default), unlike Dhan.
    supports_forever_order=True,  # real GTT: POST/PUT/DELETE /order/gtt/*
    supports_slice_order=True,  # client-side multi-place; Upstox has no server-side slice
    supports_kill_switch=True,  # GET/PUT /user/kill-switch
    supports_portfolio_stream=True,  # separate authorized order-update WS
    supports_batch_market_data=True,  # GET /v3/market-quote/ltp, /market-quote/quotes
    supports_future_chain=True,  # derived from the instrument master
    supports_news=True,  # GET /news
    supports_fundamentals=True,  # GET /fundamentals/{isin}/{statement}
    max_batch_size=UPSTOX_MAX_BATCH_SIZE,  # real API's multi-key cap (UDAPI100042/43)
)


class UpstoxGateway:
    def __init__(
        self,
        config: UpstoxConfig | None = None,
        transport: BaseTransport | None = None,
        token_manager: UpstoxTokenManager | None = None,
        ws_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self.connection = UpstoxConnection(
            config=config,
            transport=transport,
            token_manager=token_manager,
            ws_factory=ws_factory,
        )
        self.extensions = BrokerExtensions(
            UpstoxForeverOrderExtension(self),
            UpstoxCommonExtensions(self),
            # Upstox has no distinct 200-level depth product (unlike Dhan).
            # Its real second depth tier is 30-level L3 via a distinct
            # mode="full_d30" feed (NSE-only) — see UpstoxDepth30Extension.
            UpstoxDepth20Extension(_streaming=self.connection.streaming),
            UpstoxDepth30Extension(_streaming=self.connection.streaming),
        )

    def extension(self, ext_type: type) -> Any:
        """Look up an Upstox-specific capability by type."""
        return self.extensions.get(ext_type)

    def connect(self) -> None:
        self.connection.connect()
        # Proactive first-load: warm the instrument master on connect so the
        # first ltp()/quote()/order call never pays the download latency.
        # Run off the caller thread — a cold cache means a ~28 MB Dhan
        # CSV (or 3.6 MB Upstox gz) download that must NOT block
        # connect() in a live trading loop. The lazy ensure_fresh() on each
        # data/order method still blocks if a caller needs symbols before the
        # background warm-load finishes (same as before).
        import threading

        threading.Thread(target=self.ensure_fresh, daemon=True).start()

    def _authenticate(self) -> bool:
        """Private: verifies the live token via a real GET /funds call.

        Not on the public BrokerAdapter surface — token freshness for every
        normal request is already handled per-call via the connection's
        token_provider, so application code never needs this. Only the LIVE
        boot gate (``runtime/startup.py``) and the diagnostic probe
        (``tradex/check_connection.py``) are meant to call it.
        """
        return self.connection.authenticate()

    def close(self) -> None:
        self.connection.disconnect()

    def disconnect(self) -> None:
        self.close()

    def ensure_fresh(self, *, force_refresh: bool = False) -> None:
        """Lazy auto-load of the instrument master on first use.

        The gateway triggers the complete.json download/registration the first
        time any market-data or order method is called, so callers never have
        to remember to call ``load_instruments()`` manually. The connection's
        own lock makes this safe to call on every request.
        """
        self.connection.ensure_fresh(force_refresh=force_refresh)

    def get_quote(self, instrument_id: InstrumentId) -> Quote:
        self.ensure_fresh()
        return self.connection.market_data.get_quote(instrument_id)

    def ltp(self, instrument_id: InstrumentId) -> Price:
        self.ensure_fresh()
        return self.connection.market_data.get_ltp(instrument_id)

    def depth(self, instrument_id: InstrumentId) -> MarketDepth:
        self.ensure_fresh()
        return self.connection.market_data.get_depth(instrument_id)

    def ltp_batch(self, instrument_ids: list[InstrumentId]) -> dict[InstrumentId, Price]:
        """Native multi-key LTP via ``GET /v3/market-quote/ltp`` (chunked at ≤500)."""
        self.ensure_fresh()
        return self.connection.market_data.get_batch_ltp(instrument_ids)

    def quote_batch(self, instrument_ids: list[InstrumentId]) -> dict[InstrumentId, Quote]:
        """Native multi-key quote via ``GET /market-quote/quotes`` (chunked at ≤500)."""
        self.ensure_fresh()
        return self.connection.market_data.get_batch_quote(instrument_ids)

    def history(
        self,
        instrument_id: InstrumentId,
        timeframe: TimeFrame,
        start: datetime,
        end: datetime,
    ) -> list[Bar]:
        self.ensure_fresh()
        return self.connection.market_data.get_history(instrument_id, timeframe, start, end)

    def place_order(self, command: PlaceOrderCommand) -> OrderId:
        if not self.connection.config.allow_live_orders:
            raise RuntimeError(
                "Live orders disabled; set UpstoxConfig.allow_live_orders=True "
                "(env UPSTOX_ALLOW_LIVE_ORDERS=true) to enable"
            )
        self.ensure_fresh()
        return self.connection.orders.place_order(command)

    def submit_order(self, command: PlaceOrderCommand) -> OrderId:
        return self.place_order(command)

    def cancel_order(self, order_id: OrderId) -> None:
        self.connection.orders.cancel_order(order_id)

    def modify_order(self, order_id: OrderId, command: PlaceOrderCommand) -> None:
        self.connection.orders.modify_order(order_id, command)

    def get_order(self, order_id: OrderId) -> Order:
        return self.connection.orders.get_order(order_id)

    def get_orderbook(self) -> list[Order]:
        return self.connection.orders.get_orderbook()

    def get_positions(self) -> list[Position]:
        return self.connection.portfolio.get_positions()

    def get_holdings(self) -> list[Position]:
        return self.connection.portfolio.get_holdings()

    def get_funds(self) -> Account:
        return self.connection.portfolio.get_funds()

    def get_balance(self) -> Account:
        return self.get_funds()

    def profile(self) -> dict[str, Any]:
        return self.connection.portfolio.get_profile()

    def load_instruments(self) -> None:
        self.connection.load_instruments()

    def search(self, query: str) -> list[Instrument]:
        return self.connection.instruments.search(query)

    def future_chain(self, underlying: InstrumentId) -> list[Instrument]:
        """Future contracts on *underlying*, from the loaded instrument master
        (no live REST endpoint for this — Upstox has none)."""
        self.ensure_fresh()
        return self.connection.instruments.list_futures(underlying)

    def stream(
        self,
        instrument_id: InstrumentId,
        on_quote: Callable[[Quote], None] | None = None,
    ) -> None:
        self.connection.streaming.stream(instrument_id, on_quote)

    def unstream(self, instrument_id: InstrumentId) -> None:
        self.connection.streaming.unstream(instrument_id)

    def stream_order(self, on_order: Callable[[Order], None] | None = None) -> None:
        self.connection.streaming.stream_order(on_order)

    # ── Live-order guard ──────────────────────────────────────

    def _require_live_orders(self) -> None:
        if not self.connection.config.allow_live_orders:
            raise RuntimeError(
                "Live orders disabled; set UpstoxConfig.allow_live_orders=True "
                "(env UPSTOX_ALLOW_LIVE_ORDERS=true) to enable"
            )

    def mass_status(self) -> BrokerSnapshot:
        return self.connection.mass_status()

    def token_status(self) -> dict[str, object]:
        """Token health for a liveness probe / warning before mid-session expiry."""
        return self.connection.token_status()

    def capabilities(self) -> BrokerCapabilities:
        return UPSTOX_CAPABILITIES

    # ── Extended methods not in the core BrokerAdapter protocol ──

    def get_order_list(
        self,
        *,
        status: str = "ALL",
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> list[Any]:
        return self.connection.orders.get_order_list(
            status=status, from_date=from_date, to_date=to_date
        )

    def get_order_by_correlation_id(self, correlation_id: str) -> Any:
        return self.connection.orders.get_order_by_correlation_id(correlation_id)

    def get_trade_history(
        self,
        instrument_id: InstrumentId,
        *,
        from_date: str,
        to_date: str,
    ) -> list[Any]:
        return self.connection.orders.get_trade_history(
            instrument_id, from_date=from_date, to_date=to_date
        )

    def get_trade_book(self) -> list[dict[str, Any]]:
        return self.connection.portfolio.get_trade_book()

    def get_ledger(self, from_date: str, to_date: str) -> list[dict[str, Any]]:
        return self.connection.portfolio.get_ledger(from_date=from_date, to_date=to_date)

    def fund_limits(self) -> dict[str, Any]:
        return self.connection.portfolio.get_fund_limits()

    def get_fund_limits(self) -> dict[str, Any]:
        return self.fund_limits()

    def margin_calculator(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.connection.portfolio.get_margin_requirement(body=body)

    def convert_position(
        self,
        instrument_id: InstrumentId,
        *,
        from_product: str,
        to_product: str,
        quantity: int,
    ) -> dict[str, Any]:
        return self.connection.portfolio.convert_position(
            instrument_id=instrument_id,
            from_product=from_product,
            to_product=to_product,
            quantity=quantity,
        )

    def expiry_list(self, instrument_id: InstrumentId) -> list[str]:
        """Option expiry dates, derived from the instrument master (the real
        ``/option/expiry`` REST endpoint is deprecated/HTTP 400 — see
        ``UpstoxInstrumentAdapter.list_expiries``)."""
        self.ensure_fresh()
        return self.connection.instruments.list_expiries(instrument_id)

    def option_chain(self, instrument_id: InstrumentId, expiry: str) -> dict[str, Any]:
        return self.connection.options.get_option_chain(instrument_id, expiry)

    def expired_options_data(
        self,
        instrument_id: InstrumentId,
        expiry_flag: str,
        expiry_code: int,
        strike: str,
        option_type: str,
        from_date: str,
        to_date: str,
        required_data: list[str] | None = None,
        interval: int | None = None,
    ) -> dict[str, Any]:
        return self.connection.options.get_expired_options_data(
            instrument_id,
            expiry_flag,
            expiry_code,
            strike,
            option_type,
            from_date,
            to_date,
            required_data=required_data,
            interval=interval,
        )

    def place_slice_order(
        self, command: PlaceOrderCommand, *, slice_quantity: int | None = None
    ) -> list[OrderId]:
        """Client-side sliced placement — Upstox has no server-side slice endpoint."""
        self._require_live_orders()
        self.ensure_fresh()
        return self.connection.orders.place_slice_order(command, slice_quantity=slice_quantity)

    def place_forever(self, body: dict[str, Any]) -> Any:
        self._require_live_orders()
        return self.connection.orders.place_forever(body)

    def modify_forever(self, order_id: str, body: dict[str, Any]) -> Any:
        self._require_live_orders()
        return self.connection.orders.modify_forever(order_id, body)

    def cancel_forever(self, order_id: str) -> Any:
        self._require_live_orders()
        return self.connection.orders.cancel_forever(order_id)

    def get_forever(self) -> list[Any]:
        return self.connection.orders.get_forever()

    def kill_switch(self, enable: bool = True) -> dict[str, Any]:
        self._require_live_orders()
        return self.connection.orders.kill_switch(enable)

    def status_kill_switch(self) -> dict[str, Any]:
        return self.connection.orders.status_kill_switch()

    # ── Risk / account (P2) ────────────────────────────

    def exit_all(self) -> dict[str, Any]:
        """Close all positions and cancel all orders via ALL-segment kill-switch
        deactivation (Upstox has no dedicated /exitall endpoint, unlike Dhan)."""
        self._require_live_orders()
        return self.connection.orders.exit_all()

    def place_cover_order(self, command: PlaceOrderCommand, *, stop_loss_price: Any) -> OrderId:
        """Cover order emulation — client-side stop-loss attached to a normal
        entry order (Upstox has no native bracket/cover product)."""
        if not self.connection.config.allow_live_orders:
            raise RuntimeError(
                "Live orders disabled; set UpstoxConfig.allow_live_orders=True "
                "(env UPSTOX_ALLOW_LIVE_ORDERS=true) to enable"
            )
        self.ensure_fresh()
        return self.connection.orders.place_cover_order(command, stop_loss_price=stop_loss_price)

    def exit_cover_order(self, order_id: OrderId) -> None:
        self.connection.orders.exit_cover_order(order_id)

    # ── Static IP management (P2) ──────────────────────

    def get_static_ip(self) -> dict[str, Any]:
        return self.connection.orders.get_static_ip()

    def set_static_ip(self, primary: str, secondary: str | None = None) -> dict[str, Any]:
        self._require_live_orders()
        return self.connection.orders.set_static_ip(primary, secondary)

    # ── Extras (P3): news, fundamentals, IPO, MF, payouts, market intel ────

    def get_news(
        self,
        *,
        category: str = "holdings",
        symbol: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        instrument_keys: list[str] | None = None,
    ) -> list[Any]:
        return self.connection.extras.get_news(
            category=category,
            symbol=symbol,
            from_date=from_date,
            to_date=to_date,
            instrument_keys=instrument_keys,
        )

    def get_financials(self, isin: str, statement: str = "P&L") -> dict[str, Any]:
        return self.connection.extras.get_financials(isin, statement)

    def get_balance_sheet(self, isin: str) -> dict[str, Any]:
        return self.connection.extras.get_balance_sheet(isin)

    def get_pnl_statement(self, isin: str) -> dict[str, Any]:
        return self.connection.extras.get_pnl(isin)

    def get_cash_flow(self, isin: str) -> dict[str, Any]:
        return self.connection.extras.get_cash_flow(isin)

    def get_ratios(self, isin: str) -> dict[str, Any]:
        return self.connection.extras.get_ratios(isin)

    def get_ipo_data(self, status: str = "open") -> list[Any]:
        return self.connection.extras.get_ipo_data(status)

    def get_mf_holdings(self) -> list[Any]:
        return self.connection.extras.get_mf_holdings()

    def place_mf_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Buy mutual fund units — moves real money."""
        self._require_live_orders()
        return self.connection.extras.place_mf_order(payload)

    def get_payouts(self) -> list[Any]:
        return self.connection.extras.get_payouts()

    def initiate_payout(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Withdraw funds — moves real money."""
        self._require_live_orders()
        return self.connection.extras.initiate_payout(payload)

    def modify_payout(self, payout_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self._require_live_orders()
        return self.connection.extras.modify_payout(payout_id, payload)

    def cancel_payout(self, payout_id: str) -> dict[str, Any]:
        self._require_live_orders()
        return self.connection.extras.cancel_payout(payout_id)

    def get_pcr(
        self, instrument_key: str, expiry: str, date: str, *, bucket_interval: int = 1
    ) -> dict[str, Any]:
        return self.connection.extras.get_pcr(
            instrument_key, expiry, date, bucket_interval=bucket_interval
        )

    def get_max_pain(
        self, instrument_key: str, expiry: str, date: str, *, bucket_interval: int = 1
    ) -> dict[str, Any]:
        return self.connection.extras.get_max_pain(
            instrument_key, expiry, date, bucket_interval=bucket_interval
        )

    def get_oi(self, instrument_key: str, expiry: str, date: str) -> dict[str, Any]:
        return self.connection.extras.get_oi(instrument_key, expiry, date)

    def get_fii_flow(
        self, *, data_type: str = "NSE_FO|INDEX_FUTURES", interval: str = "1D"
    ) -> dict[str, Any]:
        return self.connection.extras.get_fii_flow(data_type=data_type, interval=interval)

    def get_dii_flow(self, *, interval: str = "1D") -> dict[str, Any]:
        return self.connection.extras.get_dii_flow(interval=interval)

    def get_smartlist_futures(
        self,
        *,
        asset_type: str = "INDEX",
        category: str = "TOP_TRADED",
        page_number: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        return self.connection.extras.get_smartlist_futures(
            asset_type=asset_type, category=category, page_number=page_number, page_size=page_size
        )

    def get_smartlist_options(
        self,
        *,
        asset_type: str = "INDEX",
        category: str = "TOP_TRADED",
        page_number: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        return self.connection.extras.get_smartlist_options(
            asset_type=asset_type, category=category, page_number=page_number, page_size=page_size
        )
