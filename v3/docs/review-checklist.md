# Review checklist

## 1. Architecture review

- [ ] Public SDK is domain-first, not provider-first
- [ ] Broker adapters are thin and replaceable
- [ ] Services depend on contracts, not raw broker payloads
- [ ] Providers are hidden behind capability-based interfaces
- [ ] Runtime composes dependencies explicitly

## 2. Domain model review

- [ ] Instrument hierarchy is clear and stable
- [ ] Quote/Depth/History/OptionChain objects are canonical
- [ ] Order lifecycle objects are typed and consistent
- [ ] Portfolio and position snapshots are explicit
- [ ] No raw dicts leak into core public methods

## 3. Safety review

- [ ] Live orders are disabled by default
- [ ] kill switch exists and is enforced
- [ ] retry policy distinguishes safe vs unsafe requests
- [ ] idempotency is enforced for order placement
- [ ] auth and token refresh failures are treated as handled failure states

## 4. Operational review

- [ ] rate limiting is explicit and enforced
- [ ] retry/backoff is predictable and tested
- [ ] metrics/logging are available for auth, rate limit, and retries
- [ ] health checks cover connection + auth + stream readiness
- [ ] startup does not silently continue on critical failures

## 5. Test review

- [ ] contract tests exist for public SDK
- [ ] Dhan and Upstox conform to same contract
- [ ] paper and replay modes share the same public API
- [ ] regression tests cover discovered failures
- [ ] TDD was used for new behavior

## 6. Documentation review

- [ ] object model is documented
- [ ] lifecycle and ownership rules are written down
- [ ] capability differences are documented per provider
- [ ] provider-specific exceptions are clearly marked
- [ ] SDK examples exist for strategy and scanner usage

## 7. Release readiness

- [ ] feature gating is documented
- [ ] fallback and fail-safe behavior is validated
- [ ] logs are human-readable and actionable
- [ ] production approval requires explicit opt-in
- [ ] rollback path is documented

## 8. Final go/no-go

Go only when all critical items pass and the SDK contract is stable across at least Dhan, Upstox, and Paper modes.
