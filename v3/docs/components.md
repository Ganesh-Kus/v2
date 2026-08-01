# Components

## 1. Component catalog

### 1.1 Session
Owns the runtime lifecycle for a trading session.

Responsibilities:
- configure broker/provider
- create service graph
- start and stop runtime
- expose public API to strategies and scripts
- coordinate mode: live, paper, replay

### 1.2 MarketService
Provides market access in canonical domain format.

Responsibilities:
- quote, ltp, depth
- batch quotes
- historical data access
- option chain access
- instrument discovery

Public API examples:
- quote(instrument_id) -> Quote
- depth(instrument_id) -> Depth
- history(instrument_id, timeframe, start, end) -> HistoricalSeries
- option_chain(underlying) -> OptionChain

### 1.3 TradeService
Owns order placement and order lifecycle behavior.

Responsibilities:
- validate order request
- assign correlation id
- send to broker adapter
- track order receipt and status
- map broker result to domain OrderReceipt / Order object

### 1.4 PortfolioService
Owns account and position state.

Responsibilities:
- get holdings
- get positions
- get account snapshot
- compute PnL summaries
- merge broker snapshot with local domain state

### 1.5 RiskService
Owns safety and pre-trade validation.

Responsibilities:
- max risk checks
- exposure checks
- order validation
- kill-switch gating
- environment-specific restrictions

### 1.6 ScannerService
Owns scan execution and ranking.

Responsibilities:
- run scanner definitions
- evaluate instruments against conditions
- return ScannerResult objects
- support ranking, sorting, and filtering

### 1.7 DataService
Owns historical and streaming data ingestion.

Responsibilities:
- provider sync
- local cache management
- time series access
- data refresh and replay support

### 1.8 BrokerManager
Owns provider selection and lifecycle.

Responsibilities:
- select adapter by broker config
- initialize auth/token manager
- expose provider capabilities
- maintain runtime health state

### 1.9 ExecutionEngine
Owns asynchronous execution workflow and live event loop.

Responsibilities:
- handle incoming tick / bar / order events
- pass events into strategy logic
- reconcile order state
- emit execution and fill events

### 1.10 ProviderAdapter
Provider-specific adapter interface.

Responsibilities:
- translate provider payloads into domain objects
- maintain broker-specific credentials and auth flow
- manage rate limiting and retry policy for that provider

## 2. Provider adapters

### 2.1 DhanAdapter
Live Dhan adapter implementation.

Responsibilities:
- access-token handling
- auth refresh logic
- market data translation
- order translation
- capability reporting

### 2.2 UpstoxAdapter
Live Upstox adapter implementation.

Responsibilities:
- OAuth / TOTP / refresh semantics
- market-data translation
- order mapping
- stream integration
- capability reporting

### 2.3 PaperAdapter
Simulation layer for safe local testing.

Responsibilities:
- in-memory market simulation
- paper order execution
- no external network dependency

### 2.4 ReplayAdapter
Replays historical data against the same domain contracts.

Responsibilities:
- deterministic sequence replay
- event timestamp simulation
- identical service interfaces as live mode

## 3. Shared infrastructure components

### 3.1 TokenManager
Owns token mint/refresh policy.

### 3.2 RetryPolicy
Owns automatic retry rules.

### 3.3 RateLimiter
Owns request bucket enforcement.

### 3.4 CircuitBreaker
Owns fail-fast behavior when broker is unhealthy.

### 3.5 IdempotencyStore
Owns deduplication for order placement requests.

### 3.6 MetricsCollector
Owns counters/timers/events for health and debugging.

## 4. Domain object model

### 4.1 Instrument hierarchy
- Instrument
  - Equity
  - Future
  - Option
  - Index
  - Currency
  - Commodity

### 4.2 Market objects
- Quote
- Depth
- Candle
- OHLC
- HistoricalSeries
- OptionChain
- Expiry
- OptionPair

### 4.3 Execution objects
- OrderRequest
- Order
- OrderReceipt
- Fill
- Position
- PortfolioSnapshot

### 4.4 Strategy objects
- Signal
- StrategyContext
- ScannerDefinition
- ScannerResult

## 5. Ownership and boundaries

- Session owns services
- Services own orchestration and validation
- Adapters own provider translation only
- Domain owns canonical semantics
- Runtime owns process lifecycle and wiring

## 6. Implementation rule

No component should reach directly into provider-specific payloads beyond the adapter layer.
