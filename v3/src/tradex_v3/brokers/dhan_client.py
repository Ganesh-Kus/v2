"""Injectable Dhan REST client for the v3 broker adapter (F19).

The client owns Dhan endpoint paths and native field mapping; authentication,
retry, rate limiting, circuit breaking, and 401 refresh remain in the injected
:class:`ProviderHttpClient`. No credentials or network client are constructed
implicitly.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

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
from tradex_v3.domain.value_objects import AccountId, Money, OrderId, Price, Quantity
from tradex_v3.infra.provider_client import ProviderHttpClient
from tradex_v3.infra.rate_limit import bucket_for_path, limiter_for_provider
from tradex_v3.infra.token_lifecycle import TokenLifecyclePort


class DhanApiClient:
    """Dhan endpoint implementation suitable for ``DhanBroker(transport=...)``."""

    def __init__(
        self,
        *,
        http: ProviderHttpClient,
        registry: InstrumentRegistry,
        client_id: str = "",
        base_url: str = "",
    ) -> None:
        self._http = http
        self._registry = registry
        self._client_id = client_id
        self._base_url = base_url.rstrip("/")

    @classmethod
    def from_fetch(
        cls,
        *,
        fetch: Callable[..., tuple[int, Any]],
        registry: InstrumentRegistry,
        client_id: str = "",
        access_token: str | None = None,
        token_manager: TokenLifecyclePort | None = None,
        base_url: str = "https://api.dhan.co/v2",
        **http_options: Any,
    ) -> DhanApiClient:
        """Build a client around an injected fetch and optional token manager."""
        if token_manager is not None:
            # Proactive: ensure a durable token exists (minting on demand when
            # missing/expired) before every request; 401 refresh stays 401-once.
            token_provider = token_manager.ensure_token

            def auth_headers(token: str | None) -> dict[str, str]:
                return {
                    "access-token": token or "",
                    "client-id": client_id,
                }

            def on_auth_failure(rejected: str) -> None:
                token_manager.ensure_token(rejected_token=rejected)

        else:

            def token_provider() -> str:
                return access_token or ""

            on_auth_failure = None

            def auth_headers(token: str | None) -> dict[str, str]:
                return {
                    "access-token": token or "",
                    "client-id": client_id,
                }

        http_options = dict(http_options)
        rate_limiter = http_options.pop("rate_limiter", None)
        http = ProviderHttpClient(
            fetch=fetch,
            token_provider=token_provider,
            on_auth_failure=on_auth_failure,
            auth_headers=auth_headers,
            token_rejection=is_token_rejection_response,
            rate_limiter=rate_limiter or limiter_for_provider("dhan"),
            **http_options,
        )
        return cls(
            http=http,
            registry=registry,
            client_id=client_id,
            base_url=base_url,
        )

    def invalidate_read_cache(self) -> None:
        """Drop cached read responses so a verification probe hits the wire."""
        self._http.invalidate_cache()

    def _invalidate_after_write(self) -> None:
        self._http.invalidate_cache()

    def _url(self, path: str) -> str:
        return f"{self._base_url}{path}" if self._base_url else path

    def _request(
        self,
        method: str,
        path: str,
        operation: str,
        *,
        cache_read: bool = False,
        safe_auth_retry: bool = False,
        **kwargs: Any,
    ) -> object:
        url = self._url(path)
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
    def _segment(instrument: Instrument) -> str:
        return {
            "NSE": "NSE_EQ",
            "BSE": "BSE_EQ",
            "NFO": "NSE_FNO",
            "BFO": "BSE_FNO",
            "MCX": "MCX_COMM",
            "CDS": "NSE_CURRENCY",
            "BCD": "BSE_CURRENCY",
            "IDX": "IDX_I",
        }.get(instrument.exchange.value, "NSE_EQ")

    @staticmethod
    def _native_order_type(request: OrderRequest) -> str:
        if request.order_type is OrderType.STOP_LIMIT:
            return "STOP_LOSS"
        if request.order_type is OrderType.STOP:
            return "STOP_LOSS" if request.price is not None else "STOP_LOSS_MARKET"
        return request.order_type.value

    def _order_payload(self, request: OrderRequest) -> dict[str, object]:
        payload: dict[str, object] = {
            "dhanClientId": self._client_id,
            "exchangeSegment": self._segment(request.instrument),
            "securityId": provider_key(self._registry, request.instrument.instrument_id),
            "transactionType": request.side.value,
            "quantity": int(request.quantity.value),
            "orderType": self._native_order_type(request),
            "productType": {
                "INTRADAY": "INTRADAY",
                "DELIVERY": "CNC",
                "MARGIN": "MARGIN",
                "MTF": "MTF",
                "COVER_ORDER": "CO",
            }[request.product_type.value],
            "validity": request.time_in_force.value,
            "correlationId": str(request.correlation_id.value)
            if request.correlation_id is not None
            else "",
        }
        if request.price is not None:
            payload["price"] = float(request.price.value)
        if request.trigger_price is not None:
            payload["triggerPrice"] = float(request.trigger_price.value)
        return payload

    def submit_order(self, request: OrderRequest) -> OrderId:
        body = self._request(
            "POST", "/orders", "Dhan order placement", json=self._order_payload(request)
        )
        row = first_mapping(unwrap_data(body))
        raw = row.get("orderId", row.get("order_id"))
        if raw is None:
            raise ValueError("Dhan order response missing orderId")
        self._invalidate_after_write()
        return OrderId(value=str(raw))

    def cancel_order(self, order_id: OrderId) -> Order:
        body = self._request("DELETE", f"/orders/{order_id.value}", "Dhan order cancellation")
        row = first_mapping(unwrap_data(body))
        self._invalidate_after_write()
        if not self._has_order_identity(row):
            return self.get_order(order_id)
        return self._order_from_row(row, fallback_id=order_id)

    def modify_order(self, order_id: OrderId, request: OrderRequest) -> Order:
        body = self._request(
            "PUT",
            f"/orders/{order_id.value}",
            "Dhan order modification",
            json=self._order_payload(request),
        )
        row = first_mapping(unwrap_data(body))
        self._invalidate_after_write()
        if not self._has_order_identity(row):
            return self.get_order(order_id)
        return self._order_from_row(row, fallback_id=order_id)

    @staticmethod
    def _has_order_identity(row: dict[str, Any]) -> bool:
        return bool(row.get("securityId") or row.get("security_id"))

    @staticmethod
    def _domain_order_type(value: str) -> OrderType:
        native = value.upper()
        if native == "STOP_LOSS":
            return OrderType.STOP_LIMIT
        if native == "STOP_LOSS_MARKET":
            return OrderType.STOP
        return OrderType(native)

    def get_order(self, order_id: OrderId) -> Order:
        # Order state is mutable and must never be served from the read cache.
        body = self._request(
            "GET", f"/orders/{order_id.value}", "Dhan order lookup", cache_read=False
        )
        return self._order_from_row(first_mapping(unwrap_data(body)), fallback_id=order_id)

    def get_orderbook(self) -> list[Order]:
        body = self._request("GET", "/orders", "Dhan order book", cache_read=False)
        rows = unwrap_data(body)
        if not isinstance(rows, list):
            return []
        return [self._order_from_row(row) for row in rows if isinstance(row, dict)]

    def _order_from_row(self, row: dict[str, Any], fallback_id: OrderId | None = None) -> Order:
        order_id = str(
            row.get("orderId", row.get("order_id", fallback_id.value if fallback_id else ""))
        )
        instrument_id = self._registry.resolve(
            str(row.get("securityId", row.get("security_id", "")))
        )
        if instrument_id is None:
            raise ValueError(f"Dhan order missing mapped securityId: {row!r}")
        status = {
            "TRADED": OrderStatus.FILLED,
            "PART_TRADED": OrderStatus.PARTIALLY_FILLED,
            "CANCELLED": OrderStatus.CANCELLED,
            "REJECTED": OrderStatus.REJECTED,
            "PENDING": OrderStatus.PENDING,
        }.get(
            str(row.get("orderStatus", row.get("status", "UNKNOWN"))).upper(), OrderStatus.UNKNOWN
        )
        return Order(
            order_id=OrderId(value=order_id),
            instrument=instrument_from_id(instrument_id),
            side=OrderSide(str(row.get("transactionType", "BUY")).upper()),
            order_type=self._domain_order_type(str(row.get("orderType", "MARKET"))),
            quantity=Quantity(value=as_decimal(row.get("quantity"))),
            price=as_price(row["price"]) if row.get("price") not in (None, "") else None,
            time_in_force=TimeInForce.DAY,
            status=status,
            filled_quantity=Quantity(
                value=as_decimal(row.get("filledQty", row.get("tradedQuantity")))
            ),
        )

    @staticmethod
    def _response_order_id(body: object, provider: str) -> OrderId:
        row = first_mapping(unwrap_data(body))
        raw = row.get("orderId", row.get("order_id"))
        if provider == "Dhan eDIS":
            raw = row.get("authorizationId", row.get("edisId", row.get("edis_id")))
        if raw is None:
            ids = row.get("orderIds", row.get("order_ids"))
            raw = ids[0] if isinstance(ids, list) and ids else None
        if raw is None:
            raise ValueError(f"{provider} extension response missing order id")
        return OrderId(value=str(raw))

    @staticmethod
    def _option_exchange(underlying: Instrument) -> str:
        return "NFO" if underlying.exchange.value in {"NSE", "IDX"} else "BFO"

    def get_option_chain(
        self,
        underlying: Instrument,
        expiry: object | None = None,
    ) -> OptionChain:
        key = provider_key(self._registry, underlying.instrument_id)
        numeric_key = int(key) if str(key).isdigit() else key
        expiry_body = self._request(
            "POST",
            "/optionchain/expirylist",
            "Dhan option expiry list",
            safe_auth_retry=True,
            json={
                "UnderlyingScrip": numeric_key,
                "UnderlyingSeg": self._segment(underlying),
            },
            cache_read=True,
        )
        expiry_data = unwrap_data(expiry_body)
        if isinstance(expiry_data, dict):
            expiry_values = expiry_data.get("expiryList", expiry_data.get("expiries", []))
        elif isinstance(expiry_data, list):
            expiry_values = expiry_data
        else:
            expiry_values = []
        requested_expiry = parse_date(expiry) if expiry is not None else None
        if expiry is not None and requested_expiry is None:
            raise ValueError(f"invalid Dhan option-chain expiry: {expiry!r}")
        raw_expiries = expiry_values if isinstance(expiry_values, list) else []
        if requested_expiry is not None:
            raw_expiries = [
                raw_expiry
                for raw_expiry in raw_expiries
                if parse_date(raw_expiry) == requested_expiry
            ]
        expiries: list[Expiry] = []
        for raw_expiry in raw_expiries:
            expiry_date = parse_date(raw_expiry)
            if expiry_date is None:
                continue
            chain_body = self._request(
                "POST",
                "/optionchain",
                "Dhan option chain",
                safe_auth_retry=True,
                json={
                    "UnderlyingScrip": numeric_key,
                    "UnderlyingSeg": self._segment(underlying),
                    "Expiry": str(raw_expiry),
                },
                cache_read=True,
            )
            data = unwrap_data(chain_body)
            if not isinstance(data, dict):
                data = {}
            spot = as_price(data.get("last_price")) if data.get("last_price") is not None else None
            raw_strikes = data.get("oc", {})
            pairs: list[OptionPair] = []
            if isinstance(raw_strikes, dict):
                for raw_strike, legs in sorted(
                    raw_strikes.items(), key=lambda item: Decimal(str(item[0]))
                ):
                    if not isinstance(legs, dict):
                        continue
                    try:
                        strike = Decimal(str(raw_strike))
                        call = Option.of(
                            self._option_exchange(underlying),
                            underlying.symbol,
                            expiry_date,
                            strike,
                            "CE",
                        )
                        put = Option.of(
                            self._option_exchange(underlying),
                            underlying.symbol,
                            expiry_date,
                            strike,
                            "PE",
                        )
                    except (TypeError, ValueError):
                        continue
                    call_leg = legs.get("ce")
                    put_leg = legs.get("pe")
                    call_key = (
                        call_leg.get("security_id", call_leg.get("securityId"))
                        if isinstance(call_leg, dict)
                        else None
                    )
                    put_key = (
                        put_leg.get("security_id", put_leg.get("securityId"))
                        if isinstance(put_leg, dict)
                        else None
                    )
                    if call_key is not None and put_key is not None:
                        self._registry.register(call.instrument_id, {"key": str(call_key)})
                        self._registry.register(put.instrument_id, {"key": str(put_key)})
                        pairs.append(OptionPair(call=call, put=put, strike=Price(value=strike)))
            expiries.append(
                Expiry(
                    underlying=underlying,
                    expiry_date=expiry_date,
                    pairs=tuple(pairs),
                    reference_price=spot,
                )
            )
        return OptionChain(underlying=underlying, _expiries=tuple(expiries))

    def submit_super_order(self, request: OrderRequest) -> OrderId:
        if request.price is None or request.target_price is None or request.stop_loss_price is None:
            raise ValueError("Dhan super order requires price, target_price, and stop_loss_price")
        if request.side is OrderSide.BUY:
            valid_relationship = (
                request.stop_loss_price.value < request.price.value < request.target_price.value
            )
        else:
            valid_relationship = (
                request.target_price.value < request.price.value < request.stop_loss_price.value
            )
        if not valid_relationship:
            raise ValueError("Dhan super order protective prices are invalid for the order side")
        payload = self._order_payload(request)
        payload.update(
            {
                "targetPrice": float(request.target_price.value),
                "stopLossPrice": float(request.stop_loss_price.value),
                "trailingJump": float(request.trailing_jump.value)
                if request.trailing_jump is not None
                else 0.0,
            }
        )
        body = self._request(
            "POST",
            "/super/orders",
            "Dhan super order placement",
            json=payload,
        )
        self._invalidate_after_write()
        return self._response_order_id(body, "Dhan")

    def submit_forever_order(self, request: OrderRequest) -> OrderId:
        trigger = request.trigger_price or request.price
        price = request.price or request.trigger_price
        if trigger is None or price is None:
            raise ValueError("Dhan forever order requires price and trigger_price")
        payload = self._order_payload(request)
        payload.update(
            {
                "orderFlag": "SINGLE",
                "triggerPrice": float(trigger.value),
                "price": float(price.value),
            }
        )
        body = self._request(
            "POST",
            "/forever/orders",
            "Dhan forever order placement",
            json=payload,
        )
        self._invalidate_after_write()
        return self._response_order_id(body, "Dhan")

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
                "Dhan server-side slicing does not support interval scheduling"
            )
        payload = self._order_payload(request)
        payload["sliceCount"] = slices
        body = self._request(
            "POST",
            "/orders/slicing",
            "Dhan sliced order placement",
            json=payload,
        )
        row = first_mapping(unwrap_data(body))
        raw_ids = row.get("orderIds", row.get("order_ids"))
        if isinstance(raw_ids, list):
            self._invalidate_after_write()
            return [OrderId(value=str(value)) for value in raw_ids]
        self._invalidate_after_write()
        return [self._response_order_id(body, "Dhan")]

    def submit_edis(self, request: OrderRequest) -> OrderId:
        isin = request.instrument.meta.isin or request.instrument.symbol
        body = self._request(
            "POST",
            "/edis/authorize",
            "Dhan eDIS authorization",
            json={
                "isin": isin,
                "quantity": int(request.quantity.value),
                "exchange": request.instrument.exchange.value,
            },
        )
        self._invalidate_after_write()
        return self._response_order_id(body, "Dhan eDIS")

    def get_positions(self) -> list[Position]:
        body = self._request("GET", "/positions", "Dhan positions", cache_read=True)
        return self._positions(unwrap_data(body))

    def get_holdings(self) -> list[Position]:
        body = self._request("GET", "/holdings", "Dhan holdings", cache_read=True)
        return self._positions(unwrap_data(body))

    def _positions(self, rows: object) -> list[Position]:
        if not isinstance(rows, list):
            return []
        out: list[Position] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            iid = self._registry.resolve(str(row.get("securityId", row.get("security_id", ""))))
            if iid is None:
                continue
            from tradex_v3.domain.value_objects import Money

            out.append(
                Position(
                    instrument=instrument_from_id(iid),
                    quantity=Quantity(value=as_decimal(row.get("netQty", row.get("quantity")))),
                    avg_price=as_price(row.get("avgCostPrice", row.get("averagePrice"))),
                    realized_pnl=Money(
                        amount=as_decimal(row.get("realizedProfit")), currency="INR"
                    ),
                    unrealized_pnl=Money(
                        amount=as_decimal(row.get("unrealizedProfit")), currency="INR"
                    ),
                )
            )
        return out

    def get_account(self) -> AccountSnapshot:
        body = self._request("GET", "/fundlimit", "Dhan funds", cache_read=True)
        row = first_mapping(unwrap_data(body))
        amount = as_decimal(
            row.get("availabelBalance", row.get("availableBalance", row.get("sodLimit")))
        )
        return AccountSnapshot(
            account_id=AccountId(value="dhan"),
            balance=Money(amount=amount, currency="INR"),
            margin=Money(amount=as_decimal(row.get("utilizedMargin")), currency="INR"),
            equity=Money(amount=amount, currency="INR"),
        )

    def get_portfolio(self) -> PortfolioSnapshot:
        return PortfolioSnapshot(
            positions=self.get_positions(), account=self._account_for_portfolio()
        )

    def _account_for_portfolio(self) -> Account:
        snapshot = self.get_account()
        return Account(
            account_id=snapshot.account_id,
            balance=snapshot.balance or Money(amount=Decimal(0), currency="INR"),
            margin=snapshot.margin or Money(amount=Decimal(0), currency="INR"),
            equity=snapshot.equity or Money(amount=Decimal(0), currency="INR"),
        )

    def get_quote(self, instrument: Instrument) -> Quote:
        payload = {
            self._segment(instrument): [int(provider_key(self._registry, instrument.instrument_id))]
        }
        body = self._request(
            "POST",
            "/marketfeed/quote",
            "Dhan quote",
            json=payload,
            cache_read=True,
            safe_auth_retry=True,
        )
        raw = unwrap_data(body)
        segment = raw.get(self._segment(instrument), {}) if isinstance(raw, dict) else {}
        row = (
            segment.get(provider_key(self._registry, instrument.instrument_id), {})
            if isinstance(segment, dict)
            else {}
        )
        if not isinstance(row, dict):
            row = {}
        ohlc = row.get("ohlc", {}) if isinstance(row.get("ohlc"), dict) else {}
        depth = row.get("depth", {}) if isinstance(row.get("depth"), dict) else {}
        bids = depth.get("buy", []) if isinstance(depth.get("buy"), list) else []
        asks = depth.get("sell", []) if isinstance(depth.get("sell"), list) else []
        return Quote(
            instrument=instrument,
            ltp=as_price(row.get("last_price")),
            bid=as_price(bids[0].get("price")) if bids else None,
            ask=as_price(asks[0].get("price")) if asks else None,
            volume=int(row.get("volume", 0) or 0),
            ohlc=OHLC(
                open=as_price(ohlc.get("open")),
                high=as_price(ohlc.get("high")),
                low=as_price(ohlc.get("low")),
                close=as_price(ohlc.get("close")),
            ),
            exchange=instrument.exchange.value,
            provider="dhan",
            timestamp=parse_timestamp(row.get("last_trade_time"), datetime.now().astimezone()),
        )

    def ltp(self, instrument: Instrument) -> Price:
        payload = {
            self._segment(instrument): [int(provider_key(self._registry, instrument.instrument_id))]
        }
        body = self._request(
            "POST",
            "/marketfeed/ltp",
            "Dhan LTP",
            json=payload,
            cache_read=True,
            safe_auth_retry=True,
        )
        raw = unwrap_data(body)
        segment = raw.get(self._segment(instrument), {}) if isinstance(raw, dict) else {}
        row = (
            segment.get(provider_key(self._registry, instrument.instrument_id), {})
            if isinstance(segment, dict)
            else {}
        )
        return (
            as_price(row.get("ltp", row.get("last_price")))
            if isinstance(row, dict)
            else as_price(None)
        )

    def depth(self, instrument: Instrument) -> Depth:
        payload = {
            self._segment(instrument): [int(provider_key(self._registry, instrument.instrument_id))]
        }
        body = self._request(
            "POST",
            "/marketfeed/quote",
            "Dhan depth",
            json=payload,
            cache_read=True,
            safe_auth_retry=True,
        )
        raw = unwrap_data(body)
        segment = raw.get(self._segment(instrument), {}) if isinstance(raw, dict) else {}
        row = (
            segment.get(provider_key(self._registry, instrument.instrument_id), {})
            if isinstance(segment, dict)
            else {}
        )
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
        self, instrument: Instrument, timeframe: Timeframe | str, start: datetime, end: datetime
    ) -> HistoricalSeries:
        interval = timeframe.value if isinstance(timeframe, Timeframe) else str(timeframe)
        interval_map = {"1m": "1", "5m": "5", "15m": "15", "1h": "60"}
        path = "/charts/intraday" if interval in interval_map else "/charts/historical"
        params = {
            "securityId": provider_key(self._registry, instrument.instrument_id),
            "exchangeSegment": self._segment(instrument),
            "instrument": "EQUITY",
            "interval": interval_map.get(interval, "1"),
            "fromDate": start.strftime("%Y-%m-%d"),
            "toDate": end.strftime("%Y-%m-%d"),
        }
        body = self._request(
            "POST",
            path,
            "Dhan history",
            json=params,
            cache_read=True,
            safe_auth_retry=True,
        )
        raw = unwrap_data(body)
        if not isinstance(raw, dict):
            raw = {}
        opens = raw.get("open", [])
        if not isinstance(opens, list):
            opens = []
        columns = {
            name: raw.get(name, []) if isinstance(raw.get(name, []), list) else []
            for name in ("timestamp", "high", "low", "close", "volume")
        }
        lengths = [len(opens), *(len(values) for values in columns.values())]
        row_count = min(lengths) if lengths else 0
        rows = [
            {
                "timestamp": columns["timestamp"][i],
                "open": opens[i],
                "high": columns["high"][i],
                "low": columns["low"][i],
                "close": columns["close"][i],
                "volume": columns["volume"][i],
            }
            for i in range(row_count)
        ]
        requested_timeframe = {
            "1m": Timeframe.M1,
            "5m": Timeframe.M5,
            "15m": Timeframe.M15,
            "1h": Timeframe.H1,
            "1d": Timeframe.D1,
            "1w": Timeframe.W1,
        }.get(interval)
        if requested_timeframe is None:
            raise ValueError(f"unsupported Dhan timeframe: {interval!r}")
        candles = [
            Candle(
                instrument=instrument,
                timeframe=requested_timeframe,
                ohlc=OHLC(
                    open=as_price(row["open"]),
                    high=as_price(row["high"]),
                    low=as_price(row["low"]),
                    close=as_price(row["close"]),
                ),
                volume=Quantity(value=as_decimal(row["volume"])),
                timestamp=parse_timestamp(row["timestamp"], start),
            )
            for row in rows
        ]
        return HistoricalSeries(
            instrument=instrument,
            timeframe=requested_timeframe,
            candles=candles,
            start=start,
            end=end,
        )


__all__ = ["DhanApiClient"]
