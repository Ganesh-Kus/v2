"""Injectable Upstox REST client for the v3 broker adapter (F20).

The client keeps Upstox host/endpoint differences in one place while delegating
HTTP resilience and token refresh to ProviderHttpClient. It is credential-free
until callers provide a real fetch callable and token manager.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from tradex_v3.adapters.wire import InstrumentRegistry
from tradex_v3.brokers.provider_common import (
    as_decimal,
    as_price,
    first_mapping,
    instrument_from_id,
    is_token_rejection_response,
    parse_date,
    parse_timestamp,
    provider_key,
    require_success,
    unwrap_data,
)
from tradex_v3.domain.enums import OrderSide, OrderStatus, OrderType, Timeframe, TimeInForce
from tradex_v3.domain.errors import CapabilityNotSupportedError
from tradex_v3.domain.execution import (
    Account,
    AccountSnapshot,
    Order,
    OrderRequest,
    PortfolioSnapshot,
    Position,
)
from tradex_v3.domain.instruments import Instrument, Option
from tradex_v3.domain.market import OHLC, Candle, Depth, HistoricalSeries, Quote
from tradex_v3.domain.options import Expiry, OptionChain, OptionPair
from tradex_v3.domain.value_objects import (
    AccountId,
    CorrelationId,
    Money,
    OrderId,
    Price,
    Quantity,
)
from tradex_v3.infra.provider_client import ProviderHttpClient
from tradex_v3.infra.rate_limit import bucket_for_path, limiter_for_provider
from tradex_v3.infra.token_lifecycle import TokenLifecyclePort


class UpstoxApiClient:
    """Upstox endpoint implementation suitable for ``UpstoxBroker(transport=...)``."""

    def __init__(
        self,
        *,
        http: ProviderHttpClient,
        registry: InstrumentRegistry,
        access_token: str = "",
        base_url: str = "https://api.upstox.com/v2",
        base_hft: str = "https://api-hft.upstox.com/v3",
        base_v3: str = "https://api.upstox.com/v3",
    ) -> None:
        self._http = http
        self._registry = registry
        self._access_token = access_token
        self._base_url = base_url.rstrip("/")
        self._base_hft = base_hft.rstrip("/")
        self._base_v3 = base_v3.rstrip("/")

    @classmethod
    def from_fetch(
        cls,
        *,
        fetch: Callable[..., tuple[int, Any]],
        registry: InstrumentRegistry,
        access_token: str = "",
        token_manager: TokenLifecyclePort | None = None,
        base_url: str = "https://api.upstox.com/v2",
        base_hft: str = "https://api-hft.upstox.com/v3",
        base_v3: str = "https://api.upstox.com/v3",
        **http_options: Any,
    ) -> UpstoxApiClient:
        """Build a client around an injected fetch and optional token manager."""
        if token_manager is not None:
            # Proactive: ensure a durable token exists (minting on demand when
            # missing/expired) before every request; 401 refresh stays 401-once.
            token_provider = token_manager.ensure_token

            def auth_headers(token: str | None) -> dict[str, str]:
                return {
                    "Authorization": f"Bearer {token or ''}",
                    "Accept": "application/json",
                }

            def on_auth_failure(rejected: str) -> None:
                token_manager.ensure_token(rejected_token=rejected)

        else:

            def token_provider() -> str:
                return access_token

            on_auth_failure = None

            def auth_headers(token: str | None) -> dict[str, str]:
                return {
                    "Authorization": f"Bearer {token or ''}",
                    "Accept": "application/json",
                }

        http_options = dict(http_options)
        rate_limiter = http_options.pop("rate_limiter", None)
        http = ProviderHttpClient(
            fetch=fetch,
            token_provider=token_provider,
            on_auth_failure=on_auth_failure,
            auth_headers=auth_headers,
            token_rejection=is_token_rejection_response,
            rate_limiter=rate_limiter or limiter_for_provider("upstox"),
            **http_options,
        )
        return cls(
            http=http,
            registry=registry,
            access_token=access_token,
            base_url=base_url,
            base_hft=base_hft,
            base_v3=base_v3,
        )

    def invalidate_read_cache(self) -> None:
        """Drop cached read responses so a verification probe hits the wire."""
        self._http.invalidate_cache()

    def _invalidate_after_write(self) -> None:
        self._http.invalidate_cache()

    def _url(self, path: str, *, host: str = "v2") -> str:
        if path.startswith("http://") or path.startswith("https://"):
            return path
        base = {"v2": self._base_url, "hft": self._base_hft, "v3": self._base_v3}[host]
        return f"{base}{path}"

    def _request(
        self,
        method: str,
        path: str,
        operation: str,
        *,
        host: str = "v2",
        cache_read: bool = False,
        safe_auth_retry: bool = False,
        **kwargs: Any,
    ) -> object:
        url = self._url(path, host=host)
        status, body = self._http.request(
            method,
            url,
            category=bucket_for_path(url, method),
            cache_read=cache_read,
            safe_auth_retry=safe_auth_retry,
            **kwargs,
        )
        return require_success(status, body, operation)

    @staticmethod
    def _native_order_type(request: OrderRequest) -> str:
        if request.order_type is OrderType.STOP_LIMIT:
            return "SL"
        if request.order_type is OrderType.STOP:
            return "SL" if request.price is not None else "SL-M"
        return request.order_type.value

    def _order_payload(self, request: OrderRequest) -> dict[str, object]:
        payload: dict[str, object] = {
            "instrument_token": provider_key(self._registry, request.instrument.instrument_id),
            "transaction_type": request.side.value,
            "quantity": int(request.quantity.value),
            "order_type": self._native_order_type(request),
            "product": {
                "INTRADAY": "I",
                "DELIVERY": "D",
                "MTF": "MTF",
                "COVER_ORDER": "CO",
            }.get(request.product_type.value, request.product_type.value),
            "validity": request.time_in_force.value,
            "disclosed_quantity": 0,
            "market_protection": -1,
            "tag": str(request.correlation_id.value) if request.correlation_id is not None else "",
        }
        if request.price is not None:
            payload["price"] = float(request.price.value)
        if request.trigger_price is not None:
            payload["trigger_price"] = float(request.trigger_price.value)
        return payload

    def submit_order(self, request: OrderRequest) -> OrderId:
        body = self._request(
            "POST",
            "/order/place",
            "Upstox order placement",
            host="hft",
            json=self._order_payload(request),
        )
        row = first_mapping(unwrap_data(body))
        raw = row.get("order_id")
        if raw is None:
            ids = row.get("order_ids")
            raw = ids[0] if isinstance(ids, list) and ids else None
        if raw is None:
            raise ValueError("Upstox order response missing order_id")
        self._invalidate_after_write()
        return OrderId(value=str(raw))

    def cancel_order(self, order_id: OrderId) -> Order:
        body = self._request(
            "DELETE",
            "/order/cancel",
            "Upstox order cancellation",
            host="hft",
            params={"order_id": order_id.value},
        )
        row = first_mapping(unwrap_data(body))
        self._invalidate_after_write()
        if not self._has_order_identity(row):
            return self.get_order(order_id)
        return self._order_from_row(row, fallback_id=order_id)

    def modify_order(self, order_id: OrderId, request: OrderRequest) -> Order:
        payload = self._order_payload(request)
        payload["order_id"] = order_id.value
        body = self._request(
            "PUT",
            "/order/modify",
            "Upstox order modification",
            host="hft",
            json=payload,
        )
        row = first_mapping(unwrap_data(body))
        self._invalidate_after_write()
        if not self._has_order_identity(row):
            return self.get_order(order_id)
        return self._order_from_row(row, fallback_id=order_id)

    def get_order(self, order_id: OrderId) -> Order:
        # Order state is mutable and must never be served from the read cache.
        body = self._request(
            "GET",
            "/order/details",
            "Upstox order lookup",
            host="hft",
            cache_read=False,
            params={"order_id": order_id.value},
        )
        return self._order_from_row(first_mapping(unwrap_data(body)), fallback_id=order_id)

    def get_orderbook(self) -> list[Order]:
        body = self._request("GET", "/order/retrieve-all", "Upstox order book", cache_read=False)
        rows = unwrap_data(body)
        if not isinstance(rows, list):
            return []
        return [self._order_from_row(row) for row in rows if isinstance(row, dict)]

    @staticmethod
    def _domain_order_type(value: str) -> OrderType:
        native = value.upper()
        if native == "SL":
            return OrderType.STOP_LIMIT
        if native == "SL-M":
            return OrderType.STOP
        return OrderType(native)

    @staticmethod
    def _has_order_identity(row: dict[str, Any]) -> bool:
        return bool(row.get("instrument_token") or row.get("tradingsymbol"))

    def _order_from_row(self, row: dict[str, Any], fallback_id: OrderId | None = None) -> Order:
        order_id = str(row.get("order_id", fallback_id.value if fallback_id else ""))
        instrument_id = self._registry.resolve(
            str(row.get("instrument_token", row.get("tradingsymbol", "")))
        )
        if instrument_id is None:
            raise ValueError(f"Upstox order missing mapped instrument token: {row!r}")
        status = {
            "complete": OrderStatus.FILLED,
            "open": OrderStatus.ACK,
            "pending": OrderStatus.PENDING,
            "rejected": OrderStatus.REJECTED,
            "cancelled": OrderStatus.CANCELLED,
            "trigger pending": OrderStatus.ACK,
        }.get(str(row.get("status", "open")).lower(), OrderStatus.UNKNOWN)
        native_type = str(row.get("order_type", "MARKET")).upper()
        order_type = self._domain_order_type(native_type)
        return Order(
            order_id=OrderId(value=order_id),
            instrument=instrument_from_id(instrument_id),
            side=OrderSide(str(row.get("transaction_type", "BUY")).upper()),
            order_type=order_type,
            quantity=Quantity(value=as_decimal(row.get("quantity"))),
            price=as_price(row["price"]) if row.get("price") not in (None, "") else None,
            time_in_force=TimeInForce.DAY,
            status=status,
            filled_quantity=Quantity(value=as_decimal(row.get("filled_quantity"))),
        )

    @staticmethod
    def _response_order_id(body: object, provider: str) -> OrderId:
        row = first_mapping(unwrap_data(body))
        raw = row.get("order_id", row.get("orderId"))
        if raw is None:
            ids = row.get("order_ids", row.get("orderIds"))
            raw = ids[0] if isinstance(ids, list) and ids else None
        if raw is None:
            raise ValueError(f"{provider} extension response missing order id")
        return OrderId(value=str(raw))

    def get_option_chain(
        self,
        underlying: Instrument,
        expiry: date | str | None = None,
    ) -> OptionChain:
        if expiry is None:
            raise CapabilityNotSupportedError(
                "Upstox option-chain requests require an explicit expiry"
            )
        key = provider_key(self._registry, underlying.instrument_id)
        params: dict[str, object] = {
            "instrument_key": key,
            "expiry_date": expiry.isoformat() if isinstance(expiry, date) else str(expiry),
        }
        body = self._request(
            "GET",
            "/option/chain",
            "Upstox option chain",
            cache_read=True,
            params=params,
        )
        data = unwrap_data(body)
        envelope_expiry = (
            parse_date(data.get("expiry", data.get("expiry_date")))
            if isinstance(data, dict)
            else None
        )
        envelope_spot = (
            data.get("underlying_spot_price", data.get("underlying_value"))
            if isinstance(data, dict)
            else None
        )
        rows = data.get("chain", data) if isinstance(data, dict) else data
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list):
            return OptionChain(underlying=underlying, _expiries=())
        grouped: dict[date, list[OptionPair]] = {}
        references: dict[date, Price | None] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            expiry_date = parse_date(row.get("expiry", row.get("expiry_date"))) or envelope_expiry
            requested_expiry = parse_date(expiry)
            if expiry_date is None or requested_expiry is None or expiry_date != requested_expiry:
                continue
            strike_raw = row.get("strike_price", row.get("strike"))
            if expiry_date is None or strike_raw is None:
                continue
            try:
                strike = Decimal(str(strike_raw))
                call = Option.of("NFO", underlying.symbol, expiry_date, strike, "CE")
                put = Option.of("NFO", underlying.symbol, expiry_date, strike, "PE")
            except (TypeError, ValueError):
                continue
            call_data = row.get("call_options")
            put_data = row.get("put_options")
            call_key = (
                call_data.get("instrument_key", call_data.get("instrument_token"))
                if isinstance(call_data, dict)
                else None
            )
            put_key = (
                put_data.get("instrument_key", put_data.get("instrument_token"))
                if isinstance(put_data, dict)
                else None
            )
            if call_key is not None:
                self._registry.register(call.instrument_id, {"key": str(call_key)})
            if put_key is not None:
                self._registry.register(put.instrument_id, {"key": str(put_key)})
            grouped.setdefault(expiry_date, []).append(
                OptionPair(call=call, put=put, strike=Price(value=strike))
            )
            spot = row.get("underlying_spot_price", row.get("underlying_value", envelope_spot))
            references[expiry_date] = (
                as_price(spot) if spot is not None else references.get(expiry_date)
            )
        expiries = tuple(
            Expiry(
                underlying=underlying,
                expiry_date=expiry_date,
                pairs=tuple(sorted(pairs, key=lambda pair: pair.strike.value)),
                reference_price=references.get(expiry_date),
            )
            for expiry_date, pairs in sorted(grouped.items())
        )
        return OptionChain(underlying=underlying, _expiries=expiries)

    def submit_forever_order(self, request: OrderRequest) -> OrderId:
        payload = {
            "type": "SINGLE",
            "instrument_token": provider_key(self._registry, request.instrument.instrument_id),
            "quantity": int(request.quantity.value),
            "product": "D",
            "transaction_type": request.side.value,
            "rules": [
                {
                    "strategy": "ENTRY",
                    "trigger_type": "IMMEDIATE",
                    "trigger_price": float((request.trigger_price or request.price).value)
                    if (request.trigger_price or request.price) is not None
                    else 0.0,
                }
            ],
        }
        if request.correlation_id is not None:
            payload["tag"] = str(request.correlation_id.value)
        body = self._request(
            "POST",
            "/order/gtt/place",
            "Upstox forever order placement",
            host="hft",
            json=payload,
        )
        self._invalidate_after_write()
        return self._response_order_id(body, "Upstox")

    def submit_slice_order(
        self,
        request: OrderRequest,
        slices: int,
        interval: timedelta | None,
    ) -> list[OrderId]:
        if slices <= 0:
            raise ValueError("slices must be positive")
        if interval is not None:
            raise CapabilityNotSupportedError(
                "Upstox client-side slicing does not support interval scheduling"
            )
        quantity = request.quantity.value
        base = quantity // slices
        remainder = quantity % slices
        if base <= 0:
            raise ValueError("quantity must be at least slices")
        order_ids: list[OrderId] = []
        for index in range(slices):
            child_quantity = base + (1 if index < remainder else 0)
            child_request = request.__class__(
                instrument=request.instrument,
                side=request.side,
                order_type=request.order_type,
                quantity=Quantity(value=child_quantity),
                price=request.price,
                trigger_price=request.trigger_price,
                time_in_force=request.time_in_force,
                product_type=request.product_type,
                correlation_id=CorrelationId(value=str(uuid4())),
                tag=request.tag,
            )
            order_ids.append(self.submit_order(child_request))
        return order_ids

    def submit_super_order(self, request: OrderRequest) -> OrderId:
        raise CapabilityNotSupportedError("Upstox does not support super orders")

    def submit_edis(self, request: OrderRequest) -> OrderId:
        raise CapabilityNotSupportedError("Upstox does not support eDIS")

    def get_positions(self) -> list[Position]:
        body = self._request(
            "GET", "/portfolio/short-term-positions", "Upstox positions", cache_read=True
        )
        return self._positions(unwrap_data(body))

    def get_holdings(self) -> list[Position]:
        body = self._request(
            "GET", "/portfolio/long-term-holdings", "Upstox holdings", cache_read=True
        )
        return self._positions(unwrap_data(body))

    def _positions(self, rows: object) -> list[Position]:
        if not isinstance(rows, list):
            return []
        out: list[Position] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            iid = self._registry.resolve(
                str(row.get("instrument_token", row.get("tradingsymbol", "")))
            )
            if iid is None:
                continue
            out.append(
                Position(
                    instrument=instrument_from_id(iid),
                    quantity=Quantity(
                        value=as_decimal(row.get("quantity", row.get("day_buy_quantity")))
                    ),
                    avg_price=as_price(row.get("average_price")),
                    realized_pnl=Money(amount=as_decimal(row.get("realised")), currency="INR"),
                    unrealized_pnl=Money(amount=as_decimal(row.get("unrealised")), currency="INR"),
                )
            )
        return out

    def get_account(self) -> AccountSnapshot:
        body = self._request(
            "GET", "/user/get-funds-and-margin", "Upstox funds", host="v3", cache_read=True
        )
        row = first_mapping(unwrap_data(body))
        # LIVE returns ``available_to_trade.total``/``cash_available_to_trade``;
        # sandbox/legacy payloads nest ``equity.available_margin``. Read both.
        available = row.get("available_to_trade")
        if isinstance(available, dict):
            amount = as_decimal(available.get("total", available.get("cash_available_to_trade")))
        else:
            equity = row.get("equity", row)
            equity_row = equity if isinstance(equity, dict) else {}
            amount = as_decimal(
                equity_row.get("available_margin", equity_row.get("available_balance"))
            )
        return AccountSnapshot(
            account_id=AccountId(value="upstox"),
            balance=Money(amount=amount, currency="INR"),
            margin=Money(amount=Decimal(0), currency="INR"),
            equity=Money(amount=amount, currency="INR"),
        )

    def get_portfolio(self) -> PortfolioSnapshot:
        snapshot = self.get_account()
        account = Account(
            account_id=snapshot.account_id,
            balance=snapshot.balance or Money(amount=Decimal(0), currency="INR"),
            margin=snapshot.margin or Money(amount=Decimal(0), currency="INR"),
            equity=snapshot.equity or Money(amount=Decimal(0), currency="INR"),
        )
        return PortfolioSnapshot(positions=self.get_positions(), account=account)

    @staticmethod
    def _market_row(raw: object, key: str) -> dict[str, Any]:
        """Resolve the per-instrument row from a market-quote payload.

        LIVE Upstox keys the response by the symbol form (``NSE_EQ:RELIANCE``)
        while the registry may hold the ISIN form (``NSE_EQ|INE002A01018``).
        Prefer the exact key; when it misses and exactly one instrument row is
        present, fall back to that sole row so LIVE quotes resolve.
        """
        if not isinstance(raw, dict):
            return {}
        row = raw.get(key, {})
        if isinstance(row, dict) and row:
            return row
        if len(raw) == 1:
            only = next(iter(raw.values()))
            if isinstance(only, dict):
                return only
        return row if isinstance(row, dict) else {}

    def get_quote(self, instrument: Instrument) -> Quote:
        key = provider_key(self._registry, instrument.instrument_id)
        body = self._request(
            "GET",
            "/market-quote/quotes",
            "Upstox quote",
            cache_read=True,
            params={"instrument_key": key},
        )
        row = self._market_row(unwrap_data(body), key)
        depth = row.get("depth", {}) if isinstance(row.get("depth"), dict) else {}
        bids = depth.get("buy", []) if isinstance(depth.get("buy"), list) else []
        asks = depth.get("sell", []) if isinstance(depth.get("sell"), list) else []
        return Quote(
            instrument=instrument,
            ltp=as_price(row.get("last_price", row.get("ltp"))),
            bid=as_price(bids[0].get("price")) if bids else None,
            ask=as_price(asks[0].get("price")) if asks else None,
            volume=int(row.get("volume", 0) or 0),
            exchange=instrument.exchange.value,
            provider="upstox",
            timestamp=parse_timestamp(row.get("timestamp"), datetime.now().astimezone()),
        )

    def ltp(self, instrument: Instrument) -> Price:
        key = provider_key(self._registry, instrument.instrument_id)
        body = self._request(
            "GET",
            "/market-quote/ltp",
            "Upstox LTP",
            cache_read=True,
            params={"instrument_key": key},
        )
        row = self._market_row(unwrap_data(body), key)
        return (
            as_price(row.get("last_price", row.get("ltp")))
            if isinstance(row, dict)
            else as_price(None)
        )

    def depth(self, instrument: Instrument) -> Depth:
        key = provider_key(self._registry, instrument.instrument_id)
        body = self._request(
            "GET",
            "/market-quote/quotes",
            "Upstox depth",
            cache_read=True,
            params={"instrument_key": key},
        )
        row = self._market_row(unwrap_data(body), key)
        depth = (
            row.get("depth", {})
            if isinstance(row, dict) and isinstance(row.get("depth"), dict)
            else {}
        )
        bids = tuple(
            (as_price(item.get("price")), Quantity(value=as_decimal(item.get("quantity"))))
            for item in depth.get("buy", [])
            if isinstance(item, dict)
        )
        asks = tuple(
            (as_price(item.get("price")), Quantity(value=as_decimal(item.get("quantity"))))
            for item in depth.get("sell", [])
            if isinstance(item, dict)
        )
        return Depth(
            instrument=instrument, bids=bids, asks=asks, timestamp=datetime.now().astimezone()
        )

    def history(
        self,
        instrument: Instrument,
        timeframe: Timeframe | str,
        start: datetime,
        end: datetime,
    ) -> HistoricalSeries:
        key = provider_key(self._registry, instrument.instrument_id)
        value = timeframe.value if isinstance(timeframe, Timeframe) else str(timeframe)
        interval = {
            "1m": "1minute",
            "30m": "30minute",
            "1d": "day",
            "1w": "week",
            "1M": "month",
        }.get(value)
        if interval is None:
            raise ValueError(f"unsupported Upstox timeframe: {value!r}")
        path = f"/historical-candle/{key}/{interval}/{end.date()}/{start.date()}"
        body = self._request("GET", path, "Upstox history", cache_read=True)
        raw = unwrap_data(body)
        rows = raw.get("candles", []) if isinstance(raw, dict) else []
        target = {
            "1m": Timeframe.M1,
            "30m": Timeframe.M1,
            "1d": Timeframe.D1,
            "1w": Timeframe.W1,
            "1M": Timeframe.D1,
        }.get(value)
        if target is None:
            raise ValueError(f"unsupported Upstox timeframe: {value!r}")
        candles: list[Candle] = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, list):
                continue
            candles.append(
                Candle(
                    instrument=instrument,
                    timeframe=target,
                    ohlc=OHLC(
                        open=as_price(row[1] if len(row) > 1 else 0),
                        high=as_price(row[2] if len(row) > 2 else 0),
                        low=as_price(row[3] if len(row) > 3 else 0),
                        close=as_price(row[4] if len(row) > 4 else 0),
                    ),
                    volume=Quantity(value=as_decimal(row[5] if len(row) > 5 else 0)),
                    timestamp=parse_timestamp(row[0] if row else None, start),
                )
            )
        return HistoricalSeries(
            instrument=instrument,
            timeframe=target,
            candles=candles,
            start=start,
            end=end,
        )


__all__ = ["UpstoxApiClient"]
