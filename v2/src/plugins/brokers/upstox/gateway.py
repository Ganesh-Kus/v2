"""UpstoxGateway — BrokerAdapter facade."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from domain.commands import PlaceOrderCommand
from domain.entities import Account, Bar, Instrument, MarketDepth, Order, Position, Quote
from domain.enums import AssetClass
from domain.value_objects import InstrumentId, OrderId, Price, TimeFrame
from plugins.brokers.common.capabilities import BrokerCapabilities
from plugins.brokers.common.extensions import BrokerExtensions
from plugins.brokers.common.transport import BaseTransport
from plugins.brokers.upstox.auth import UpstoxTokenManager
from plugins.brokers.upstox.config import UpstoxConfig
from plugins.brokers.upstox.connection import UpstoxConnection
from plugins.brokers.upstox.extensions import (
    UpstoxCommonExtensions,
    UpstoxDepth20Extension,
    UpstoxDepth30Extension,
    UpstoxForeverOrderExtension,
    UpstoxSuperOrderExtension,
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
            # Upstox has no distinct 200-level depth product (unlike Dhan).
            # Its real second depth tier is 30-level L3 via a distinct
            # mode="full_d30" feed (NSE-only) — see UpstoxDepth30Extension.
            UpstoxDepth20Extension(_streaming=self.connection.streaming),
            UpstoxDepth30Extension(_streaming=self.connection.streaming),
        )
        # Super-order and forever-order extensions must be registered
        # after extensions is initialized (they need a gateway reference).
        self.extensions.register(UpstoxSuperOrderExtension(self))
        self.extensions.register(UpstoxForeverOrderExtension(self))
        self.extensions.register(UpstoxCommonExtensions(self))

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

    def authenticate(self) -> bool:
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

    def load_instruments(self) -> None:
        self.connection.load_instruments()

    def search(self, query: str) -> list[Instrument]:
        return self.connection.instruments.search(query)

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

    def mass_status(self) -> dict[str, Any]:
        return self.connection.mass_status()

    def token_status(self) -> dict[str, object]:
        """Token health for a liveness probe / warning before mid-session expiry."""
        return self.connection.token_status()

    def capabilities(self) -> BrokerCapabilities:
        return UPSTOX_CAPABILITIES

    # ── Gap-fill: SDK methods missing from v2 ──────────────────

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
        return self.connection.options.get_expiries(instrument_id)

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

    def place_slice_order(self, command: dict[str, Any]) -> Any:
        self._require_live_orders()
        return self.connection.orders.place_slice_order(command)

    def place_super_order(self, body: dict[str, Any]) -> Any:
        self._require_live_orders()
        return self.connection.orders.place_super_order(body)

    def cancel_super_order(self, order_id: str, leg_name: str = "ENTRY") -> Any:
        self._require_live_orders()
        return self.connection.orders.cancel_super_order(order_id, leg_name)

    def modify_super_order(self, order_id: str, body: dict[str, Any]) -> Any:
        self._require_live_orders()
        return self.connection.orders.modify_super_order(order_id, body)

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

    # ── eDIS ──────────────────────────────────

    def generate_tpin(self, instrument_id: InstrumentId, txn_type: str = "BUY") -> dict[str, Any]:
        return self.connection.orders.generate_tpin(instrument_id, txn_type)

    def open_browser_for_tpin(self, instrument_id: InstrumentId, txn_type: str = "BUY") -> dict[str, Any]:
        return self.connection.orders.open_browser_for_tpin(instrument_id, txn_type)

    def edis_inquiry(self, instrument_id: InstrumentId, txn_type: str = "BUY") -> dict[str, Any]:
        return self.connection.orders.edis_inquiry(instrument_id, txn_type)
