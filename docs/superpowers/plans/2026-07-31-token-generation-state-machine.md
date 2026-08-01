# Durable Token-Generation State Machine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Prevent stale 401 handlers and duplicated schedulers from minting replacement tokens when another worker has already rotated the shared broker token.

**Architecture:** Carry the exact access token used by a failed HTTP request through the 401 callback. Under the existing per-token-path process lock and cross-process lock, compare that rejected token with the durable token-state generation. Reuse a newer stored token; mint only when the rejected token is still current. Persist explicit generation metadata atomically while retaining backward compatibility with existing token JSON.

**Tech Stack:** Python 3, standard-library `threading`, `fcntl`/`msvcrt`, `os.replace`, pytest, Ruff.

## Global Constraints

- Preserve all unrelated uncommitted cleanup/archive changes.
- Do not add a broker service, Redis, or a new runtime dependency.
- Keep Dhan and Upstox public gateways backward-compatible except for internal token lifecycle callback plumbing.
- Never print or log access tokens, refresh tokens, PINs, TOTP secrets, or client secrets.
- Confirmed broker rate limits remain fail-closed; ambiguous post-request failures must not trigger an immediate duplicate token request.
- Continue resolving relative runtime paths from the repository root and absolute overrides unchanged.

---

### Task 1: Define the generation-aware lifecycle contract

**Files:**
- Modify: `src/plugins/brokers/common/token_lifecycle.py`
- Test: `tests/unit/plugins/brokers/test_token_lifecycle.py`

**Interfaces:**
- Change the internal re-authentication callback contract from `Callable[[], bool]` to `Callable[[str], bool]` at the transport boundary; update all in-repository callbacks and test doubles directly.
- Keep `TokenLifecyclePort.ensure_token(force_refresh=...)` compatible for scheduler/test doubles; add `rejected_token: str | None = None` to the concrete managers.
- Define the invariant in the protocol documentation: a rejected-token refresh may mint only if the rejected token is the current durable generation.

- [x] **Step 1: Add failing lifecycle contract tests**

Add tests asserting that the lifecycle documentation/API accepts a rejected token and that existing scheduler doubles remain valid with a no-argument `ensure_token()` call.

- [x] **Step 2: Run the lifecycle tests**

Run:

```bash
PYTHONPATH=src pytest -q tests/unit/plugins/brokers/test_token_lifecycle.py
```

Expected: the new generation-aware contract test fails before implementation.

- [x] **Step 3: Implement the minimal protocol/documentation change**

Add the optional rejected-token concept without changing scheduler behavior.

- [x] **Step 4: Re-run lifecycle tests**

Expected: all lifecycle tests pass.

---

### Task 2: Pass the exact failed token through HTTP transport

**Files:**
- Modify: `src/plugins/brokers/common/transport.py`
- Modify: `src/plugins/brokers/dhan/connection.py`
- Modify: `src/plugins/brokers/upstox/connection.py`
- Test: `tests/unit/plugins/brokers/test_auto_reauth.py`
- Test: `tests/unit/plugins/brokers/test_http_transport.py`

**Interfaces:**
- `HttpTransport.__init__` exposes `on_auth_failure: Callable[[str], bool] | None`.
- `HttpTransport._request()` captures the exact token returned by `token_provider()` and invokes `self._on_auth_failure(token)` only for a definitive 401/403 response.
- Dhan/Upstox `_reauth_on_401(rejected_token: str)` calls `ensure_token(rejected_token=rejected_token)`.

- [x] **Step 1: Add failing transport tests**

Update the 401 and 403 tests so the callback records the token used on the failed request and assert that the callback receives that exact token. Update connection tests to assert `ensure_token(rejected_token="stale-token")`.

- [x] **Step 2: Run the transport tests**

Run:

```bash
PYTHONPATH=src pytest -q tests/unit/plugins/brokers/test_auto_reauth.py tests/unit/plugins/brokers/test_http_transport.py
```

Expected: callback signature/argument assertions fail before implementation.

- [x] **Step 3: Implement token propagation**

Change only the callback typing, invocation, and connection method signatures. Pass the exact token captured before the failed request. Connection re-authentication must call `ensure_token(rejected_token=token)` instead of `ensure_token(force_refresh=True)`. Preserve one retry maximum and the original HTTP error behavior when re-authentication fails.

- [x] **Step 4: Re-run transport tests**

Expected: all transport and auto-reauth tests pass.

---

### Task 3: Add durable generation metadata to Dhan state

**Files:**
- Modify: `src/plugins/brokers/dhan/auth.py`
- Test: `tests/unit/plugins/brokers/test_dhan_token_manager.py`
- Test: `tests/unit/plugins/brokers/test_dhan_auth.py`

**Interfaces:**
- Extend Dhan token records with `generation: int` and `issued_at: float` while reading old files with an implicit generation of `0`.
- `DhanTokenStore` continues exposing `load() -> str | None` for existing callers and adds an internal snapshot read used by the manager.
- `DhanTokenManager.ensure_token(*, force_refresh: bool = False, rejected_token: str | None = None) -> str`.

- [x] **Step 1: Add failing Dhan stale-401 tests**

Cover this exact sequence:

```python
# durable state initially contains token-a
# process/manager A rotates token-a -> token-b
# manager B receives a delayed 401 caused by token-a
assert manager_b.ensure_token(rejected_token="token-a") == "token-b"
assert totp.generate.call_count == 0
```

Also cover that a 401 for the current token does mint exactly one new generation and that legacy token JSON remains readable.

- [x] **Step 2: Run the Dhan race tests**

Run:

```bash
PYTHONPATH=src pytest -q tests/unit/plugins/brokers/test_dhan_token_manager.py -k 'rejected_token or generation'
```

Expected: stale-401 reuse fails before implementation.

- [x] **Step 3: Implement Dhan generation-aware state transition**

Under the existing token path lock:

```python
snapshot = store.snapshot()
if rejected_token and snapshot.access_token != rejected_token:
    reuse snapshot.access_token
elif rejected_token and snapshot.access_token == rejected_token:
    invalidate current token and mint generation + 1
```

The token comparison is the safety gate; `generation` and `issued_at` are persisted for monotonic observability and migration, not used as a substitute for the exact rejected-token identity.

Persist the new snapshot with the existing atomic same-directory replacement. Do not compare a pre-lock store read to decide which token failed; compare the explicit rejected token supplied by transport.

- [x] **Step 4: Re-run Dhan tests**

Run the complete Dhan auth/token tests and expect all pass.

---

### Task 4: Add durable generation metadata to Upstox state

**Files:**
- Modify: `src/plugins/brokers/upstox/auth.py`
- Test: `tests/unit/plugins/brokers/test_upstox_auth.py`

**Interfaces:**
- Extend `TokenSnapshot` with `generation: int` and `issued_at: float` defaults for old state files.
- `UpstoxTokenManager.ensure_token(*, force_refresh: bool = False, rejected_token: str | None = None) -> str`.
- Preserve refresh-token fields for Upstox recovery, but do not assume standard OAuth always supplies a refresh token.

- [x] **Step 1: Add failing Upstox stale-401 tests**

Cover stale rejected-token reuse, current rejected-token replacement, generation increment, legacy state loading, and preservation of a refresh token when present.

- [x] **Step 2: Run the Upstox race tests**

Run:

```bash
PYTHONPATH=src pytest -q tests/unit/plugins/brokers/test_upstox_auth.py -k 'rejected_token or generation'
```

Expected: stale-401 reuse fails before implementation.

- [x] **Step 3: Implement Upstox generation-aware transitions**

Use the same locked state transition as Dhan, while retaining Upstox-specific refresh-before-TOTP behavior and local dependency validation before cooldown reservation.

- [x] **Step 4: Re-run Upstox tests**

Run the complete Upstox auth tests and expect all pass.

---

### Task 5: Remove competing refresh ownership from scheduler behavior

**Files:**
- Modify: `src/plugins/brokers/common/token_lifecycle.py`
- Modify: `src/plugins/brokers/dhan/connection.py`
- Modify: `src/plugins/brokers/upstox/connection.py`
- Test: `tests/unit/plugins/brokers/test_token_scheduler.py`

**Interfaces:**
- Scheduler remains an observer/proactive checker and calls `ensure_token()` without a rejected token.
- The durable token manager remains the only component that may mint.
- `connect()` remains idempotent and `disconnect()` stops scheduler threads.

- [x] **Step 1: Add a scheduler ownership regression**

Construct multiple connections sharing one token path and assert that scheduler refresh calls do not create more than one token generation when the shared token is valid or recently refreshed.

- [x] **Step 2: Run the scheduler tests**

```bash
PYTHONPATH=src pytest -q tests/unit/plugins/brokers/test_token_scheduler.py
```

- [x] **Step 3: Implement only required scheduler changes**

Do not add a coordinator service. Ensure scheduler calls use the generation-aware manager normally and never synthesize `force_refresh=True`.

- [x] **Step 4: Re-run scheduler tests**

Expected: scheduler lifecycle and ownership tests pass.

---

### Task 6: Update documentation and verify the complete architecture

**Files:**
- Create or modify: `docs/superpowers/specs/2026-07-31-token-generation-state-machine-design.md`
- Modify: `docs/superpowers/plans/2026-07-31-token-generation-state-machine.md`
- Modify: the active progress tracker if one exists under `context/` or project docs
- Test: `tests/unit/plugins/brokers/test_auto_reauth.py`
- Test: all token/auth/scheduler tests

**Interfaces:**
- Document the state schema, lock ordering, rejected-token invariant, confirmed-rate-limit policy, ambiguous-failure policy, and migration behavior for old JSON files.

- [x] **Step 1: Add subprocess/shared-file regression if supported by the existing test conventions**

Use a temporary token-state path and two independently constructed managers/processes. Assert that a delayed 401 for the old token reuses the newer durable generation and does not call TOTP twice. Do not use live credentials or network calls.

- [x] **Step 2: Run focused verification**

```bash
PYTHONPATH=src pytest -q \
  tests/unit/plugins/brokers/test_dhan_auth.py \
  tests/unit/plugins/brokers/test_dhan_token_manager.py \
  tests/unit/plugins/brokers/test_upstox_auth.py \
  tests/unit/plugins/brokers/test_totp_cooldown.py \
  tests/unit/plugins/brokers/test_token_scheduler.py \
  tests/unit/plugins/brokers/test_auto_reauth.py \
  tests/unit/plugins/brokers/test_http_transport.py \
  tests/unit/plugins/brokers/test_token_lifecycle.py
```

- [x] **Step 3: Run broader broker verification**

```bash
PYTHONPATH=src pytest -q tests/unit/plugins/brokers
```

Record unrelated pre-existing failures separately; do not alter them within this scope.

- [x] **Step 4: Run static verification**

```bash
python -m compileall -q src tests
ruff check src/plugins/brokers/common src/plugins/brokers/dhan/auth.py src/plugins/brokers/upstox/auth.py tests/unit/plugins/brokers
 git diff --check
```

- [x] **Step 5: Request code review**

Review generation identity, lock order, state migration, 401 token propagation, and no-secret logging. Resolve critical findings before reporting completion.
