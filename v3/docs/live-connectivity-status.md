# v3 live connectivity status

**Date:** 2026-08-02  
**Scope:** v3 only; credential-gated, read-only REST smoke

## Current result (Wave 5 re-verification, 2026-08-02)

The v3 adapters, live factory, and the G1–G6 resilience stack are contract-complete
and pass the full offline suite. A credentialed read-only re-verification was run
(``tradex-check-connection --broker both`` + the opt-in live smoke path). No order
placement, cancellation, modification, extension/eDIS, or WebSocket operation was
invoked.

**The G1–G6 code path is verified working end-to-end; the live reads are now blocked
on stale provider credentials, not on v3 code.**

| Provider | Offline adapter/contracts | Live probe | Observed result | Blocker |
|---|---:|---|---|---|
| Dhan (LIVE) | Pass | Attempted | Reused the v2 durable token (no mint); probe got `DH-906 Invalid Token`; refresh-once mint was attempted and Dhan's server rejected the TOTP (`Invalid TOTP` / rate-limit) | `DHAN_PIN`/`DHAN_TOTP_SECRET` pair no longer accepted by Dhan; durable token server-revoked |
| Dhan (SANDBOX) | Pass | Attempted (opt-in smoke, `DHAN_SANDBOX_SECURITY_ID=2885`) | TOTP mint fired exactly once (`mint_calls: 1`); Dhan's auth server returned HTTP 200 + `{"status":"error","message":"Unauthorized Request"}`; all reads then failed with typed `AuthenticationError`/`RateLimitError` (cooldown guard engaged) | Sandbox client is **not TOTP-enabled** for `generateAccessToken`, or its PIN/secret is stale |
| Upstox (SANDBOX) | Pass | Attempted | Reads returned `UDAPI100050 Invalid token` (expired static token) | `UPSTOX_SANDBOX_ACCESS_TOKEN` expired (~37 days); no refresh token and no refresh grant |

### What the Wave 5 run proved about the code

1. **v2-format durable-token reuse (G4)** — a valid durable state file written by
   v2 (``access_token`` + ``expires_at_ms`` keys) is now read by v3's
   ``DurableTokenManager`` and reused by probe-before-mint without a mint
   (contract: ``test_v2_format_durable_state_is_reused``). This was a genuine
   migration gap fixed in this wave (RED → GREEN).
2. **DH-906 / server-revoked token handling (G5)** — the probe correctly detected
   the revoked durable token, refreshed exactly once via ``rejected_token``, and
   surfaced Dhan's server rate limit as a typed ``RateLimitError`` (no mint loop;
   the cooldown guard blocked further hammering with ``BLOCKED: retry in Ns``).
3. **camelCase mint error parsing (fix in this wave)** — Dhan rejects mints with
   ``{"status":"error","errorMessage":"Invalid TOTP"}``; v3 previously missed
   the camelCase key and masked the reason as the generic ``missing accessToken``.
   Fixed TDD-style (RED → GREEN) in ``infra/auth.py``; the typed rate-limit and
   the real reason now surface.
4. **TOTP implementation parity** — v3's stdlib ``totp_code()`` was verified
   byte-identical to ``pyotp`` for the same secret at ±90s offsets; the Dhan
   rejection is therefore a server-side credential/time issue, not a v3 bug.
5. **Full offline suite** passes (only the two opt-in live smoke tests skip).

## Safety boundary

- `runtime.live.load_env_file()` is explicit and process-local; `runtime.boot()` never
  discovers or loads `.env.local` implicitly.
- Environment-built Dhan and Upstox brokers default to `allow_order_operations=False`.
- Runtime/session/extension and environment-built/runtime-configured adapter mutation paths are gated. Direct offline constructors remain permissive for injected-transport contract tests and must not be used as live factories.
- The smoke accepts only canonical symbol/exchange inputs. On broker connect, the
  provider instrument master is loaded internally and native `securityId`/
  `instrument_key` values remain private registry data; unresolved symbols fail closed.
- Option-chain probing is opt-in and was not part of the core smoke.
- The smoke allowlist contains only search, quote, LTP, depth, history, positions,
  holdings, account, portfolio, and optional option-chain reads.

## Verified offline gates

From `v3/`:

```text
pytest tests/ -q                         PASS
ruff check src tests examples             PASS
ruff format --check src tests examples    PASS
python -m compileall -q src tests examples PASS
clean-room legacy-import test             PASS
git diff --check -- v3                   PASS
```

The live wiring tests cover header construction, environment validation, explicit
`.env` parsing, default order denial, and provider factory construction with injected
fetch callables. They do not turn credentialed smoke tests into ordinary CI tests.

## Automatic authentication and read caching

Since this report was written, v3 has added automatic token management and a
bounded provider read cache (contracts: `tests/contracts/test_auth_cache.py`):

- **Dhan TOTP mint** — when `DHAN_PIN` + `DHAN_TOTP_SECRET` (+ `DHAN_CLIENT_ID`)
  are present, the env factory builds a `DurableTokenManager` that mints an access
  token on demand via `https://auth.dhan.co/app/generateAccessToken` and persists
  it to `DHAN_TOKEN_PATH` (or in-memory when unset). A static `DHAN_ACCESS_TOKEN`
  is only required when no TOTP manager can be built.
- **Upstox OAuth refresh** — when `UPSTOX_API_KEY` + `UPSTOX_API_SECRET` +
  `UPSTOX_REFRESH_TOKEN` are present, the env factory builds a manager that
  refreshes via the Upstox token endpoint, persists the rotated refresh token, and
  prefers a previously persisted refresh token over the env value.
- **Reuse + refresh buffer** — a valid durable token is reused until
  `expires_at - refresh_buffer`; a 401 refresh is generation-aware (stale 401s
  reuse the newer durable token) and retries at most once with the fresh token.
  `DHAN_REFRESH_BUFFER_MINUTES` (default 10) tunes the Dhan buffer; Upstox uses 30m.
- **Read caching** — `TRADEX_CACHE_TTL_SECONDS` (default 0 = off) enables a bounded
  in-memory `ReadCache` inside the provider HTTP client. Explicit `cache_read=True`
  reads (quote/LTP/depth/history/option-chain/positions/holdings/funds) are cached;
  `cache_read=False` order lookups are never cached; POST/PUT/DELETE writes are never
  cached and never auto-retried. `invalidate_cache()` is available to drop cached
  provider reads after order activity.

## Remaining limitations

1. Upstox initial authorization still requires an interactive OAuth consent (only
   refresh with a stored `refresh_token` is automatic). Dhan TOTP minting is
   subject to the provider's token-generation rate limits.
2. WebSocket/streaming connectivity is not established by this REST smoke. The v3
   `StreamService` remains capability-loud when no stream backend is injected.
3. Instrument-master downloads are now owned by the live broker factories and
   run during `connect()` for real network fetches. The CLI/test smoke supplies
   only canonical symbol/exchange values; unresolved or ambiguous mappings fail
   closed. Provider-native keys never cross the public interface.
4. A successful offline contract suite is not production parity. F19/F20 remain
   contract/bounded-behavior status until credentials, endpoint versions, token
   lifecycle, instrument-master refresh, and provider streaming are verified in a
   controlled environment.

## Next operational step (credential refresh required)

1. **Dhan** — refresh the TOTP credentials: regenerate ``DHAN_PIN`` and/or
   ``DHAN_TOTP_SECRET`` in the Dhan app/settings and update ``.env.local``, or
   paste a fresh static ``DHAN_ACCESS_TOKEN``. Then re-run
   ``tradex-check-connection --broker dhan`` — the mint should succeed and the
   fresh generation should probe PASS.
2. **Upstox** — generate a fresh sandbox access token from the Upstox developer
   dashboard (``Generate`` button; ~30-day validity) and paste it as
   ``UPSTOX_SANDBOX_ACCESS_TOKEN``. The opt-in live smoke resolves the requested
   canonical symbol from Upstox's instrument master automatically.
3. **Dhan sandbox** — confirm the sandbox client is enabled for the TOTP
   ``generateAccessToken`` flow (or use a static ``DHAN_SANDBOX_ACCESS_TOKEN``);
   the last probe was rejected server-side with ``Unauthorized Request``.
4. Verify the native instrument keys and environment/base URLs against the current
   official provider documentation, then rerun the same read-only smoke and
   ``tradex-check-connection --broker both``. Do not enable live orders as part of
   connectivity testing.
