# v3 Live Broker Resilience — Analysis & Remediation Plan

**Author:** Freebuff engineering agent (Buffy)
**Date:** 2026-08-02
**Scope:** `v3/` only. Compares v3's live provider path against the proven v2 implementation in `/src` and against the real Dhan/Upstox LIVE APIs. All findings below were verified empirically in this session (read-only probes; credentials never logged).

---

## 1. Executive summary

| Provider | Live auth | Live reads | Verdict |
|---|---|---|---|
| **Upstox** | ✅ Static token (curl_cffi, Cloudflare bypass) | ✅ 9/9 operations, real data (RELIANCE ltp 1307.8, 5 candles, funds margin) | **Working** after two LIVE parity fixes |
| **Dhan** | ⚠️ TOTP mint rejected with "Invalid TOTP"; typed `RateLimitError` surfaces correctly | ⚠️ 429 "Too many requests" on reads with the valid durable token; DH-906 on funds | **Blocked by Dhan-side limits + credential state** — v3 code path proven, provider side not clean |

**Key finding:** v3 already contains the full resilience primitives (multi-bucket rate limiter, circuit breaker, retry, read cache, generation-aware token manager) — but they are **not wired to provider-specific rate tables, categories, or 429-cooldown feedback**. The v2 implementation in `/src` is wired end-to-end and is why v2's `check_connection` keeps working while the equivalent v3 live path trips Dhan's rate limiter.

---

## 2. Methodology

- Read-only live probes through the real v3 adapters (`build_dhan_from_env`, `build_upstox_from_env`) and raw `curl_cffi` HTTP against `api.dhan.co` / `api.upstox.com`.
- Compared v3 internals (`infra/provider_client.py`, `infra/rate_limit.py`, `infra/retry.py`, `infra/circuit_breaker.py`, `infra/transport.py`, `infra/token_lifecycle.py`, `infra/auth.py`) against v2 (`src/plugins/brokers/common/{rate_limit,transport,retry,totp_cooldown}.py`, `src/plugins/brokers/dhan/{auth,connection}.py`, `src/tradex/check_connection.py`).
- Sanitized all output: operation names, result types, exception class names, JWT `iat/exp` — never token values or response bodies.

---

## 3. Live verification results (2026-08-02)

### 3.1 Upstox — PASS (LIVE)

- Token: freshly minted via the working v2 TOTP flow; JWT `iat 2026-08-02T09:51Z`, `exp 2026-08-02T22:00Z` (10h validity at test time).
- Through the real v3 `UpstoxBroker`:

| Operation | Result |
|---|---|
| search | OK (1) |
| quote | OK — **ltp 1307.8** (was 0 pre-fix) |
| ltp | OK — 1307.8 |
| depth | OK — 5 bids / 5 asks (was empty pre-fix) |
| history | OK — 5 candles |
| positions / holdings | OK — 0 rows |
| account | OK — balance −708.0 (real margin; was 0 pre-fix) |
| portfolio | OK |

**Fixes already landed (TDD, contract-first):**
- `_market_row()` fallback for symbol-keyed quote responses (`NSE_EQ:RELIANCE` vs registered ISIN key).
- `get_account()` reads LIVE `available_to_trade.total` / `cash_available_to_trade` with legacy `equity.available_margin` fallback.

**Caveats (provider-imposed):**
- Upstox has **no refresh-token grant** (token endpoint rejects `grant_type=refresh_token` with `UDAPI1016`). Static dashboard tokens (~30-day validity) are the only auth path; the sandbox token in `.env.local` expired 2026-06-26.
- `api.upstox.com` Cloudflare-blocks stdlib urllib (error 1010) — v3's `resolve_fetch` correctly prefers `curl_cffi` (optional dep).

### 3.2 Dhan — BLOCKED (LIVE), root cause is not v3 code

Three probes, three distinct Dhan-side signals:

1. **TOTP mint → "Invalid TOTP"** on the LIVE account (client 1106251237), then the 2-minute gate. **v3's TOTP math is provably correct** — verified byte-identical to `pyotp` for the same secret and window (`729850` / `970261`). The mint request shape (`dhanClientId`+`pin`+`totp`, form-encoded, same URL) matches v2 exactly. v2 minted a **valid token 5h earlier** with the same credentials (durable state, exp 2026-08-03T06:32Z). Conclusion: credential-side rejection (secret/PIN state or account-side cooldown), not a v3 defect.
2. **Reads with the valid durable token → HTTP 429 "Too many requests"** (per-security-id code `805`). Cause: the probe fired 9 rapid sequential requests; v3's limiter is a single generic bucket (5 rps, no min-interval, 60s cooldown, no server-429 feedback) and does not enforce Dhan's per-bucket spacing (quotes: **1 rps / 1000 ms min-interval / 130 s cooldown**).
3. **funds/positions/holdings → HTTP 400 DH-906** with the durable token. v2's `authenticate()` treats DH-906/401 as a *token-rejection signal* and refreshes once; v3's `require_success()` maps 400 → `BrokerUnavailableError` with no refresh trigger.

**Sandbox (known, unchanged):** sandbox rejects freshly minted tokens on reads (stale sandbox credentials since ~Jul 31).

---

## 4. Gap analysis — v3 vs v2 (`/src`)

| # | Capability | v2 (`/src`) | v3 (current) | Severity |
|---|---|---|---|---|
| G1 | Provider rate-limit tables + per-endpoint buckets | `DHAN_RATE_LIMITS` / `UPSTOX_RATE_LIMITS` tables (quotes 1 rps, historical 5 rps, orders 10 rps; min-interval 100–1000 ms; cooldown 130 s Dhan / 60 s Upstox; rolling windows 250/min, 7000/day for Dhan orders) | Primitives exist (`MultiBucketRateLimiter`, `RateLimitConfig`) but **`from_fetch` never passes `rate_config`** and requests never pass `category` → single generic "default" bucket (5 rps / 0 min-interval / 60 s) | **Critical** |
| G2 | Server-429 → cooldown feedback | `HttpTransport` on 429 calls `limiter.trigger_cooldown(bucket)` + halves rate, then surfaces the typed `RateLimitError` | `_send_with_limits` triggers cooldown **only on local acquire failure**; a real server 429 flows through unchanged (retry only helps safe GETs; Dhan quote is a POST → immediate `RateLimitError`) | **Critical** |
| G3 | Durable cross-process TOTP cooldown | `TotpCooldownGuard`: persists `last_attempt_at`/`last_success_at` to `runtime/{broker}-totp-cooldown.json` under process+file locks; raises `TotpRateLimitError` with `remaining_seconds`; no polling | Mint raises typed `RateLimitError` but **no durable cooldown state, no remaining-seconds, no cross-process guard** → repeated mints can hammer the provider | **High** |
| G4 | Probe-before-mint + default durable token path | `DhanTokenManager.ensure_token()` reuses valid store/env token; mints only when missing/expired/rejected; default path `runtime/dhan-token-state.json` | `DurableTokenManager` **does** reuse valid durable tokens (and has the trust-until-rejected clamp), but `build_dhan_from_env` uses `DHAN_TOKEN_PATH or None` → **in-memory unless env sets a path** | **High** |
| G5 | Auth verification probe + DH-906 handling | `authenticate()` calls `get_funds()`; on 401/400/DH-901/DH-906/Invalid-Token → `ensure_token(rejected_token=...)` + retry once | No funds-probe verification; `require_success` maps 400 → `BrokerUnavailableError`; `on_auth_failure` fires only on 401/403 | **High** |
| G6 | CLI diagnostics UX | `tradex.check_connection --broker dhan` prints `BLOCKED: TOTP cooldown — retry in Ns` | No v3 equivalent; only `examples/live_readonly_smoke.py` | Medium |
| G7 | HTTP transport | `RequestsClient` (connection pooling) + `UrllibClient` fallback, circuit breaker, retry, write-safety (`is_write`) | `HttpTransport` + `fetch` abstraction (urllib / curl_cffi), circuit breaker, retry with safe-method classification — **already equivalent** | — |

**Note on retry safety:** v3's retry already classifies writes correctly (only GET/HEAD/OPTIONS auto-retry) and never caches or auto-retries order writes — matches v2.

---

## 5. Credential state (sanitized)

| Credential | Status |
|---|---|
| Upstox sandbox token (`.env.local`) | **Expired** 2026-06-26 — needs dashboard regeneration |
| Upstox LIVE token (`.env.local`) | **Expired** 2026-06-24 |
| Upstox LIVE token (fresh TOTP mint, `/tmp`) | Valid to 2026-08-02T22:00Z |
| Dhan durable LIVE token (`runtime/dhan-token-state.json`) | Valid to 2026-08-03T06:32Z (client 1106251237) |
| Dhan TOTP/PIN | Mint rejected "Invalid TOTP" at last probe — re-verify against account |

---

## 6. Remediation plan for v3

All work is **TDD contract-first**, confined to `v3/`, no external imports. Waves can run in parallel once G1/G2 primitives land.

### Wave 1 — Wire the existing rate limiter (G1 + G2) — ✅ DONE 2026-08-02
1. **Contract tests first:** `tests/contracts/test_provider_rate_limits.py` — 13 tests (tables preserved, min-interval/cooldown applied, `bucket_for_path` classification for Dhan/Upstox endpoints, server-429 cooldown feedback scoped per bucket, client category wiring through `from_fetch`). RED before implementation, GREEN after.
2. **Implemented:**
   - `infra/rate_limit.py`: `DHAN_RATE_LIMITS` / `UPSTOX_RATE_LIMITS` / `PAPER_RATE_LIMITS` (values mirrored from v2), `table_for_provider()`, `limiter_from_table()`, `limiter_for_provider()`, `bucket_for_path()` classifier, `extra_windows` rolling-window support in `MultiBucketRateLimiter`.
   - `infra/provider_client.py`: `ProviderHttpClient` accepts an injected `rate_limiter` (falls back to `rate_config`); `_send_with_limits` defaults `category` to `bucket_for_path(url, method)` and triggers bucket cooldown on a **real server 429**.
   - `brokers/dhan_client.py` + `brokers/upstox_client.py`: `from_fetch` wires `limiter_for_provider("dhan"/"upstox")` unless the caller injects `rate_limiter`; `_request` passes `category=bucket_for_path(url, method)`.
   - Symbols exported from `infra/__init__.py`.
3. **Review finding applied (v2-faithful):** a **local** limiter refusal (min-interval / exhausted bucket / cooldown) now fails fast WITHOUT calling `trigger_cooldown` — only a real server 429 feeds back into the bucket. This avoids self-inflicted 130 s quote-bucket outages (v2 never cooldowns on local refusals). Tests re-verified green after the change.
4. **Tracked scope decisions (documented, not omissions):** (a) v2's `reduce_rate(0.5)` rate-halving on 429 is NOT ported — server-429 cooldown alone is considered sufficient for Wave 1; (b) `MultiBucketRateLimiter._resolve` creates a default-config bucket for unknown categories instead of raising (v2 raises `ValueError`) — keep an eye out for silent category typos; (c) rate tables mirrored from v2 should be re-checked against current provider docs (residual risk §7).
5. **Gate (all green):** 13/13 new tests, related provider-client files 65/65, full v3 suite passes, ruff/format/compile/`git diff --check` clean.

### Wave 2 — Durable TOTP cooldown + probe-before-mint defaults (G3 + G4) — ✅ DONE 2026-08-02
1. **Contract tests first:** `tests/contracts/test_totp_cooldown.py` — 21 tests (typed `TotpRateLimitError` with `remaining_seconds`; blocking / window-elapse / release / rate-limited / success-window semantics; cross-instance durability; legacy `rate_limited_at` migration; manager+guard wiring incl. the D-22 invariant that a **definitive 401 cannot mint inside the cooldown window**; factory default durable paths + env override + live-wiring mint block). RED before implementation, GREEN after.
2. **Implemented:**
   - `infra/paths.py` (new): `default_runtime_dir()` (``v3/runtime``), `default_token_state_path(broker)`, `default_totp_cooldown_path(broker)`.
   - `infra/totp_cooldown.py` (new): `TotpRateLimitError(RateLimitError)` carrying `remaining_seconds`; `TotpCooldownGuard` (persisted `last_attempt_at`/`last_success_at` + legacy `rate_limited_at`, in-process RLock + cross-process `fcntl` lock, atomic same-dir writes); `BROKER_COOLDOWN_SECONDS` = Dhan 120 s / Upstox 600 s.
   - `infra/token_lifecycle.py`: `DurableTokenManager` gains `cooldown: TotpCooldownGuard | None`; every mint goes through `acquire_attempt()` (raise when blocked), records rate-limit on `RateLimitError`, releases on other exceptions, records success on success. **Valid-token reuse never touches the guard** (probe-before-mint).
   - `runtime/live.py`: `_dhan_token_manager`/`_upstox_token_manager` now default the token path to `runtime/{broker}-token-state.json` when the env var is unset (G4) and wire `TotpCooldownGuard.for_broker(...)` (G3); `build_{dhan,upstox}_from_env`/`build_broker_from_env` accept an optional injected `cooldown` (test seam).
   - Symbols exported from `infra/__init__.py`.
3. **Review findings applied:**
   - **Credential-leak fix:** root `.gitignore` now covers `v3/runtime/*.{json,lock,log,sqlite*}` — before this, a live Dhan token persisted by default could be committed.
   - `for_broker()` no longer accepts a cooldown override (singleton keyed by broker; an override silently couples callers) — tests construct fresh guards for custom windows.
   - Removed the ported-but-unused `record_attempt()` method (no dead code).
4. **Hermeticity:** the two factory 401 tests in `test_auth_cache.py` now pin `*_TOKEN_PATH` to tmp and inject a zero-cooldown guard so mint+401-refresh can run back-to-back; the default-path wiring tests assert attributes only (no mint → no repo write).
5. **Gate (all green):** 21/21 new tests, auth-cache/token-lifecycle/live-wiring files 64/64 (2 smoke skips), full v3 suite passes, ruff/format/compile/`git diff --check` clean.

### Wave 3 — Auth-verification probe + DH-906 handling (G5) — ✅ DONE 2026-08-02
1. **Contract tests first:** `tests/contracts/test_auth_verification.py` — 29 tests (token-rejection marker classification, `require_success` DH-906/Invalid-Token → `AuthenticationError`, Dhan/Upstox `verify_connection` refresh-once for DH-906 and 401, no-mint on non-token 4xx/5xx, no-token-manager re-raise, cooldown-block propagation chained to the original rejection, wire-probe cache bypass, requires-connected, and the bounded-mint edge where every token is rejected). RED before implementation, GREEN after.
2. **Implemented:**
   - `brokers/provider_common.py`: `is_token_rejection_error(exc)` (v2-faithful markers; status matching uses the `failed with HTTP {status}` phrase, not bare digits, so numeric substrings cannot false-positive), `require_success` now raises `AuthenticationError` for any response body carrying a token-rejection marker (wins over order-rejection classification so a DH-906 on an order endpoint triggers refresh, not a permanent rejection), and `verify_auth_connection()` — the shared probe: funds read, one `ensure_token(rejected_token=...)` refresh on token rejection, one retry, refresh failures chained via `from exc`.
   - `brokers/dhan.py` + `brokers/upstox.py`: `from_fetch` now retains the `token_manager`; new `verify_connection()` drops the read cache (wire probe), pre-materializes a token via `ensure_token()` (mirrors v2 `authenticate()` so the rejection path passes the exact token used), then probes `get_account()`.
   - `brokers/dhan_client.py` + `brokers/upstox_client.py`: `invalidate_read_cache()`.
3. **Review findings applied:** (a) `require_success` marker check moved ahead of the order-op classification; (b) status matching tightened to `http 400/401/403` phrases; (c) the reviewer-proposed "2-mint" case turned out to be v2-non-faithful — a stale `rejected_token` correctly reuses the newer healed generation (Wave 2 gate), so the added test asserts the REAL contract: each probe's 401 heals exactly once and the flow terminates with exactly 2 mints for 2 probes, no loop.
4. **Design note:** `verify_connection()` returns `True` on success and raises typed `SDKError` subtypes on hard failure (consistent with the v3 error model; a diagnostics CLI catches them). The read-cache invalidation blast radius is documented (whole cache — acceptable for a rare verification call, and desirable post-reauth).
5. **Gate (all green):** 29/29 new tests, related broker/live/parity files 85/85, full v3 suite passes, ruff/format/compile/`git diff --check` clean.

### Wave 4 — CLI diagnostics (G6) — ✅ DONE 2026-08-02
1. **Contract tests first:** `tests/contracts/wsm/test_check_connection.py` — 13 tests (PASS/FAIL/BLOCKED output, exit codes 0/1/2, `--help`→0, durable token/cooldown path reporting, single-broker `upstox` section, `both` aggregation all-fail→1 and all-pass→0, env-file override loading, missing/malformed env-file not fatal, typed build-failure). RED before implementation, GREEN after.
2. **Implemented:**
   - `interface/check_connection.py` (new): mirrors v2's `tradex.check_connection` — `--broker {dhan,upstox,both}` + `--env-file` (default `.env.local`, loaded with override when present; malformed files print `env_file=(error …)` instead of a traceback). Per broker: `build_broker_from_env(allow_order_operations=False)` (read-only), prints `environment`/`token_path`/`cooldown_path` (durable defaults, never token values), `connect()` → `verify_connection()` (Wave 3 funds probe) → `get_account()` funds → `get_positions()` count → `PASS`. `TotpRateLimitError` → `BLOCKED: TOTP cooldown — retry in {N}s (do not poll; wait for broker window)`; other failures → `FAIL: {Type}: {exc}`. Exit 0 all-pass / 1 any-fail / 2 argparse errors (SystemExit caught, consistent with `run_cli`).
   - `interface/__init__.py`: deliberately does NOT re-export `check_connection` (binding that name shadows the submodule for `import … as` — documented).
   - `pyproject.toml`: `[project.scripts] tradex-check-connection = "tradex_v3.interface.check_connection:main"`.
3. **Review findings applied:** malformed-env-file `SDKError` is caught (clean report, no traceback); added the two missing coverage tests (single `--broker upstox`, `--broker both` all-pass). Broker not closed on the exception path is intentionally left v2-identical (v3 `close()` is a state flip; no threads held at the broker level).
4. **Gate (all green):** 13/13 new tests, interface tests 23/23, full v3 suite passes, ruff/format/compile/`git diff --check` clean. Sanity-run `PYTHONPATH=src python -m tradex_v3.interface.check_connection --broker dhan` with no credentials prints `FAIL: AuthenticationError: missing live credential: DHAN_CLIENT_ID`, exit 1, no traceback.

### Wave 5 — Live re-verification (after Wave 1–4) — ✅ DONE (code) / ⏳ blocked on credentials 2026-08-02

Ran the wired G1–G6 stack end-to-end with the existing credentials; the code path is
proven; the remaining blockers are provider-credential state (outside code control).

1. **Waited out the Dhan cooldown** (local guard + 2-minute server window verified
   clear), then ran `tradex-check-connection --broker both` and direct probes.
2. **Three genuine v3 defects found and fixed (TDD, RED → GREEN):**
   - **G4-compat:** v3's `DurableTokenManager._load()` only read the `token` key,
     so a valid v2 durable file (`access_token` + `expires_at_ms`) forced a mint
     instead of probe-before-mint reuse. Fixed + tested
     (`test_v2_format_durable_state_is_reused`, `test_v2_format_expires_at_ms_fallback`).
   - **Mint error parsing:** Dhan rejects mints with camelCase
     `{"status":"error","errorMessage":"Invalid TOTP"}`; v3 missed the
     camelCase key and masked the reason as the generic `missing accessToken`.
     Added `_extract_message()` reading all key spellings, plus typed rate-limit
     coverage (`test_dhan_totp_mint_camelcase_*`). Also verified v3's stdlib
     `totp_code()` is **byte-identical to pyotp** at ±90s — the live rejection is
     a credential-side signal, not a v3 math bug.
3. **Verified live (Dhan, LIVE env):** the valid v2 durable token is now reused
   (no mint) — the funds probe then correctly surfaced the token as
   **server-revoked** (`HTTP 400 DH-906 Invalid Token`), triggered the Wave 3
   refresh-once path, and Dhan's server rejected the refresh (`Invalid TOTP`,
   then rate-limit) — all surfaced as typed errors, no mint loop, cooldown guard
   engaged.
4. **Sandbox smoke (opt-in, run with documented RELIANCE keys):** the Dhan
   sandbox TOTP mint **fired exactly once** (`mint_calls: 1`) but Dhan's auth
   server returned HTTP 200 + `{"status": "error", "message": "Unauthorized
   Request"}` — the sandbox client is **not TOTP-enabled** for
   `generateAccessToken` (or its PIN/secret is stale), so all reads failed with
   typed errors (`AuthenticationError` on quote/history/positions/account/
   portfolio, `RateLimitError` on ltp/depth while the cooldown guard engaged).
   The smoke's `search` (local filter) passed. This is a credential/enablement
   issue, not a v3 code defect — the mint, typed-error surface, and cooldown
   guard all behaved exactly as designed.
5. **Upstox (SANDBOX):** reads return `UDAPI100050 Invalid token` — the sandbox
   token expired 2026-06-26 and there is no refresh grant.
6. **Remaining action (user credentials):** refresh `DHAN_PIN`/`DHAN_TOTP_SECRET`
   (and confirm the sandbox client is TOTP-enabled) and regenerate the Upstox
   sandbox token; then re-run the full read-only smoke with canonical symbol and
   exchange arguments. The broker loads each provider master internally.
7. `v3/docs/live-connectivity-status.md` updated with the final table.

**Gate:** full v3 suite passes (only the two opt-in live smoke tests skip);
ruff/format/compile/`git diff --check` clean after both fixes.

---

## 7. Residual risks

- **Credential-side state is outside code control:** Dhan's "Invalid TOTP" and Upstox's expired sandbox token require dashboard/account action; the plan can only make failures typed and recoverable, not mint valid credentials.
- **Provider API changes:** rate-limit tables and endpoint shapes should be re-verified against current provider docs before Wave 1 values are locked in.
- **Streaming/WebSocket** remains out of scope for these REST-focused waves (existing `StreamService` capability-loud behavior unchanged).

---

## 8. Out-of-scope for this plan

- Order placement/cancel/modify live testing (gate remains `allow_order_operations=False`).
- WebSocket streaming, eDIS, and extension endpoints live verification.
- Anything outside `v3/`.
