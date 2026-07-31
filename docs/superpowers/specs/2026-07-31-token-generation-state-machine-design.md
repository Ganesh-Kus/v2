# Durable Token-Generation State Machine

**Date:** 2026-07-31  
**Status:** Implemented in the active `src/` broker plugins

## Problem

Dhan and Upstox can invalidate or reject access tokens while several gateway
instances, scheduler threads, or HTTP workers are active. A delayed 401 handler
must not mint a second replacement after another worker has already rotated the
shared token. Otherwise the newest token may be revoked, TOTP limits may be
triggered, and subsequent requests can enter an unnecessary cooldown.

## State

Each broker token file remains a small JSON document. New writes include:

```json
{
  "access_token": "...",
  "expires_at": 0,
  "expires_at_ms": 0,
  "generation": 42,
  "issued_at": 0,
  "source": "TOTP"
}
```

Upstox additionally preserves `refresh_token` when one exists. `generation` is
monotonic for replacements made from the current state and `issued_at` records
when the state was issued. They are observability and migration metadata; the
safety decision uses the exact access token that the broker rejected.

**Known boundary:** if a broker issues exactly the same access-token string for
two generations, the current HTTP callback carries no broker generation ID and
cannot distinguish those issuances. In that rare case a delayed 401 can still
request another conditional replacement. Closing that boundary requires the
broker to expose an issuance ID or the request layer to carry a persisted
state revision alongside the token; the current implementation does not claim
that stronger guarantee.

Older state files without `generation` or `issued_at` load as generation `0`
and issued-at `0.0`. No destructive migration is required: the next successful
write upgrades the envelope atomically.

## Lock and execution order

For every normal token probe, scheduler tick, or 401/403 recovery:

1. Capture local observations.
2. Acquire the path-keyed in-process lock.
3. Acquire the sibling cross-process lock file.
4. Re-read the durable token state while holding both locks.
5. For rejected-token recovery, compare `rejected_token` with the current
   durable access token:
   - different usable token: reuse it and do not mint;
   - same token or no usable token: invalidate the rejected access token and
     perform one replacement path.
6. Persist replacement state with same-directory atomic replacement.
7. Broadcast the new token after persistence.

The HTTP transport captures the exact token used for the failed request and
passes it to the connection callback. The callback calls
`ensure_token(rejected_token=...)`, not an unconditional force refresh.
There is still only one HTTP retry after a 401/403. Both statuses remain
intentional auth-recovery triggers for compatibility with the broker adapters;
callers should treat repeated 403s as a possible permission/WAF problem rather
than assuming every 403 means token expiry.

The scheduler is deliberately non-forcing. It calls `ensure_token()` as an
observer/proactive probe; the durable token manager is the only component that
may mint. Multiple schedulers are therefore serialized by the shared state
lock and reuse a token already written by another owner.

## Failure policy

- A confirmed broker TOTP rate-limit response remains persisted as a cooldown
  and fails closed.
- Local setup errors, malformed responses, ordinary transport failures, and
  token persistence failures release their reservation because no confirmed
  broker rate limit was established.
- Upstox refresh-token state is retained across failed access-token refreshes.
- Access tokens and credentials are never logged by this lifecycle.

## Broker-specific constraints

Dhan's official documentation describes 24-hour access tokens and a
`POST /v2/RenewToken` path for renewing an active web-generated token. The
current automated path retains TOTP generation behavior; renewal can be added
as a broker-specific source without changing the state machine.

Upstox's official OAuth documentation describes standard access tokens that
expire daily around 3:30 AM IST and single-use authorization-code exchange.
The implementation therefore treats refresh-token data as optional and keeps
TOTP/authorization-code acquisition separate from generic token reuse. A
long-lived Upstox analytics token is read-only and must not be used for order
operations.

Official references:

- Dhan authentication: <https://dhanhq.co/docs/v2/authentication/>
- Dhan token validity: <https://dhan.co/support/platforms/dhanhq-api/what-is-the-maximum-validity-of-an-api-access-token-in-dhan-apis/>
- Upstox authentication: <https://upstox.com/developer/api-documentation/authentication/>
- Upstox token exchange: <https://upstox.com/developer/api-documentation/get-token/>

## Verification contract

The regression suite covers:

- exact rejected-token propagation through transport and both connections;
- stale 401 reuse without a second TOTP call;
- current-token replacement and generation increment;
- legacy state loading;
- atomic cooldown reservation/release behavior;
- concurrent force-refresh single-flight behavior;
- scheduler lifecycle and non-forcing behavior.

Live credentials are not used by these regressions. Live token generation and
mutating broker calls remain operational prerequisites, not test setup. The
threaded tests exercise the shared in-process path; cross-process correctness
is provided by the sibling advisory lock and atomic replacement, but requires
an environment-specific subprocess test when Windows/POSIX lock behavior is
certified in CI.
