# Safety and Operations

## 1. Goal

Define the operational guarantees and protections that must exist in v3.

This section must reflect the actual protections already in the shared transport and token lifecycle layer, especially:
- src/plugins/brokers/common/transport.py
- src/plugins/brokers/common/token_lifecycle.py
- src/plugins/brokers/common/circuit_breaker.py
- src/plugins/brokers/common/rate_limit.py
- src/plugins/brokers/common/retry.py

## 2. Safety guarantees

### 2.1 Order safety
- live order placement disabled by default
- explicit runtime flag required for live execution
- order requests validated before submission
- idempotency enforced using correlation id

### 2.2 Token safety
- tokens are refreshed automatically when close to expiry or rejected
- refresh occurs under lock and cooldown rules
- refresh failures are surfaced as typed errors

### 2.3 Rate limiting
- local bucket limits are enforced for request bursts
- retries are limited and time-bounded
- 429 / throttling conditions are treated as operational events
- the shared HttpTransport applies local limiter acquisition before sending requests
- a 429 triggers a cooldown on the corresponding bucket and surfaces the typed ``RateLimitError``
- write endpoints are treated conservatively for retry safety

This is implemented via ``MultiBucketRateLimiter``, ``bucket_for_path()``, and the provider request pipeline. Atomic token/cooldown state replacement is crash-consistent on POSIX filesystems through file and directory fsync; other platforms retain atomic visibility but not the same directory-durability guarantee.

### 2.4 Retry safety
- only retry safe requests
- avoid retrying ambiguous state-changing calls without idempotency guard
- retries follow exponential backoff with jitter
- write operations are treated as non-retryable by default unless the client explicitly marks them safe
- 401/403 triggers a single re-auth pass with token refresh before giving up
- provider POST reads may explicitly opt into the same one-pass auth replay; POST order mutations remain one-shot even when reads are cached
- retryable HTTP statuses include 429, 500, 502, 503, 504 by default

This behavior is enforced by the standalone ``RetryableHttpClient`` and ``HttpTransport`` contracts. Provider adapters must explicitly mark only semantically read-only POST endpoints as ``safe_auth_retry``; cacheability is independent from retry safety. Provider adapters must still compose these primitives into their concrete live transports before production use.

### 2.5 Kill switch
- a runtime-level kill switch must disable new live order placement
- strategies and services should fail closed when emergency mode is active
- broker capability flags include supports_kill_switch and the gateway surfaces expose it through capability metadata
- this must be enforced at broker-feature checks rather than hidden inside strategy code

This matches the actual BrokerCapabilities model and the Dhan/Upstox implementation flags. The canonical ``runtime.boot()`` path now wires a default risk gate for configured kill-switch and max-order-notional limits, and rejects an explicitly injected broker whose type does not match configuration. Paper boot also uses one authoritative position projection cache and transactional fill rollback; direct compositions skip the engine projection only when the broker-owned cache is the same cache supplied to the engine. Live-provider risk/transport composition remains an explicit integration task.

## 3. Observability requirements

The runtime must expose:
- auth failures
- token refresh events
- rate-limit events
- retry attempts
- broker health summary
- order request outcomes
- token broadcast and scheduler health
- request metrics and rate-limit counters via BrokerMetrics / NoOpMetrics

The v3 repository provides health checks, metrics, message logging, token broadcast, and transport primitives as independently testable components. Full request-duration, auth-refresh, rate-limit, audit, and tracing emission is not yet wired through the canonical Dhan/Upstox runtime path and must not be treated as production-complete.

## 4. Operational mode requirements

- paper mode should be safe and deterministic
- replay mode should be deterministic and inspectable
- live mode should require explicit opt-in and operational monitoring

## 5. Acceptance criteria

- order safety checks are default-on in the canonical paper boot path
- token refresh and retry primitives are contract-tested; provider composition remains open
- configured paper kill switch and max-notional limits block order placement in runtime
- health/log/metric primitives exist; production root-cause coverage requires runtime wiring and load evidence
