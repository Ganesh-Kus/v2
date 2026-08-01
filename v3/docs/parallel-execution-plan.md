# Parallel execution plan for v3

## Objective

Implement the v3 foundation in parallel workstreams and keep the work TDD-first, contract-driven, and provider-agnostic.

## Workstreams

### Workstream A — SDK contract and domain model
**Owner:** domain + contract lead
**Goal:** freeze the public object model and service contracts.
**Outputs:**
- canonical domain objects
- service interfaces and return types
- contract tests for public SDK behavior
**Key files:**
- src/domain/
- tests/unit/domain/
- tests/contracts/

### Workstream B — Broker capability and adapter boundary
**Owner:** broker adapter lead
**Goal:** make capability checks explicit and provider-boundary-safe.
**Outputs:**
- adapter protocol validation
- capability registry / feature matrix
- provider translation tests
**Key files:**
- src/plugins/brokers/common/capabilities.py
- src/domain/ports/broker_adapter.py
- tests/unit/plugins/

### Workstream C — Runtime lifecycle and safety
**Owner:** runtime safety lead
**Goal:** ensure startup, shutdown, live-order gating, token refresh, and retry semantics are deterministic.
**Outputs:**
- runtime lifecycle tests
- order safety gate tests
- auth/retry/rate-limit behavior tests
**Key files:**
- src/runtime/
- src/plugins/brokers/common/token_lifecycle.py
- tests/unit/plugins/brokers/

### Workstream D — Integration and parity harness
**Owner:** parity / CI lead
**Goal:** verify that Dhan / Upstox / Paper behave under the same contract surface.
**Outputs:**
- adapter harness tests
- parity smoke checks
- CI gate definitions
**Key files:**
- tests/integration/
- tests/parity/
- tests/determinism/

## Execution cadence

1. Freeze contract tests first.
2. Run targeted contract suites in parallel by workstream.
3. Implement only the minimal production code needed to satisfy the failing test.
4. Promote only after each stream passes its focused suite.
5. Merge to a shared compatibility branch only when all workstreams remain green.

## Parallel coordination rules

- each workstream owns its own failing tests first
- shared interfaces must be treated as frozen once agreed
- no direct broker payload leakage into domain/service code
- any cross-stream dependency is resolved through the domain contract, not by ad hoc API drift
- no code is merged without a test proving the behavior

## First execution batch

The initial execution batch should cover the contract/safety baseline that already exists in the repo:
- BrokerAdapter protocol conformance
- BrokerCapabilities freezing and defaults
- live order gate behavior
- token lifecycle behavior

## Success gate

The v3 foundation is ready to move to implementation when all of the following are green:
- contract tests pass
- capability tests pass
- live-order safety tests pass
- token refresh lifecycle tests pass
- no cross-layer broker leaks remain in the public API
