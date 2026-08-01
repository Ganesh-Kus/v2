# Framework Design Specification (SDK API Contract)

> **Status:** normative — ratified against the TradeXV2 FDS requirements.
> Naming convention: canonical public type is `Timeframe` (lowercase `f`). The v3 skeleton's
> `TimeFrame` (both the enum and the value-object) must be consolidated into a single `Timeframe`
> enum before the contract is implemented (see [08-api-decisions.md](08-api-decisions.md)).

## 1. Purpose

This document defines the public SDK surface the framework exposes to strategies, scanners, bots, and applications.

This is not a component architecture document. It is a framework API specification.

The question it answers is:
- what are the real public objects?
- what do methods return?
- what is mutable vs immutable?
- who owns the object lifecycle?
- what is the provider-neutral contract?

Every object in this document must answer the FDS contract questions (see §12) before implementation.

## 2. Design principle

The framework is designed around a stable user-facing SDK, not around broker internals.

Users should program against:
- `TradingSession`
- `Instrument` types (`Equity`, `Future`, `Option`, `Index`, `Currency`, `Commodity`)
- `MarketService`
- `TradeService`
- `PortfolioService`
- `ScannerService`
- `HistoricalSeries`
- `OptionChain`
- `ScannerResult`

They should not need to know or depend on raw broker payloads.

## 3. Public object model

```text
TradingSession
  ├── MarketService
  ├── TradeService
  ├── PortfolioService
  ├── ScannerService
  ├── StreamService
  ├── AnalyticsService
  └── ExtensionService

Instrument                       (abstract base)
  ├── Equity
  ├── Future
  ├── Option
  ├── Index
  ├── Currency
  ├── Commodity
  └── InstrumentMeta             (per-instrument metadata bag)

Market and analytics objects
  Quote
  Depth
  Candle
  OHLC
  HistoricalSeries
  OptionChain
  Expiry
  OptionPair

Execution and portfolio objects
  OrderRequest
  Order
  OrderReceipt
  Fill
  Position
  PortfolioSnapshot
  AccountSnapshot

Strategy and scanner objects
  Signal
  StrategyContext
  Condition
  ScannerDefinition
  ScannerResult

Supporting types
  Timeframe
  Price, Quantity, Money
  InstrumentId
  ProviderMetadata
```

### 3.1 Instrument construction

`Instrument` is an abstract base. Concrete types are constructed through the session
factories (see §5.1) or adapter-backed resolvers. Direct construction with an
`InstrumentId` is allowed for value-only (non-capability) usage.

Field schema note: `Equity`, `Future`, `Option`, `Index`, `Currency`, and `Commodity` inherit
`Instrument`'s identity and metadata fields (`instrument_id`, `symbol`, `exchange`,
`asset_class`, `currency`, `instrument_type`, `expiry`, `strike`, `option_type`, `contract_size`,
`lot_size`, `tick_size`) plus an `InstrumentMeta` bag. Type-specific field extensions (e.g.
`Option.right`) are ratified during Phase 1 implementation — none are added ad hoc without a
D-entry.

```python
session.equity("NSE", "RELIANCE")
session.index("NSE", "NIFTY")
session.future("NFO", "NIFTY", expiry=date(2026, 7, 30))
session.option("NFO", "NIFTY", expiry=date(2026, 7, 30), strike=Price(value=Decimal("25000")), right="CE")
```

## 4. Ownership and mutability rules

### 4.1 Immutable domain objects
Canonical domain objects are value-based and should be treated as immutable snapshots.

Examples:
- `Instrument` and all subclasses
- `Quote`
- `Candle`
- `OptionChain`
- `Expiry`
- `OptionPair`
- `Position`
- `PortfolioSnapshot`
- `HistoricalSeries`

All of the above are frozen dataclasses in the v3 domain package. Services never mutate a
returned snapshot; they return fresh instances.

### 4.2 Mutable runtime objects
These are stateful runtime views and may be refreshed by the framework:
- `TradingSession`
- `Order` status (an `Order` object transitions via a state machine, never via raw field writes)
- `PortfolioService` views
- live stream subscriptions

### 4.3 Provider metadata is separate
Provider-native metadata must never leak into the base object model.

Use a structured field such as:
- `provider_metadata: ProviderMetadata | None`

This keeps the object model stable while still allowing broker-specific debugging.
`ProviderMetadata` is an opaque, serializable bag (`dict[str, Any]`-backed) that may only be
read, never relied upon for business logic.

## 5. Public API contracts

### 5.1 TradingSession

```python
class TradingSession:
    def market(self) -> MarketService: ...
    def trade(self) -> TradeService: ...
    def portfolio(self) -> PortfolioService: ...
    def scanner(self) -> ScannerService: ...
    def stream(self) -> StreamService: ...
    def analytics(self) -> AnalyticsService: ...
    def extension(self) -> ExtensionService: ...
    def close(self) -> None: ...

    # Instrument factories
    def equity(self, exchange: str, symbol: str) -> Equity: ...
    def index(self, exchange: str, symbol: str) -> Index: ...
    def future(self, exchange: str, underlying: str, expiry: date) -> Future: ...
    def option(self, exchange: str, underlying: str, expiry: date,
               strike: Price, right: str) -> Option: ...
```

### 5.2 MarketService

```python
class MarketService:
    def quote(self, instrument: Instrument) -> Quote: ...
    def ltp(self, instrument: Instrument) -> Price: ...
    def depth(self, instrument: Instrument) -> Depth: ...
    def history(
        self,
        instrument: Instrument,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> HistoricalSeries: ...
    def option_chain(
        self, underlying: Instrument, expiry: date | str | None = None
    ) -> OptionChain: ...
    def search(self, query: str) -> list[Instrument]: ...
```

Contract rules:
- every method returns a canonical domain type; no `list[Any]`, no `dict` leaks
- missing capability raises `CapabilityNotSupportedError`, never silently returns `[]`
- `option_chain()` is available only when the provider capability `supports_option_chain` is true

### 5.3 TradeService

```python
class TradeService:
    def place_order(self, request: OrderRequest) -> OrderReceipt: ...
    def cancel_order(self, order_id: OrderId) -> Order: ...
    def modify_order(self, order_id: OrderId, request: OrderRequest) -> Order: ...
    def get_order(self, order_id: OrderId) -> Order: ...
    def get_orderbook(self) -> list[Order]: ...
```

### 5.4 PortfolioService

```python
class PortfolioService:
    def get_positions(self) -> list[Position]: ...
    def get_holdings(self) -> list[Position]: ...
    def get_account(self) -> AccountSnapshot: ...
    def get_portfolio(self) -> PortfolioSnapshot: ...
```

### 5.5 ScannerService

```python
class ScannerService:
    def run(self, scanner: ScannerDefinition) -> list[ScannerResult]: ...
    def top(self, scanner: ScannerDefinition, limit: int = 20) -> list[ScannerResult]: ...
```

## 6. Core return types

### 6.1 Quote

```python
@dataclass(frozen=True)
class Quote:
    instrument: Instrument
    ltp: Price
    bid: Price | None
    ask: Price | None
    volume: int | None
    ohlc: OHLC | None                 # intraday snapshot OHLC when the provider exposes it
    depth: Depth | None               # 5-level market depth when present
    timestamp: datetime
    exchange: str
    provider: str
    metadata: dict[str, Any] | None = None
    provider_metadata: ProviderMetadata | None = None
```

### 6.2 HistoricalSeries

```python
@dataclass(frozen=True)
class HistoricalSeries:
    instrument: Instrument
    timeframe: Timeframe
    candles: list[Candle]
    start: datetime
    end: datetime

    def to_dataframe(self) -> Any: ...                       # pandas.DataFrame
    def to_polars(self) -> Any: ...                          # polars.DataFrame
    def to_arrow(self) -> Any: ...                           # pyarrow.Table
    def resample(self, timeframe: Timeframe) -> HistoricalSeries: ...
    def slice(self, start: datetime, end: datetime) -> HistoricalSeries: ...
    def rolling(self, window: int) -> HistoricalSeries: ...
    def indicator(self, name: str, **params: Any) -> HistoricalSeries: ...
    def indicators(self, names: list[str], **params: Any) -> HistoricalSeries: ...
    def window(self, size: int) -> HistoricalSeries: ...
    def stream(self) -> StreamService: ...                   # live continuation of this series
```

Notes:
- `HistoricalSeries` is the canonical time-series return type. It never locks the framework to pandas.
- Conversion methods (`to_dataframe`, `to_polars`, `to_arrow`) return the underlying candle data in that format.
- `stream()` requires an active session and provider streaming capability.

### 6.3 OptionChain

```python
@dataclass(frozen=True)
class OptionChain:
    underlying: Instrument

    def expiries(self) -> list[Expiry]: ...
    def expiry(self, date: date) -> Expiry | None: ...
```

### 6.4 Expiry

```python
@dataclass(frozen=True)
class Expiry:
    underlying: Instrument
    expiry_date: date
    pairs: list[OptionPair]

    def atm(self, offset: int = 0) -> OptionPair: ...
    def otm(self, strikes: int = 5) -> list[OptionPair]: ...
    def itm(self, strikes: int = 5) -> list[OptionPair]: ...
```

Resolved semantics (see [08-api-decisions.md](08-api-decisions.md) D-3):
- `atm(offset=0)` returns the at-the-money `OptionPair`. Positive `offset` moves toward ITM
  (call side) strikes, negative toward OTM — always returning an `OptionPair`.
- `otm(strikes=n)` returns the `n` out-of-the-money `OptionPair`s, ordered nearest-strike first.
- `itm(strikes=n)` returns the `n` in-the-money `OptionPair`s, ordered nearest-strike first.

### 6.5 OptionPair

```python
@dataclass(frozen=True)
class OptionPair:
    call: Option
    put: Option
    strike: Price
```

### 6.6 ScannerResult

```python
@dataclass(frozen=True)
class ScannerResult:
    instrument: Instrument
    score: float
    matched_conditions: list[str]
    indicator_values: dict[str, float]
    rank: int
    metadata: dict[str, Any]
```

### 6.7 OrderRequest

```python
@dataclass(frozen=True)
class OrderRequest:
    instrument: Instrument
    side: OrderSide
    order_type: OrderType
    quantity: Quantity
    price: Price | None = None
    trigger_price: Price | None = None
    time_in_force: TimeInForce = TimeInForce.DAY
    product_type: ProductType = ProductType.INTRADAY
    correlation_id: CorrelationId | None = None
    tag: str | None = None
    # Dhan super-order extension fields; ordinary orders leave these unset.
    target_price: Price | None = None
    stop_loss_price: Price | None = None
    trailing_jump: Price | None = None
```

For Dhan super-orders, `price`, `target_price`, and `stop_loss_price` are required.
Protective prices are side-aware: BUY requires `stop_loss_price < price < target_price`;
SELL requires `target_price < price < stop_loss_price`. Invalid requests are rejected before
provider I/O.

### 6.8 Supporting return types

```python
@dataclass(frozen=True)
class Depth:
    instrument: Instrument
    bids: tuple[tuple[Price, Quantity], ...]
    asks: tuple[tuple[Price, Quantity], ...]
    timestamp: datetime | None = None

@dataclass(frozen=True)
class OHLC:
    open: Price
    high: Price
    low: Price
    close: Price

@dataclass(frozen=True)
class Candle:
    instrument: Instrument
    timeframe: Timeframe
    ohlc: OHLC
    volume: Quantity
    timestamp: datetime

@dataclass(frozen=True)
class Fill:
    order_id: OrderId
    instrument: Instrument
    side: OrderSide
    quantity: Quantity
    price: Price
    timestamp: datetime

# field is used below; the spec code blocks assume `from dataclasses import dataclass, field`.

@dataclass(frozen=True)
class Signal:
    instrument: Instrument
    direction: OrderSide
    strength: float
    reason: str
    metadata: dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class StrategyContext:
    # Runtime reference is intentionally opaque at the domain boundary; the
    # implementation uses Any to avoid a domain-to-SDK import cycle.
    session: Any
    position: Position | None = None
    balance: Money | None = None

@dataclass(frozen=True)
class Condition:
    name: str                         # e.g. "rsi_above", "volume_surge"
    params: dict[str, Any] = field(default_factory=dict)
    operator: str = ">"              # comparison used against the evaluated value
    threshold: float | int | None = None

@dataclass(frozen=True)
class ScannerDefinition:
    universe: list[Instrument]
    conditions: list[Condition]
    rank_by: str = "score"
    limit: int = 20

@dataclass(frozen=True)
class InstrumentMeta:
    description: str | None = None
    isin: str | None = None
    lot_size: int | None = None
    tick_size: Price | None = None
    extra: dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class ProviderMetadata:
    provider: str
    native_id: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)   # read-only diagnostics, never business data

@dataclass(frozen=True)
class AccountSnapshot:
    account_id: AccountId
    balance: Money | None = None
    margin: Money | None = None
    equity: Money | None = None
```

Contract note: `Signal`, `Condition`, and `ScannerDefinition` field schemas are implemented as
 the committed Phase 7 baseline. `StrategyContext` is implemented with an intentionally opaque
 `Any` session reference to avoid a domain-to-SDK import cycle; a typed protocol boundary remains
 a future non-blocking follow-up. `StreamService`, `AnalyticsService`, and `ExtensionService`
 method sets are ratified in [08-api-decisions.md](08-api-decisions.md) D-15/D-16.

## 7. Lifecycle rules

### 7.1 Session lifecycle

```text
NEW -> CONFIGURED -> INITIALIZED -> READY -> RUNNING -> STOPPING -> STOPPED
```

Transitions are one-way. `TradingSession` exposes `state: SessionState` and refuses service
calls outside the `READY`/`RUNNING` states.

### 7.2 Live objects are snapshots
Objects returned by `quote()`, `depth()`, `history()` and `portfolio()` are snapshots of current state, not long-lived mutable references. A snapshot is never refreshed in place; the caller re-fetches.

### 7.3 Order lifecycle

```text
NEW -> PENDING -> ACK -> PARTIALLY_FILLED -> FILLED -> CANCELLED -> REJECTED
```

The domain `OrderStatus` enum must cover the states above; the skeleton's `SUBMITTED` and
`UNKNOWN` values are aliases/terminal states to be reconciled during implementation.

### 7.4 Safe startup and shutdown
- live trading is disabled unless explicitly enabled
- startup must fail closed when auth or safety gating is invalid
- shutdown should stop streaming before disconnecting provider adapters

## 8. Error model

The SDK exposes stable domain-level exceptions rather than broker-native exceptions.

```python
class SDKError(Exception): ...
class AuthenticationError(SDKError): ...
class RateLimitError(SDKError): ...
class BrokerUnavailableError(SDKError): ...
class OrderRejectedError(SDKError): ...
class InstrumentNotFoundError(SDKError): ...
class CapabilityNotSupportedError(SDKError): ...
class SessionStateError(SDKError): ...
```

Rules:
- no public service method raises `NotImplementedError` for missing provider features — use `CapabilityNotSupportedError`
- no public service method silently returns `[]`/`None` on capability absence — fail loudly
- provider-native exceptions are translated at the adapter boundary and never cross into the SDK layer

## 9. Domain semantics

The API should guarantee:
- stable object types for public APIs
- no raw provider dicts in user code
- no provider-specific assumptions in strategy code
- provider differences isolated behind capability checks
- consistent return types across brokers and replay mode

## 10. Implementation law

The framework must not ship a public API whose return types are undefined or inconsistent across providers.

If the runtime cannot guarantee a stable return type, the call is not part of the public SDK contract.

## 11. Acceptance criteria

The SDK is valid when:
- every public method returns a known domain type
- each return type is stable across Dhan, Upstox, Paper, and Replay
- strategies depend on canonical objects, not raw broker payloads
- capability checks prevent unsupported features from being called
- lifecycle and mutability are defined and testable

## 12. FDS contract questions (per object)

Every public object must answer these questions before implementation. The ratified answers
for v3 are recorded in [08-api-decisions.md](08-api-decisions.md).

| Question | Rule for v3 |
|---|---|
| What object is returned? | Always the canonical domain type named in §5/§6 — never `Any`, `dict`, or broker types |
| Who owns it? | Services create and return; callers may read, may not mutate; session owns long-lived services |
| Is it mutable? | Domain objects immutable (frozen); runtime objects (`Order`, session) stateful via explicit transitions |
| Is it cached? | Snapshot results are not cached by default; `HistorySeries` and `OptionChain` may be cached per provider policy, never reused across sessions |
| Is it reused? | No object identity reuse across calls — fresh instances each call |
| Can it be compared? | Value objects and frozen domain objects implement `__eq__`/`__hash__` by value |
| Can it be serialized? | All domain objects serialize to/from JSON via `to_dict()`/`from_dict()` |
| Can it be passed between threads? | Yes — immutable domain objects are thread-safe; runtime objects are not |
| Snapshot or live view? | Snapshot, unless explicitly a `StreamSubscription` |
| Does it carry provider metadata? | Yes, via `provider_metadata: ProviderMetadata \| None`, never as business data |
| Does it lazily load additional data? | No — objects are fully materialized; lazy loads are explicit methods (`expiry()`, `stream()`) |
