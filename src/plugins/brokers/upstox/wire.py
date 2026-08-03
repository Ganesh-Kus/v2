"""Upstox native dict ↔ domain types."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from domain.commands import PlaceOrderCommand
from domain.entities import Account, DepthLevel, MarketDepth, Order, Position, Quote
from domain.enums import OrderSide, OrderStatus, OrderType, ProductType, TimeInForce
from domain.value_objects import (
    AccountId,
    CorrelationId,
    InstrumentId,
    Money,
    OrderId,
    Price,
    Quantity,
)
from plugins.brokers.common.constants import DEFAULT_CURRENCY
from plugins.brokers.common.instruments import InMemoryInstrumentResolver
from plugins.brokers.common.quote_normalize import normalize_quote
from plugins.brokers.common.wire import BaseWireAdapter
from plugins.brokers.upstox.constants import UPSTOX_SEGMENT_BY_EXCHANGE
from shared.errors import MappingError

# Upstox has no distinct "MARGIN" product beyond MTF — ProductType.MARGIN is
# intentionally unmapped here and raises from_place_command() if used.
_PRODUCT_TYPE_UPSTOX: dict[ProductType, str] = {
    ProductType.INTRADAY: "I",
    ProductType.DELIVERY: "D",
    ProductType.MTF: "MTF",
    ProductType.COVER_ORDER: "CO",
}

_STATUS: dict[str, OrderStatus] = {
    "open": OrderStatus.SUBMITTED,
    "complete": OrderStatus.FILLED,
    "rejected": OrderStatus.REJECTED,
    "cancelled": OrderStatus.CANCELLED,
    "trigger pending": OrderStatus.SUBMITTED,
    "after_market_order_req_received": OrderStatus.SUBMITTED,
    "queued": OrderStatus.SUBMITTED,
    "pending": OrderStatus.PENDING,
    "expired": OrderStatus.CANCELLED,
}


def _corr(raw: object) -> CorrelationId:
    text = str(raw or "")
    try:
        return CorrelationId(value=UUID(text))
    except (ValueError, AttributeError):
        return CorrelationId(value=uuid5(NAMESPACE_URL, text or "upstox-unknown"))


class UpstoxWire:
    def __init__(self) -> None:
        self._resolver = InMemoryInstrumentResolver()

    def get_segment(self, instrument_id: InstrumentId) -> str:
        # The spot index itself (not a derivative on an index) resolves via the
        # shared registry; everything else uses the exchange→segment map.
        from plugins.brokers.common.index_map import is_pure_index, upstox_index_segment

        if is_pure_index(instrument_id):
            seg = upstox_index_segment(instrument_id.underlying)
            if seg:
                return seg
        exchange = instrument_id.value.split(":")[0] if ":" in instrument_id.value else "NSE"
        return UPSTOX_SEGMENT_BY_EXCHANGE.get(exchange, UPSTOX_SEGMENT_BY_EXCHANGE["NSE"])

    def instrument_key(self, instrument_id: InstrumentId) -> str:
        # Only the spot index itself resolves from the shared registry — a
        # derivative on an index (NFO:NIFTY:…) must hit the instrument master.
        from plugins.brokers.common.index_map import index_upstox_key, is_pure_index

        if is_pure_index(instrument_id):
            key = index_upstox_key(instrument_id.underlying)
            if key is not None:
                return key
        return self._resolver.resolve_ref(instrument_id).require("instrument_key")

    def register_key(
        self,
        instrument_id: InstrumentId,
        key: str,
        *,
        symbol: str | None = None,
        exchange: str | None = None,
        instrument_type: str | None = None,
        underlying: str | None = None,
        expiry: str | None = None,
        strike: Any | None = None,
        option_type: str | None = None,
        canonical_symbol: str | None = None,
    ) -> None:
        self._resolver.register(
            instrument_id,
            {"instrument_key": key},
            symbol=symbol,
            exchange=exchange,
            instrument_type=instrument_type,
            underlying=underlying,
            expiry=expiry,
            strike=strike,
            option_type=option_type,
            canonical_symbol=canonical_symbol,
        )

    def register_bulk(self, rows: list[dict], *, source: str = "bulk") -> None:
        """Atomic bulk load — see InMemoryInstrumentResolver.load_from_rows."""
        self._resolver.load_from_rows(rows, source=source)

    def register_security(
        self,
        instrument_id: InstrumentId,
        key: str,
        **kwargs: Any,
    ) -> None:
        """Alias for :meth:`register_key` — kept for backward compatibility
        with code that uses the DhanWire naming convention.
        """
        self.register_key(instrument_id, key, **kwargs)

    def _canon_iid(self, raw_id: str) -> InstrumentId:
        """Resolve raw Upstox instrument_key to canonical EXCHANGE:SYMBOL InstrumentId.

        Never guesses — a miss means the instrument master isn't loaded or the
        id is unknown, and callers must see that instead of a fabricated symbol.
        """
        canonical = self._resolver.reverse("instrument_key", raw_id)
        if canonical is not None:
            return canonical
        raise MappingError(f"no canonical instrument for Upstox instrument_key={raw_id!r}")

    def reverse_instrument_key(self, instrument_key: str) -> InstrumentId | None:
        """Non-raising variant of :meth:`_canon_iid` for WS tick dispatch.

        A live feed can carry a key for an instrument the local master hasn't
        loaded (or a segment not yet registered) — the caller (streaming
        adapter) should skip that tick, not crash the whole connection.
        """
        return self._resolver.reverse("instrument_key", instrument_key)

    def response_key(self, instrument_id: InstrumentId) -> str:
        """Best-effort ``EXCHANGE:SYMBOL`` guess for Upstox quote/ltp rows.

        This only matches for equities, where the canonical symbol and
        Upstox's native trading-symbol happen to coincide. For futures/
        options/indices, Upstox's real row key is its own native
        trading-symbol (e.g. ``"MCX_FO:CRUDEOILM26SEP11200CE"``, glued
        date+strike+right with no separators) which is NOT reliably
        reconstructible from the canonical InstrumentId — see
        ``_extract_row`` for how the mismatch case is actually handled.
        """
        exchange = instrument_id.value.split(":")[0] if ":" in instrument_id.value else "NSE"
        symbol = (
            instrument_id.value.split(":", 1)[1]
            if ":" in instrument_id.value
            else instrument_id.value
        )
        return f"{UPSTOX_SEGMENT_BY_EXCHANGE.get(exchange, UPSTOX_SEGMENT_BY_EXCHANGE['NSE'])}:{symbol}"

    def _extract_row(
        self, native: Mapping[str, Any], instrument_id: InstrumentId
    ) -> Mapping[str, Any]:
        """Extract this instrument's row from a REST quote/ltp/depth response.

        Upstox nests the row under ``data`` keyed by ITS OWN native
        trading-symbol, which ``response_key()`` can only guess correctly for
        equities (see its docstring). Rather than trust that guess, mirror
        the proven legacy approach (``UpstoxDomainMapper.to_quote``): every
        v2 call site here requests exactly one ``instrument_key``, so a
        single-instrument response always has exactly one row in ``data`` —
        take it regardless of what its native key string looks like.

        A WS tick payload has no ``data`` wrapper at all (the row's own
        fields are top-level), so ``data`` here is just ``native`` itself —
        real rows have many fields, so the ``len(data) == 1`` branch never
        misfires on that shape; it falls straight to the last line, which is
        already the correct row.
        """
        data = native.get("data", native)
        if not isinstance(data, Mapping):
            return {}
        key = self.response_key(instrument_id)
        if key in data:
            return data[key]
        if len(data) == 1:
            return next(iter(data.values()))
        return data

    def to_quote(self, native: Mapping[str, Any], *, instrument_id: InstrumentId) -> Quote:
        row = self._extract_row(native, instrument_id)
        depth = row.get("depth", {}) if isinstance(row, Mapping) else {}
        buys = depth.get("buy") or [{"price": row.get("last_price", 0), "quantity": 0}]
        sells = depth.get("sell") or [{"price": row.get("last_price", 0), "quantity": 0}]
        return normalize_quote(
            {
                "bid": buys[0]["price"],
                "ask": sells[0]["price"],
                "bid_size": buys[0].get("quantity", 0),
                "ask_size": sells[0].get("quantity", 0),
                "timestamp": row.get("timestamp"),
            },
            instrument_id=instrument_id,
        )

    def to_ltp(self, native: Mapping[str, Any], *, instrument_id: InstrumentId) -> Price:
        row = self._extract_row(native, instrument_id)
        return Price(value=Decimal(str(row.get("last_price", row.get("ltp", 0)))))

    def to_depth(self, native: Mapping[str, Any], *, instrument_id: InstrumentId) -> MarketDepth:
        row = self._extract_row(native, instrument_id)
        depth = row.get("depth", row)
        bids = tuple(
            DepthLevel(
                price=Price(value=Decimal(str(b["price"]))),
                quantity=Quantity(value=Decimal(str(b.get("quantity", 0)))),
            )
            for b in (depth.get("buy") or [])
        )
        asks = tuple(
            DepthLevel(
                price=Price(value=Decimal(str(a["price"]))),
                quantity=Quantity(value=Decimal(str(a.get("quantity", 0)))),
            )
            for a in (depth.get("sell") or [])
        )
        return MarketDepth(
            instrument_id=instrument_id,
            bids=bids,
            asks=asks,
            timestamp=datetime.now(UTC),
        )

    def from_place_command(self, command: PlaceOrderCommand) -> dict[str, Any]:
        disclosed = getattr(command, "disclosed_quantity", None)
        market_protection = getattr(command, "market_protection", None)
        if command.product_type is None:
            product = "I"
        elif command.product_type in _PRODUCT_TYPE_UPSTOX:
            product = _PRODUCT_TYPE_UPSTOX[command.product_type]
        else:
            raise ValueError(f"Upstox does not support product_type {command.product_type!r}")
        body: dict[str, Any] = {
            "instrument_token": self.instrument_key(command.instrument_id),
            "transaction_type": BaseWireAdapter.enum_value(command.side),
            "quantity": int(command.quantity.value),
            "order_type": BaseWireAdapter.enum_value(command.order_type),
            "product": product,
            "validity": BaseWireAdapter.enum_value(command.time_in_force),
            "disclosed_quantity": int(disclosed.value) if disclosed is not None else 0,
            "market_protection": int(market_protection) if market_protection is not None else -1,
            "tag": str(command.correlation_id.value),
        }
        if command.price is not None:
            body["price"] = float(command.price.value)
        if command.trigger_price is not None:
            body["trigger_price"] = float(command.trigger_price.value)
        return body

    def to_order_id(self, native: Mapping[str, Any]) -> OrderId:
        data = native.get("data", native)
        oid = data.get("order_id") if isinstance(data, Mapping) else None
        if not oid and isinstance(data, Mapping):
            order_ids = data.get("order_ids")
            if isinstance(order_ids, list) and order_ids:
                oid = order_ids[0]
        if not oid:
            raise ValueError("Upstox place ack missing order_id/order_ids")
        return OrderId(value=str(oid))

    def to_order_status(self, native_status: str) -> OrderStatus:
        return _STATUS.get(native_status.lower(), OrderStatus.UNKNOWN)

    def to_order(self, native: Mapping[str, Any]) -> Order:
        row = native.get("data", native) if isinstance(native.get("data"), Mapping) else native
        status = self.to_order_status(str(row.get("status", "open")))
        side = (
            OrderSide.BUY
            if str(row.get("transaction_type", "BUY")).upper() == "BUY"
            else OrderSide.SELL
        )
        otype = (
            OrderType.LIMIT
            if str(row.get("order_type", "")).upper() == "LIMIT"
            else OrderType.MARKET
        )
        price_raw = row.get("price")
        return Order(
            order_id=OrderId(value=str(row.get("order_id"))),
            instrument_id=self._canon_iid(
                str(row.get("instrument_token", row.get("tradingsymbol", "")))
            ),
            side=side,
            order_type=otype,
            quantity=Quantity(value=Decimal(str(row.get("quantity", 0)))),
            price=Price(value=Decimal(str(price_raw))) if price_raw not in (None, 0, "0") else None,
            time_in_force=TimeInForce.DAY,
            status=status if status != OrderStatus.PENDING else OrderStatus.SUBMITTED,
            correlation_id=_corr(row.get("tag") or row.get("order_id")),
            filled_quantity=Quantity(value=Decimal(str(row.get("filled_quantity", 0)))),
        )

    def to_position(self, native: Mapping[str, Any]) -> Position:
        qty = Decimal(str(native.get("quantity", native.get("day_buy_quantity", 0))))
        avg = Decimal(str(native.get("average_price", 0)))
        pnl = Decimal(str(native.get("realised", native.get("realized_pnl", 0))))
        upnl = Decimal(str(native.get("unrealised", native.get("unrealized_pnl", 0))))
        key = str(native.get("instrument_token", native.get("tradingsymbol", "")))
        return Position(
            instrument_id=self._canon_iid(key),
            quantity=Quantity(value=qty),
            avg_price=Price(value=avg),
            realized_pnl=Money(amount=pnl, currency=DEFAULT_CURRENCY),
            unrealized_pnl=Money(amount=upnl, currency=DEFAULT_CURRENCY),
        )

    def to_account(self, native: Mapping[str, Any]) -> Account:
        data = native.get("data", native) if isinstance(native.get("data"), Mapping) else native
        equity = data.get("equity", data) if isinstance(data, Mapping) else {}
        avail = (
            equity.get("available_margin", equity.get("available_balance", 0))
            if isinstance(equity, Mapping)
            else 0
        )
        cash = Money(amount=Decimal(str(avail)), currency=DEFAULT_CURRENCY)
        return Account(
            account_id=AccountId(value="upstox"),
            balance=cash,
            margin=Money(amount=Decimal(0), currency=DEFAULT_CURRENCY),
            equity=cash,
        )

    def to_order_list_params(
        self,
        *,
        status: str = "ALL",
        instrument_id: InstrumentId | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> dict[str, Any]:
        """Build query params for Upstox order-list GET /order/retrieve-all."""
        params: dict[str, Any] = {"status": status}
        if instrument_id is not None:
            params["tradingsymbol"] = self.instrument_key(instrument_id)
        if from_date:
            params["from_date"] = from_date
        if to_date:
            params["to_date"] = to_date
        return params

    def to_trade_history_params(
        self,
        instrument_id: InstrumentId,
        *,
        from_date: str,
        to_date: str,
    ) -> dict[str, Any]:
        """Build query params for Upstox trade-history GET /order/history."""
        return {
            "tradingsymbol": self.instrument_key(instrument_id),
            "from_date": from_date,
            "to_date": to_date,
        }

    def to_margin_calculator_params(
        self,
        instrument_id: InstrumentId,
        *,
        transaction_type: str,
        quantity: int,
        price: Decimal | None,
        product_type: str,
    ) -> dict[str, Any]:
        """Build payload for Upstox margin calculator POST /margin-calculator."""
        payload: dict[str, Any] = {
            "instrument_token": self.instrument_key(instrument_id),
            "transaction_type": transaction_type.upper(),
            "quantity": quantity,
            "price": float(price) if price is not None else 0,
            "product": product_type,
        }
        return payload

    def to_convert_position_params(
        self,
        instrument_id: InstrumentId,
        *,
        from_product: str,
        to_product: str,
        quantity: int,
    ) -> dict[str, Any]:
        """Build payload for Upstox convert-position POST /portfolio/convert."""
        return {
            "instrument_token": self.instrument_key(instrument_id),
            "from_product": from_product.upper(),
            "to_product": to_product.upper(),
            "quantity": quantity,
        }

    def to_gtt_place(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Build Upstox GTT payload for ``POST /order/gtt/place`` (HFT host).

        Real Upstox GTT shape: ``type`` (SINGLE|MULTIPLE), ``instrument_token``,
        ``quantity``, ``product``, ``transaction_type``, and a ``rules`` list
        (each rule: strategy ENTRY/TARGET/STOPLOSS, trigger_type, trigger_price).
        Required keys: instrument_id, transaction_type, quantity, trigger_price.
        Optional: rules (caller-built list overrides the single ENTRY rule),
        order_flag (SINGLE|MULTIPLE), product, correlation_id.
        """
        instrument_id = body["instrument_id"]
        if not isinstance(instrument_id, InstrumentId):
            raise TypeError("to_gtt_place requires instrument_id: InstrumentId")
        rules = body.get("rules")
        if rules is None:
            rules = [
                {
                    "strategy": "ENTRY",
                    "trigger_type": str(body.get("trigger_type", "IMMEDIATE")).upper(),
                    "trigger_price": float(body["trigger_price"]),
                }
            ]
        payload: dict[str, Any] = {
            "type": str(body.get("order_flag", "SINGLE")).upper(),
            "instrument_token": self.instrument_key(instrument_id),
            "quantity": int(body["quantity"]),
            "product": str(body.get("product", "D")).upper(),
            "transaction_type": str(body["transaction_type"]).upper(),
            "rules": rules,
        }
        if body.get("correlation_id"):
            payload["tag"] = str(body["correlation_id"])
        return payload

    def to_gtt_modify(self, order_id: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """Build Upstox GTT modify payload for ``PUT /order/gtt/modify/{id}`` (HFT host)."""
        rules = body.get("rules")
        if rules is None:
            rules = [
                {
                    "strategy": "ENTRY",
                    "trigger_type": str(body.get("trigger_type", "IMMEDIATE")).upper(),
                    "trigger_price": float(body["trigger_price"]),
                }
            ]
        return {
            "gtt_order_id": order_id,
            "type": str(body.get("order_flag", "SINGLE")).upper(),
            "quantity": int(body["quantity"]),
            "rules": rules,
        }
