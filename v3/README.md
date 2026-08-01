# TradeXV2 v3

This folder is the clean-room implementation plan for the next version of the trading framework.

Goal:
- build the platform from a domain-first SDK contract
- keep broker adapters thin and replaceable
- avoid refactoring the legacy app in place
- drive implementation using TDD, small failing specs, and strict layering

## Design principle

We should design the public SDK before implementing the internal plumbing.

The order of importance is:
1. domain objects and public API contracts
2. broker adapters and provider mapping
3. runtime orchestration and lifecycle
4. operational safeguards and observability
5. performance tuning after correctness stabilizes

## v3 target shape

```text
v3/
├── README.md
├── docs/
│   ├── README.md
│   ├── architecture.md
│   ├── components.md
│   ├── flows.md
│   ├── patterns.md
│   ├── phase-plan.md
│   ├── testing.md
│   ├── review-checklist.md
│   └── spec/
│       ├── README.md
│       ├── 01-sdk-spec.md
│       ├── 02-broker-capabilities.md
│       ├── 03-runtime-and-lifecycle.md
│       └── 04-safety-and-ops.md
├── src/
│   ├── app/
│   ├── domain/
│   ├── brokers/
│   ├── adapters/
│   ├── runtime/
│   ├── services/
│   ├── data/
│   ├── strategies/
│   ├── scanners/
│   ├── observability/
│   └── config/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── contract/
│   └── regression/
└── ...
```

## Core direction

- Broker code is a provider adapter, not the system core.
- Domain objects are the canonical language of the platform.
- Runtime decides provider, credentials, and lifecycle.
- Strategies, scanners, analytics, and replay all operate on domain objects.
- Broker-native payloads are intentionally translated at the boundaries.

## High-level dependency direction

```text
app / strategy / scanner
        ↓
    domain sdk
        ↓
   services + orchestration
        ↓
 provider adapters (Dhan / Upstox / Paper)
        ↓
   broker/http/ws transport
```

## V3 design guardrails

- no code is written before API contracts are agreed
- no broker-specific object leaks upward into strategy code
- no raw dicts in public SDK
- no provider-specific logic in app layer
- every major behavior must have a failing test first
- every adapter must conform to the same SDK contract

## Source of truth for implementation

This v3 plan is informed by the existing code in:
- src/plugins/brokers/
- src/domain/
- src/runtime/
- src/config/
- tests/unit/plugins/brokers/

The goal is not to refactor the old tree in place. The goal is to map the lessons learned into a cleaner v3 baseline that can be built quickly and safely.
