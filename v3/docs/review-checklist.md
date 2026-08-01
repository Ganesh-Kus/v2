# Review checklist

**Status (2026-08-01):** Implementation items marked `[x]` are supported by the
v3 feature-parity matrix, contract/parity tests, and green static gates. Items
that require deployment, operational sign-off, or release artifacts remain open.

## 1. Architecture review

- [x] Public SDK is domain-first, not provider-first
- [x] Broker adapters are thin and replaceable
- [x] Services depend on contracts, not raw broker payloads
- [x] Providers are hidden behind capability-based interfaces
- [x] Runtime composes dependencies explicitly

## 2. Domain model review

- [x] Instrument hierarchy is clear and stable
- [x] Quote/Depth/History/OptionChain objects are canonical
- [x] Order lifecycle objects are typed and consistent
- [x] Portfolio and position snapshots are explicit
- [x] No raw dicts leak into core public methods

## 3. Safety review

- [x] Live orders are disabled by default
- [x] Kill switch exists and is enforced
- [x] Retry policy distinguishes safe vs unsafe requests
- [x] Idempotency is enforced for order placement
- [x] Auth and token refresh failures are treated as handled failure states

## 4. Operational review

- [x] Rate limiting is explicit and enforced
- [x] Retry/backoff is predictable and tested
- [x] Metrics/logging are available for auth, rate limit, and retries
- [x] Health checks cover connection + auth + stream readiness
- [x] Startup does not silently continue on critical failures

## 5. Test review

- [x] Contract tests exist for public SDK
- [x] Dhan and Upstox conform to same contract
- [x] Paper and replay modes share the same public API
- [x] Regression tests cover discovered failures
- [x] TDD was used for new behavior

## 6. Documentation review

- [x] Object model is documented
- [x] Lifecycle and ownership rules are written down
- [x] Capability differences are documented per provider
- [x] Provider-specific exceptions are clearly marked
- [x] SDK examples exist for strategy and scanner usage (`examples/quickstart.py`)

## 7. Release readiness

- [x] Feature gating is documented
- [x] Fallback and fail-safe behavior is validated by contract tests
- [ ] Logs are human-readable and actionable in an operational deployment (requires staging/runtime validation)
- [x] Production approval requires explicit opt-in in runtime configuration
- [ ] Rollback path is documented and deployment-verified (requires deployment owner)

## 8. Final go/no-go

Go only when all critical items pass and the SDK contract is stable across at
least Dhan, Upstox, and Paper modes. This checklist is not a substitute for
staging/deployment approval; the remaining release items must be completed by
the deployment owner before production use.
