"""DhanGateway — BrokerAdapter facade over DhanConnection."""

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
from plugins.brokers.dhan.auth import DhanTokenManager
from plugins.brokers.dhan.config import DhanConfig
from plugins.brokers.dhan.connection import DhanConnection
from plugins.brokers.dhan.constants import DHAN_MAX_BATCH_SIZE
from plugins.brokers.dhan.extensions import (
    DhanCommonExtensions,
    DhanDepth20Extension,
    DhanDepth200Extension,
    DhanForeverOrderExtension,
    DhanSuperOrderExtension,
)

DHAN_CAPABILITIES = BrokerCapabilities(
    supports_market_order=True,
    supports_limit_order=True,
    supports_stop_order=True,
    supports_modify=True,
    supports_cancel=True,
    # Reflects the real wire surface (verified in dhan/wire.py + adapters):
    # NSE/BSE equity+derivatives, NFO/BFO F&O, MCX commodity futures/options,
    # CDS/BCD currency. Historical + live market data supported for all.
    supported_asset_classes=frozenset(
        {AssetClass.EQUITY, AssetClass.DERIVATIVE, AssetClass.COMMODITY, AssetClass.CURRENCY}
    ),
    # Honest per-broker flags (verified against real Dhan API in the P0-P1
    # broker gap-fill pass — see broker_gap_fill_p0-p3 plan).
    supports_super_order=True,
    supports_forever_order=True,
    supports_slice_order=True,  # real server-side POST /orders/slicing
    supports_edis=True,
    supports_kill_switch=True,
    supports_portfolio_stream=False,  # Dhan has no order-update WS; polling only
    supports_batch_market_data=True,  # POST /marketfeed/ltp|quote
    supports_future_chain=True,  # derived from the instrument master
    max_batch_size=DHAN_MAX_BATCH_SIZE,
)


class DhanGateway:
    def __init__(
        self,
        config: DhanConfig | None = None,
        transport: BaseTransport | None = None,
        token_manager: DhanTokenManager | None = None,
        ws_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self.connection = DhanConnection(
            config=config,
            transport=transport,
            token_manager=token_manager,
            ws_factory=ws_factory,
        )
        self.extensions = BrokerExtensions(
            DhanDepth20Extension(_streaming=self.connection.depth_20),
            DhanDepth200Extension(_streaming=self.connection.depth_200),
        )
        # Super-order and forever-order extensions must be registered
        # after extensions is initialized (they need a gateway reference).
        self.extensions.register(DhanSuperOrderExtension(self))
        self.extensions.register(DhanForeverOrderExtension(self))
        self.extensions.register(DhanCommonExtensions(self))

    def extension(self, ext_type: type) -> Any:
        """Look up a Dhan-specific capability (super orders, EDIS, ...) by type."""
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

        The gateway triggers the scrip-master download/registration the first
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
        """Native batch LTP via ``POST /marketfeed/ltp`` — single call for multiple symbols."""
        self.ensure_fresh()
        return self.connection.market_data.get_batch_ltp(instrument_ids)

    def quote_batch(self, instrument_ids: list[InstrumentId]) -> dict[InstrumentId, Quote]:
        """Native batch quote via ``POST /marketfeed/quote`` — single call for multiple symbols."""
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
                "Live orders disabled; set DhanConfig.allow_live_orders=True "
                "(env DHAN_ALLOW_LIVE_ORDERS=true) to enable"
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

    # ── Options surface (broker-specific; not on BrokerAdapter protocol) ──

    def expiry_list(self, instrument_id: InstrumentId) -> list[str]:
        self.ensure_fresh()
        return self.connection.options.get_expiries(instrument_id)

    def option_chain(self, instrument_id: InstrumentId, expiry: str) -> dict[str, Any]:
        self.ensure_fresh()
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
        self.ensure_fresh()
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

    # ── Advanced orders / kill switch (broker-specific) ───────────────────

    def _require_live_orders(self) -> None:
        if not self.connection.config.allow_live_orders:
            raise RuntimeError(
                "Live orders disabled; set DhanConfig.allow_live_orders=True "
                "(env DHAN_ALLOW_LIVE_ORDERS=true) to enable"
            )

    def place_slice_order(self, command: PlaceOrderCommand) -> Any:
        self._require_live_orders()
        self.ensure_fresh()
        return self.connection.orders.place_slice_order(command)

    def place_super_order(self, body: dict[str, Any]) -> Any:
        self._require_live_orders()
        self.ensure_fresh()
        return self.connection.orders.place_super_order(body)

    def get_super_order_list(self) -> list[Any]:
        return self.connection.orders.get_super_order_list()

    def cancel_super_order(self, order_id: str, leg_name: str = "ENTRY") -> Any:
        self._require_live_orders()
        return self.connection.orders.cancel_super_order(order_id, leg_name)

    def place_forever(self, body: dict[str, Any]) -> Any:
        self._require_live_orders()
        self.ensure_fresh()
        return self.connection.orders.place_forever(body)

    def modify_forever(self, order_id: str, body: dict[str, Any]) -> Any:
        self._require_live_orders()
        self.ensure_fresh()
        return self.connection.orders.modify_forever(order_id, body)

    def cancel_forever(self, order_id: str) -> Any:
        self._require_live_orders()
        return self.connection.orders.cancel_forever(order_id)

    def get_forever(self) -> list[Any]:
        return self.connection.orders.get_forever()

    def kill_switch(self, enable: bool = True) -> dict[str, Any]:
        """Broker-side kill switch (HTTP). Distinct from ExecutionEngine.trip_kill_switch."""
        self._require_live_orders()
        return self.connection.orders.kill_switch(enable)

    def status_kill_switch(self) -> dict[str, Any]:
        return self.connection.orders.status_kill_switch()

    # ── Safety + portfolio extras ─────────────────────────────────────────

    def margin_calculator(self, body: dict[str, Any]) -> dict[str, Any]:
        self.ensure_fresh()
        return self.connection.portfolio.get_margin_requirement(body)

    def fund_limits(self) -> dict[str, Any]:
        return self.connection.portfolio.get_fund_limits()

    def ledger(self, from_date: str, to_date: str) -> list[dict[str, Any]]:
        return self.connection.portfolio.get_ledger(from_date, to_date)

    def trade_book(self) -> list[dict[str, Any]]:
        return self.connection.portfolio.get_trade_book()

    def convert_position(self, body: dict[str, Any]) -> dict[str, Any]:
        self._require_live_orders()
        self.ensure_fresh()
        return self.connection.portfolio.convert_position(body)

    def profile(self) -> dict[str, Any]:
        return self.connection.portfolio.get_profile()

    def load_instruments(self) -> None:
        self.connection.load_instruments()

    def search(self, query: str) -> list[Instrument]:
        return self.connection.instruments.search(query)

    def future_chain(self, underlying: InstrumentId) -> list[Instrument]:
        """Future contracts on *underlying*, from the loaded instrument master
        (no live REST endpoint for this — Dhan has none)."""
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

    def mass_status(self) -> BrokerSnapshot:
        return self.connection.mass_status()

    def token_status(self) -> dict[str, object]:
        """Token health for a liveness probe / warning before mid-session expiry."""
        return self.connection.token_status()

    def capabilities(self) -> BrokerCapabilities:
        return DHAN_CAPABILITIES

    # ── Extended methods not in the core BrokerAdapter protocol ──

    def modify_super_order(self, order_id: str, body: dict[str, Any]) -> Any:
        """Modify a super-order leg via PUT /super/orders/{order_id}."""
        self._require_live_orders()
        return self.connection.orders.modify_super_order(order_id, body)

    def get_order_list(
        self,
        *,
        status: str = "ALL",
        from_date: str | None = None,
        to_date: str | None = None,
        sector: str | None = None,
    ) -> list[Any]:
        """Fetch order list via GET /orders."""
        return self.connection.orders.get_order_list(
            status=status, from_date=from_date, to_date=to_date, sector=sector
        )

    def get_order_by_correlation_id(self, correlation_id: str) -> Any:
        """Fetch a single order by its correlation ID."""
        return self.connection.orders.get_order_by_correlation_id(correlation_id)

    def get_trade_history(
        self,
        instrument_id: InstrumentId,
        *,
        from_date: str,
        to_date: str,
    ) -> list[Any]:
        """Fetch trade history for an instrument."""
        return self.connection.orders.get_trade_history(
            instrument_id, from_date=from_date, to_date=to_date
        )

    # ── eDIS ──────────────────────────────────────────

    def generate_tpin(self) -> dict[str, Any]:
        """Generate TPIN for eDIS authorization via POST /edis/tpin."""
        return self.connection.orders.generate_tpin()

    def authorize_edis(self, isin: str, quantity: int, exchange: str) -> dict[str, Any]:
        """Authorize eDIS for selling holdings via POST /edis/authorize."""
        return self.connection.orders.authorize_edis(isin, quantity, exchange)

    def edis_status(self, isin: str) -> dict[str, Any]:
        """Check eDIS authorization status via GET /edis/status/{isin}."""
        return self.connection.orders.edis_status(isin)

    # ── Risk / account (P2) ────────────────────────────

    def exit_all(self) -> dict[str, Any]:
        """Close all positions and cancel all orders via POST /exitall."""
        self._require_live_orders()
        return self.connection.orders.exit_all()

    def configure_pnl_exit(
        self,
        *,
        profit_value: Any = None,
        loss_value: Any = None,
        product_types: list[str] | None = None,
        enable_kill_switch: bool = False,
    ) -> dict[str, Any]:
        self._require_live_orders()
        return self.connection.orders.configure_pnl_exit(
            profit_value=profit_value,
            loss_value=loss_value,
            product_types=product_types,
            enable_kill_switch=enable_kill_switch,
        )

    def stop_pnl_exit(self) -> dict[str, Any]:
        self._require_live_orders()
        return self.connection.orders.stop_pnl_exit()

    def get_pnl_exit(self) -> dict[str, Any]:
        return self.connection.orders.get_pnl_exit()

    def place_conditional_trigger(self, body: dict[str, Any]) -> dict[str, Any]:
        self._require_live_orders()
        return self.connection.orders.place_conditional_trigger(body)

    def modify_conditional_trigger(self, alert_id: str, body: dict[str, Any]) -> dict[str, Any]:
        self._require_live_orders()
        return self.connection.orders.modify_conditional_trigger(alert_id, body)

    def delete_conditional_trigger(self, alert_id: str) -> bool:
        self._require_live_orders()
        return self.connection.orders.delete_conditional_trigger(alert_id)

    def get_conditional_trigger(self, alert_id: str) -> dict[str, Any]:
        return self.connection.orders.get_conditional_trigger(alert_id)

    def get_all_conditional_triggers(self) -> list[Any]:
        return self.connection.orders.get_all_conditional_triggers()

    def place_alert(self, body: dict[str, Any]) -> dict[str, Any]:
        self._require_live_orders()
        return self.connection.orders.place_alert(body)

    def get_alert(self, alert_id: str) -> dict[str, Any]:
        return self.connection.orders.get_alert(alert_id)

    def list_alerts(self) -> list[Any]:
        return self.connection.orders.list_alerts()

    def delete_alert(self, alert_id: str) -> bool:
        self._require_live_orders()
        return self.connection.orders.delete_alert(alert_id)

    # ── IP management (P2) ─────────────────────────────

    def set_ip(self, ip_address: str, ip_type: str) -> dict[str, Any]:
        self._require_live_orders()
        return self.connection.orders.set_ip(ip_address, ip_type)

    def modify_ip(self, ip_address: str, ip_type: str) -> dict[str, Any]:
        self._require_live_orders()
        return self.connection.orders.modify_ip(ip_address, ip_type)

    def get_ip(self) -> list[Any]:
        return self.connection.orders.get_ip()
