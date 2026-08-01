# v3 documentation index

This folder contains the implementation-focused specification set for the v3 rewrite.

## Documents

### Planning / architecture docs
1. [architecture.md](architecture.md) — layered architecture and dependency rules
2. [components.md](components.md) — major component responsibilities
3. [flows.md](flows.md) — boot, market, trade, replay, and safety flows
4. [patterns.md](patterns.md) — design patterns and implementation principles
5. [phase-plan.md](phase-plan.md) — phased execution plan for the rewrite
6. [testing.md](testing.md) — test strategy and quality gates
7. [review-checklist.md](review-checklist.md) — implementation review checklist

### Spec docs
8. [spec/README.md](spec/README.md) — v3 implementation-first spec set
9. [spec/01-sdk-spec.md](spec/01-sdk-spec.md) — public SDK contract and domain objects
10. [spec/02-broker-capabilities.md](spec/02-broker-capabilities.md) — provider capability and adapter boundary
11. [spec/03-runtime-and-lifecycle.md](spec/03-runtime-and-lifecycle.md) — runtime lifecycle and startup/shutdown semantics
12. [spec/04-safety-and-ops.md](spec/04-safety-and-ops.md) — auth, rate limits, retry, kill switch, health
13. [spec/05-framework-sdk-design.md](spec/05-framework-sdk-design.md) — public framework API design, object model, return types, ownership, and lifecycle rules
14. [spec/06-instrument-identity-and-symbol-mapping.md](spec/06-instrument-identity-and-symbol-mapping.md) — canonical instrument IDs, symbol normalization, and broker security-id mapping
15. [spec/07-implementation-plan-based-on-spec.md](spec/07-implementation-plan-based-on-spec.md) — executable implementation plan derived directly from the verified v3 spec set

## Implementation note

This is intentionally scoped to the current task: build the clean v3 foundation rather than refactor the legacy code in place.

The source material for this spec was derived from the existing broker and runtime patterns already present in the repository, but the contract here is intentionally cleaner, simpler, and aligned to the v3 rewrite.
