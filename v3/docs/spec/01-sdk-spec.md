# SDK Specification

## 1. Scope

This document defines the public SDK contract for v3.

The SDK is the application-facing layer. It is deliberately provider-neutral and depends only on canonical domain objects and services.

This contract is intentionally aligned to the real broker surfaces already implemented in the codebase, especially:
- DhanGateway in src/plugins/brokers/dhan/gateway.py
- UpstoxGateway in src/plugins/brokers/upstox/gateway.py
- BrokerAdapter protocol in src/domain/ports/broker_adapter.py
- shared transport and token lifecycle in src/plugins/brokers/common/
- runtime bootstrap in src/runtime/startup.py

The goal is to keep the public SDK complete enough to cover actual product capability, not just an idealized subset.

## 2. Design goals

> Normative reference: object definitions, return types, and lifecycle semantics are ratified in
> [05-framework-sdk-design.md](05-framework-sdk-design.md). This document summarizes the SDK
> contract surface; where the two differ, 05 governs.

- provider-agnostic public API
- typed return values
- domain-first objects
- no raw broker payload exposure
- safe live trading defaults
- deterministic behavior across live, paper, and replay modes

## 3. Public object model

### 3.1 Instrument hierarchy

```text
Instrument
├── Equity
├── Future
├── Option
├── Index
├── Currency
├── Commodity
└── InstrumentMeta
```

Each instrument includes:
- identifier
- exchange
- segment
- symbol
- metadata
- provider references where needed

### 3.2 Market objects

- Quote
- Depth
- Candle
- OHLC
- HistoricalSeries
- OptionChain
- Expiry
- OptionPair

### 3.3 Execution and portfolio objects

- OrderRequest
- Order
- OrderReceipt
- Fill
- Position
- PortfolioSnapshot
- AccountSnapshot

### 3.4 Strategy and scanner objects

- Signal
- StrategyContext
- ScannerDefinition
- ScannerResult

## 4. Public API contracts

### 4.0 Actual capability surface covered by the v3 SDK

The real broker modules already expose the following behavior and the v3 SDK should preserve it at the domain-facing boundary:

- order lifecycle: place/submit, cancel, modify, get_order, get_orderbook
- portfolio state: get_positions, get_holdings, get_funds, mass_status
- market data: get_quote, ltp, depth, history, batch ltp/quote, future chain, option chain
- instrument catalog: load_instruments, search, future chain, expiry list
- advanced broker features: super-order, forever-order, slice-order, eDIS, kill-switch, portfolio stream, batch market data, news, fundamentals
- operational hooks: auth refresh, token status, rate-limit handling, retry safety, connection health

This means the public SDK must not be narrower than the actual broker contract if the runtime is expected to remain feature-complete.

### 4.1 MarketService

```python
class MarketService:
    def quote(self, instrument: Instrument) -> Quote: ...
    def ltp(self, instrument: Instrument) -> Price: ...
    def depth(self, instrument: Instrument) -> Depth: ...
    def history(self, instrument: Instrument, timeframe: Timeframe, start: datetime, end: datetime) -> HistoricalSeries: ...
    def option_chain(self, underlying: Instrument) -> OptionChain: ...
    def search(self, query: str) -> list[Instrument]: ...
```

### 4.2 TradeService

```python
class TradeService:
    def place_order(self, request: OrderRequest) -> OrderReceipt: ...
    def cancel_order(self, order_id: OrderId) -> Order: ...
    def modify_order(self, order_id: OrderId, request: OrderRequest) -> Order: ...
    def get_order(self, order_id: OrderId) -> Order: ...
    def get_orderbook(self) -> list[Order]: ...
```

### 4.3 PortfolioService

```python
class PortfolioService:
    def get_positions(self) -> list[Position]: ...
    def get_holdings(self) -> list[Position]: ...
    def get_account(self) -> AccountSnapshot: ...
    def get_portfolio(self) -> PortfolioSnapshot: ...
```

### 4.4 ScannerService

```python
class ScannerService:
    def run(self, scanner: ScannerDefinition) -> list[ScannerResult]: ...
    def top(self, scanner: ScannerDefinition, limit: int = 20) -> list[ScannerResult]: ...
```

## 5. Ownership and mutation rules

- domain objects are value-like and explicit
- live data objects are snapshots, not long-lived mutable state
- order objects represent broker/order state and must be kept consistent with the provider result
- portfolio snapshots are read-mostly and should be reconstituted from fresh broker state when needed
- provider-specific metadata must remain in ProviderMetadata, not become part of the base SDK contract

## 6. Provider boundary rules

- broker adapters convert raw provider payloads to domain objects
- strategy code never sees raw provider payloads
- provider capability checks happen before advanced feature access
- advanced features may only be used when capability is present

## 7. Non-functional contracts

### 7.1 Auth and token lifecycle
- tokens are refreshed automatically when expired or rejected
- refresh policy must be transparent to the SDK consumer
- live auth failures must raise domain-level errors, not raw transport errors

### 7.2 Rate limiting
- rate limiting is automatic and enforced in the broker transport layer
- the SDK consumer does not choose broker throttling policies manually
- throttling failures become typed framework errors or retryable execution conditions

### 7.3 Retry and safety
- retry only applies to safe/retryable calls
- mutating calls must be idempotent via correlation id
- write operations must be safe under reconnect and retry conditions

### 7.4 Observability
- broker auth, refresh, rate-limit, and retry events are logged and counted
- health checks and liveness probes must expose connection state

## 8. Error model

The SDK should expose stable domain-level exceptions instead of raw provider exceptions.

Examples:
- AuthenticationError
- RateLimitError
- BrokerUnavailableError
- OrderRejectedError
- InstrumentNotFoundError
- CapabilityNotSupportedError

## 9. Public semantics summary

The SDK contract should guarantee:
- stable object types
- consistent lifecycle semantics
- provider-agnostic behavior
- safe default live-order blocking
- clear mapping from provider errors to framework errors

## 10. Acceptance criteria

The SDK is considered valid when:
- all public methods have stable typed return values
- all adapters satisfy the same public contract
- strategy code is independent of broker implementation details
- provider differences are encapsulated behind capability checks
