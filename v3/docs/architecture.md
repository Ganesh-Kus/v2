# Architecture

## 1. Purpose

This document defines the architecture for v3: a clean domain-first, config-driven trading SDK with provider adapters for live brokers and simulation layers.

The system should be:
- provider-independent at the SDK layer
- operationally safe by default
- testable end-to-end with real contract checks
- easy to extend with new brokers or data sources

## 2. Architecture principles

### 2.1 Domain-first SDK
The public API should be built on stable domain objects, not provider-native endpoints.

Examples:
- quote() -> Quote
- history() -> HistoricalSeries
- option_chain() -> OptionChain
- place_order() -> OrderReceipt
- get_positions() -> list[Position]

### 2.2 Provider isolation
Broker integrations are external adapters. They map provider APIs into the canonical domain model.

### 2.3 Explicit capability model
Every provider advertises what it supports.

Examples:
- supports_market_order
- supports_option_chain
- supports_super_order
- supports_forever_order
- supports_stream_depth
- supports_batch_market_data

### 2.4 Safe default behavior
Live order placement must be disabled unless the runtime explicitly enables it.

### 2.5 TDD-first implementation
Every feature begins with a failing test for behavior and contract.

## 3. Layered architecture

```text
+------------------------------------------------------------+
|                        User / Strategy / App                 |
+------------------------------------------------------------+
                            |
                            v
+------------------------------------------------------------+
|                     Public Domain SDK                       |
|   MarketService | TradeService | PortfolioService          |
|   Scanner | Strategy | Session | Runtime                   |
+------------------------------------------------------------+
                            |
                            v
+------------------------------------------------------------+
|                    Application Services                     |
|   orchestration, execution engine, risk checks, lifecycle  |
+------------------------------------------------------------+
                            |
                            v
+------------------------------------------------------------+
|                Provider Adapters / Broker Gateways           |
|   DhanGateway | UpstoxGateway | PaperGateway | Replay       |
+------------------------------------------------------------+
                            |
                            v
+------------------------------------------------------------+
|             Transport, auth, rate limits, retry, streams    |
|   HTTP / WS / token lifecycle / idempotency / cooldown     |
+------------------------------------------------------------+
```

## 4. Container view

```text
TradingSession
  ├── MarketService
  ├── TradeService
  ├── PortfolioService
  ├── ScannerService
  ├── RiskService
  ├── DataService
  ├── BrokerManager
  └── ExecutionEngine
```

## 5. Core responsibilities

### 5.1 Domain layer
Owns canonical data types and value objects.

Responsibilities:
- Quote, Candle, Order, Position, Portfolio
- Instrument hierarchy and ids
- validation and normalization
- timeframes and enums
- immutable domain contracts

### 5.2 Services layer
Owns orchestration and runtime logic.

Responsibilities:
- market access
- order placement pipeline
- account reading
- lifecycle checks
- scanning and ranking
- risk gating

### 5.3 Broker layer
Owns translation between external provider APIs and domain types.

Responsibilities:
- authentication and token refresh
- rate limit handling
- HTTP + WebSocket transport
- provider capability mapping
- adapter implementation per broker

### 5.4 Runtime layer
Owns session lifecycle and wiring together dependencies.

Responsibilities:
- build session from config
- select broker provider
- start/stop components
- startup health checks
- runtime configuration injection

## 6. Runtime flow

```mermaid
flowchart TD
    A[Config] --> B[SessionBuilder]
    B --> C[BrokerFactory]
    C --> D[Provider Adapter]
    D --> E[Auth + Token Manager]
    E --> F[Market/Trade/Portfolio Services]
    F --> G[Execution Engine]
    G --> H[Risk / Kill switch]
    H --> I[Live / Paper / Replay mode]
```

## 7. Live trading flow

```mermaid
sequenceDiagram
    participant User
    participant Session
    participant MarketService
    participant RiskService
    participant TradeService
    participant Broker

    User->>Session: create session
    Session->>Broker: connect & authenticate
    Broker-->>Session: ready
    User->>MarketService: quote()/history()
    MarketService->>Broker: fetch data
    Broker-->>MarketService: domain Quote / bars
    User->>RiskService: validate order
    RiskService-->>TradeService: approved
    TradeService->>Broker: place order
    Broker-->>TradeService: order receipt
    TradeService-->>User: confirmed order
```

## 8. Data flow

```text
provider response
    ↓
adapter translation
    ↓
domain object
    ↓
service / strategy consumption
    ↓
execution or analysis
```

## 9. Dependency rules

Rules:
- domain must not import broker code
- services may depend on domain and capability contracts
- adapters may depend on domain and provider clients
- runtime may depend on all layers
- app/strategy code must not depend on raw provider payloads

## 10. Important implementation choices

### 10.1 Avoid provider-specific object leakage
A strategy should never receive a raw Dhan response or Upstox payload.

### 10.2 Prefer canonical domain objects everywhere
All public methods should return domain objects or typed collections.

### 10.3 Dialect-specific features remain optional
Features like super-order, GTT, or diverse protocol-specific capabilities are exposed only if capability is present and approved.

### 10.4 Broker layer is not the business logic owner
Business logic belongs in services and strategy layers.

## 11. v3 expected deliverables

- stable public SDK contract
- provider adapters for Dhan / Upstox / Paper / Replay
- safe runtime composition
- test-first contract suite
- observability and operational safeguards
- documented provider capability matrix
