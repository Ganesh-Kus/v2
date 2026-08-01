# Patterns

## 1. Pattern set for v3

This version should intentionally use a small, explicit set of software patterns rather than ad hoc layering.

## 2. Domain-first pattern

Problem:
- provider APIs vary
- app logic should not know provider quirks

Solution:
- define canonical domain objects
- convert provider-native payloads at the edge
- keep all public APIs domain-based

Example:
- strategy receives Quote, not raw JSON
- order placement returns OrderReceipt, not broker-specific ack object

## 3. Adapter pattern

Problem:
- every broker exposes different APIs

Solution:
- implement adapter per broker
- each adapter conforms to a shared adapter contract
- the rest of the app depends on the contract, not the concrete provider

## 4. Capability pattern

Problem:
- not all brokers support all features equally

Solution:
- provider exposes capabilities
- runtime and services check capability before using advanced features

Example:
- supports_super_order
- supports_option_chain
- supports_forever_order

## 5. Repository / data access pattern

Problem:
- market data and order metadata are stored and fetched in multiple ways

Solution:
- use repository-style services for market data, orders, positions, and accounts
- keep provider adapters and local cache behind repositories

## 6. Session / runtime composition pattern

Problem:
- app needs to run in live, paper, and replay modes

Solution:
- create a runtime session object
- inject dependencies via a SessionBuilder or container
- vary provider and services by mode

## 7. Strategy-context pattern

Problem:
- strategies should not interact with low-level broker details

Solution:
- strategy receives a domain context with market, portfolio, and order interfaces
- broker access is hidden behind the runtime service layer

## 8. Event-driven pattern

Problem:
- live data, fills, and state changes need to propagate smoothly

Solution:
- normalize provider events into domain event types
- distribute them via an event bus / dispatcher
- keep execution engine and strategies decoupled from transport details

## 9. Token lifecycle pattern

Problem:
- broker tokens expire and must be refreshed safely

Solution:
- central TokenManager
- token refresh behind lock + refresh policy
- broadcast token changes to stream consumers
- handle cooldown and rate limits before minting

This pattern matches the existing broker infrastructure and should be preserved in v3.

## 10. Retry / circuit-breaker pattern

Problem:
- external broker calls fail intermittently or become unhealthy

Solution:
- classify retryable vs non-retryable requests
- use backoff and jitter
- fail fast when provider is unhealthy
- protect the system from cascading failures

## 11. Idempotency pattern

Problem:
- duplicate order requests can cause duplicate placement

Solution:
- correlation id per logical order intent
- idempotency store or dedupe tables
- broker request deduplication must be part of the order lifecycle

## 12. Safety / kill-switch pattern

Problem:
- live trading must not proceed without explicit authorization

Solution:
- default all live operations to disabled
- require sentinel or config to enable them
- enforce safety check in TradeService and runtime startup

## 13. TDD / contract-first pattern

Problem:
- provider quirks can distort the public SDK

Solution:
- write failing contract tests for each public object and service method
- confirm behavior before implementing provider mappings
- verify provider adapters against the same contract suite

## 14. Layer boundaries to enforce

- Domain: no network, no broker imports
- Services: no raw broker payloads
- Adapters: may use provider SDKs and raw HTTP/WS
- Runtime: compose and manage lifecycle only
- Strategies: depend on domain services and SDK objects

## 15. Pattern to avoid

Do not design the framework around:
- raw broker response types
- provider-specific enums
- direct websocket payload classes in strategy code
- order APIs that vary by broker without a common model

The platform should not expose the provider API as the app API.
