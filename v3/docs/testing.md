# Testing strategy for v3

## 1. Test philosophy

v3 should use a strict test pyramid:
- unit tests for domain logic
- contract tests for public APIs
- integration tests for provider adapters
- regression tests for failures and safety rules

## 2. Test layers

### 2.1 Unit tests
Goals:
- validate value objects and domain behavior
- verify service logic independent of broker
- ensure validation and normalization

### 2.2 Contract tests
Goals:
- guarantee that all adapters match the same public SDK contract
- verify return types, semantics, and lifecycle behavior

Example contract checks:
- quote() returns Quote
- history() returns HistoricalSeries
- option_chain() returns OptionChain
- place_order() returns OrderReceipt

### 2.3 Integration tests
Goals:
- verify adapter translation against real broker responses or deterministic fixtures
- ensure auth, retry, and rate-limit handling works

### 2.4 Regression tests
Goals:
- cover previously discovered faults
- protect safety-critical flows
- keep zero-parity and token-refresh recovery resilient

## 3. Required test categories

### 3.1 Domain tests
- instrument validation
- quote normalization
- price/quantity conversion
- historical series slicing
- option chain expiry mapping

### 3.2 Service tests
- market service returns typed objects
- trade service validates order prechecks
- portfolio service aggregates positions correctly
- scanner service ranks and filters results

### 3.3 Safety tests
- live orders disabled by default
- kill switch blocks trades
- token refresh retries only when appropriate
- write requests are idempotent when correlation id matches

### 3.4 Broker adapter tests
- Dhan adapter returns canonical domain objects
- Upstox adapter returns canonical domain objects
- Paper adapter behaves deterministically
- Replay adapter returns same objects in historical mode

## 4. TDD workflow

For each feature:
1. write failing test for public contract
2. implement minimal domain or service behavior
3. run targeted tests
4. refactor only after correctness is proven
5. add provider mapping tests and integration checks

## 5. Regression policy

Any bug discovered in production or validation should result in:
- a failing test reproducing the issue
- a small fix to the root cause
- a regression suite update

## 6. CI gates

CI should fail if:
- contract tests fail
- provider adapters do not satisfy shared contract suite
- auth or token lifecycle tests fail
- safety gating tests fail
- runtime startup fails under configuration validation

## 7. Quality bar

The v3 implementation should not be accepted without:
- contract coverage for public SDK
- provider parity tests for Dhan and Upstox
- live-order safety tests
- auth + token refresh regression tests
- replay parity tests

## 8. Definition of done

A feature is done when:
- behavior is tested
- adapter contract is verified
- public object semantics are stable
- no raw provider payloads leak into strategy code
- safety checks are proven
