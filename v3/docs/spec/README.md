# v3 specification set

This folder contains the implementation-first specification documents for the v3 rewrite.

These specifications are intentionally mapped to the actual broker and runtime implementation patterns already present in the repo, including:
- DhanGateway and UpstoxGateway feature surfaces
- BrokerAdapter protocol coverage
- BrokerCapabilities flags
- HttpTransport rate limits, retries, circuit breaker, and auth refresh
- TokenLifecyclePort, TokenBroadcast, and TokenRefreshScheduler
- runtime startup gating and safety semantics

The purpose is to ensure the v3 scope is complete and not narrower than the features already verified in the live codebase.

## Documents

1. [01-sdk-spec.md](01-sdk-spec.md) — public SDK contract and typed domain surfaces
2. [02-broker-capabilities.md](02-broker-capabilities.md) — capability model and provider boundary rules
3. [03-runtime-and-lifecycle.md](03-runtime-and-lifecycle.md) — session startup, readiness, and shutdown semantics
4. [04-safety-and-ops.md](04-safety-and-ops.md) — auth, token lifecycle, retries, limits, and safety gates
5. [05-framework-sdk-design.md](05-framework-sdk-design.md) — the framework-level design specification for actual SDK objects, return types, and lifecycle semantics
6. [06-instrument-identity-and-symbol-mapping.md](06-instrument-identity-and-symbol-mapping.md) — canonical instrument IDs, symbol normalization, and broker security-id mapping
7. [07-implementation-plan-based-on-spec.md](07-implementation-plan-based-on-spec.md) — executable implementation plan derived directly from the v3 specification
8. [08-api-decisions.md](08-api-decisions.md) — ratified API decisions register: answers every FDS object question before implementation
9. [09-multi-agent-tdd-execution-plan.md](09-multi-agent-tdd-execution-plan.md) — governing execution plan: clean-room, TDD, parallel multi-agent workstreams, feature parity inventory vs the legacy `src/` tree

## Scope

This set is intentionally narrow and scoped to the current v3 foundation. It is designed to support a clean-room build without requiring a full legacy refactor.
