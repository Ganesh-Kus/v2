# Implementation Plan Derived from the Verified Specifications

## 1. Purpose

This document converts the design and safety requirements into a concrete, test-first implementation plan for v3.

The implementation work must follow the specs in this folder, not drift into ad hoc architecture choices or provider-specific API experiments.

## 2. Governing principle

All implementation is bound by the spec set:
- [01-sdk-spec.md](01-sdk-spec.md)
- [02-broker-capabilities.md](02-broker-capabilities.md)
- [03-runtime-and-lifecycle.md](03-runtime-and-lifecycle.md)
- [04-safety-and-ops.md](04-safety-and-ops.md)
- [05-framework-sdk-design.md](05-framework-sdk-design.md)
- [06-instrument-identity-and-symbol-mapping.md](06-instrument-identity-and-symbol-mapping.md)
- [08-api-decisions.md](08-api-decisions.md) — ratified answers to every FDS object question; new public API surface requires a RATIFIED decision here before code is written

The plan below is the executable implementation sequence.

> **Execution coordination:** the *how* (TDD workflow, parallel agent workstreams, integration
> gates, clean-room feature-parity inventory vs the legacy `src/` tree) is governed by
> [09-multi-agent-tdd-execution-plan.md](09-multi-agent-tdd-execution-plan.md). This document
> defines the *what* (phases and acceptance criteria); 09 defines the *who/how* (agents, TDD,
> gates).

## 3. Phase 0 — freeze the public SDK contract

### Goal
Define the exact public framework objects and method signatures before building implementation.

### Required work
- `TradingSession`
- `MarketService`
- `TradeService`
- `PortfolioService`
- `ScannerService`
- `Instrument` hierarchy and canonical IDs
- `Quote`, `HistoricalSeries`, `OptionChain`, `ScannerResult`
- lifecycle and error contracts
- ratify remaining decisions in [08-api-decisions.md](08-api-decisions.md) (P-1..P-3 open items)

### Required tests
- public API returns stable types
- no raw broker payload leaks into strategy layer
- all service methods return domain objects

### Exit criteria
- every public call has a stable return type
- no object contract is ambiguous
- every FDS object question in 05 §12 has a RATIFIED decision

## 4. Phase 1 — canonical instrument identity and symbol normalization

### Goal
Lock the symbol/security-id mapping model.

### Required work
- canonical `InstrumentId`
- symbol normalization helpers
- instrument resolver and reverse lookup
- provider wire adapters for Dhan and Upstox terms

### Required tests
- symbol normalization tests
- exchange normalization tests
- reverse mapping tests
- option/future alias resolution tests
- collision rejection tests

### Exit criteria
- canonical ID is the only app-layer identity
- broker-native keys are confined to adapters

## 5. Phase 2 — adapter contract and provider capability matrix

### Goal
Make provider differences explicit and contract-safe.

### Required work
- shared adapter protocol
- broker capability model
- Dhan/Upstox/Paper capability flags
- capability checks before advanced operation calls

### Required tests
- capability flags are frozen and truthful
- unsupported capability raises typed error
- each adapter satisfies the shared protocol

### Exit criteria
- advanced broker features are gated and typed

## 6. Phase 3 — runtime lifecycle and startup safety

### Goal
Define safe runtime startup and shutdown semantics.

### Required work
- session lifecycle states
- startup bootstrap flow
- live-mode auth requirements
- live-order gating
- environment freeze rules

### Required tests
- boot fails for missing risk binding
- live mode fails without adapter or auth
- startup continues after non-fatal warmup issues
- shutdown order is deterministic

### Exit criteria
- runtime is safe by default and testable

## 7. Phase 4 — auth, rate limits, retries, telemetry

### Goal
Implement the broker operational safety layer.

### Required work
- token lifecycle port, broadcast, scheduler
- retry policy
- rate-limit bucket logic
- circuit breaker
- metrics and health reporting

### Required tests
- token refresh occurs on rejected or expired token
- 429 triggers cooldown
- write endpoints are not retried unsafely
- auth failure retries once with refreshed token

### Exit criteria
- the runtime is resilient under transient provider failures without corrupting state

## 8. Phase 5 — market data, historical series, and option chain

### Goal
Build the public market API around the canonical objects.

### Required work
- `Quote`, `Depth`, `Candle`, `HistoricalSeries`
- `OptionChain`, `Expiry`, `OptionPair`
- batch quote/LTP support
- historical data normalization

### Required tests
- return types are consistent across providers
- option chain semantics are stable
- history slicing and resampling work as expected

### Exit criteria
- market data API is provider-neutral and consistent

## 9. Phase 6 — order execution and portfolio modeling

### Goal
Build a robust execution and portfolio surface.

### Required work
- `OrderRequest`, `Order`, `OrderReceipt`, `Fill`
- `Position`, `AccountSnapshot`, `PortfolioSnapshot`
- pre-trade validation
- order status flow
- idempotency on write operations

### Required tests
- order lifecycle transitions are valid
- idempotent correlation behavior works
- portfolio aggregates are consistent with broker state

### Exit criteria
- execution and portfolio semantics are stable cross-provider

## 10. Phase 7 — scanner and strategy API

### Goal
Make strategy and scanner code operate on framework objects instead of raw broker payloads.

### Required work
- `Signal`
- `StrategyContext`
- `ScannerDefinition`
- `ScannerResult`
- ranking and filter pipeline

### Required tests
- scanner returns structured results
- strategy receives canonical instrument and quote data
- result objects contain enough metadata for decision-making

### Exit criteria
- all strategy/scanner code can run without broker-specific knowledge

## 11. Phase 8 — parity and regression guardrails

### Goal
Ensure that Dhan, Upstox, Paper, and Replay behave under the same public contract.

### Required work
- contract suite
- integration harness
- parity checks
- regression tests for known broker pitfalls

### Required tests
- Dhan and Upstox satisfy the same external contract
- live-order safety remains enabled only by explicit configuration
- token refresh and rate-limit behavior remains stable

### Exit criteria
- same strategy logic can run across supported providers without provider-specific branching

## 12. Execution order for the v3 team

### Workstream A — SDK / domain contract
- `InstrumentId`, `Instrument` hierarchy
- public services and response objects
- contract tests

### Workstream B — instrument mapping and adapter boundary
- canonical symbol normalization
- wire adapter mapping and reverse lookup
- adapter contract tests

### Workstream C — runtime and safety
- lifecycle tests
- auth + retry + rate-limit tests
- kill-switch and live-order gating

### Workstream D — integration and parity
- Dhan vs Upstox contract tests
- replay / paper parity
- regression suite

## 13. Final development rule

No implementation should begin without a failing test proving the contract.

No public SDK method may be added without:
- a clear return type
- a domain contract definition
- an acceptance test
- a compatibility check against broker adapter behavior

## 14. Definition of done for v3 foundation

The v3 foundation is complete when:
- public SDK types are defined and stable
- canonical instrument identity is enforced
- broker differences are isolated to adapters
- runtime safety is default-on
- token lifecycle and rate limiting are tested
- provider parity is validated
- the system is clean-room implementable from the spec alone
