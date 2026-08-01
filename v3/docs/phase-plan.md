# Phase-wise implementation plan

## Phase 0 — Alignment and freeze the contract

### Goal
Freeze the public SDK object model before implementation.

### Deliverables
- canonical domain model
- public service interfaces
- return types and lifecycle semantics
- core capability matrix
- error taxonomy

### Key decisions
- What is a Quote, Depth, HistoricalSeries, Order, Position, PortfolioSnapshot?
- What does each service return?
- What is immutable vs live?
- Which fields are present in all providers?
- Which are provider-optional?

### Output
- SDK contract document
- contract tests for all public objects

### Exit criteria
All public API objects are defined and all calls have a specific return type.

---

## Phase 1 — Core domain and value objects

### Goal
Implement the canonical domain layer independent of any broker system.

### Scope
- Instrument hierarchy
- Quote, Depth, Candle, HistoricalSeries
- Order, OrderRequest, Fill, Position
- PortfolioSnapshot, AccountSnapshot
- Exchange, Segment, Timeframe enums
- price/quantity/money/value objects

### Rules
- no broker imports
- no network access
- no provider-specific classes

### Output
- domain package with strong typed objects
- failing tests for equality, serialization, validation, and lifecycle

### Exit criteria
All domain types compile and pass unit tests without provider code.

---

## Phase 2 — Service contracts and runtime interfaces

### Goal
Define the service layer that the app will depend on.

### Scope
- MarketService
- TradeService
- PortfolioService
- ScannerService
- RiskService
- DataService
- Session / RuntimeBuilder

### Deliverables
- protocol or abstract interface per service
- public method signatures
- contract tests for each service

### Exit criteria
A strategy can be written against the SDK without touching any raw broker types.

---

## Phase 3 — Broker adapter contracts

### Goal
Define the adapter boundary and capability rules.

### Scope
- ProviderAdapter interface
- DhanAdapter, UpstoxAdapter, PaperAdapter, ReplayAdapter
- capability matrix
- provider translation layer

### Deliverables
- adapter contract
- capability metadata
- explicit mapping layer for provider payloads

### Exit criteria
All adapters conform to the same public output contract and provider-specific differences are isolated.

---

## Phase 4 — Auth, token lifecycle, rate limits, retries

### Goal
Stabilize the non-functional guarantees behind the adapter layer.

### Scope
- token manager
- refresh policy
- cooldown / lockout handling
- rate limit buckets
- retry policy
- idempotency
- circuit breaker

### Deliverables
- safe session lifecycle
- auth refresh tests
- retry safety tests
- rate-limit behavior verification

### Exit criteria
A provider can fail transiently without corrupting the system state.

---

## Phase 5 — Market data and historical series

### Goal
Provide consistent market objects and time series behavior across providers.

### Scope
- quote, ltp, depth, batch market data
- historical data normalization
- option chain and expiry mapping
- data caching and provider fallback

### Deliverables
- normalized market object model
- historical series object
- provider parity tests

### Exit criteria
The same market object semantics work for Dhan, Upstox, and paper data.

---

## Phase 6 — Order lifecycle and execution engine

### Goal
Build a consistent order flow with risk and status tracking.

### Scope
- order request validation
- correlation ids
- ack / fill / status mapping
- cancel / modify semantics
- execution engine event flow

### Deliverables
- order lifecycle state machine
- execution engine contract tests
- broker mapping to domain order state

### Exit criteria
Order lifecycle behaves the same in live and replay modes.

---

## Phase 7 — Scanner and strategy APIs

### Goal
Build the platform-facing strategy and scanner surface.

### Scope
- Strategy base class / interface
- Signal generation
- Scanner definitions
- ranking and filter results
- result objects

### Deliverables
- scanner API tests
- strategy contract tests
- scoring and filtering semantics

### Exit criteria
Strategies operate on domain objects and no longer depend on broker types.

---

## Phase 8 — Runtime, safety, and operational readiness

### Goal
Productionize the runtime with safe defaults and observability.

### Scope
- startup gating
- live order disable-by-default
- kill switch
- health checks
- metrics / logs / alerts
- profile and config validation

### Deliverables
- runtime safety tests
- startup probes
- health report model

### Exit criteria
The system is safe to run in paper and controlled live modes.

---

## Phase 9 — Integration and parity tests

### Goal
Verify provider parity and behavior fidelity.

### Scope
- cross-provider contract suite
- same SDK behavior across Dhan and Upstox
- paper and live parity checks
- replay validation

### Deliverables
- contract test suite
- provider parity harness
- regression suite

### Exit criteria
A strategy can run against multiple adapters without changing core logic.

---

## Phase 10 — Performance and hardening

### Goal
Optimize only after correctness and parity are stable.

### Scope
- batching
- caching
- stream reuse
- lock optimization
- memory footprint and latency tuning

### Deliverables
- profiling data
- benchmarks
- perf regressions tracked in CI

### Exit criteria
Performance is measurable and not guessed.

---

## Implementation rule

No phase starts until the previous phase has its contract tests passing.

This keeps v3 from sliding into another refactor loop.
