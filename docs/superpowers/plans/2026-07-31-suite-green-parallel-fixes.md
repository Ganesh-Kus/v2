# Full-Suite Green — Parallel Fix Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the full test suite green (32 failures + 1 error at HEAD `c8094f5a`) by fixing six independent root-cause clusters, plus dependency/lockfile hygiene, using a parallel multi-agent team.

**Architecture:** Every cluster has an independent file set. Each workstream is a standalone task that a fresh subagent can complete and verify without touching another workstream's files. A single final verification gate (full suite + Ruff + review) merges the workstreams.

**Tech Stack:** Python 3.12, pytest 9, FastAPI, hypothesis 6.164, uv.lock (pip-only in this env), TDD.

## Evidence Summary (root causes, not symptoms)

| Cluster | Failures | Root cause | Workstream |
|---|---|---|---|
| C1 | 4 | `fastapi` not declared/installed (`ModuleNotFoundError`) — interface tests + real runtime surface | Task A |
| C2 | 4 unit + 1 determinism error | `SQLiteMessageLog`/`InMemoryMessageLog` have no `close()`; protocol omits it; tests call it in `finally`/teardown | Task B |
| C3 | 9 parity + 11 e2e | Tests pass `order_manager=`, `position_manager=`, `trading_cache=` to `ExecutionEngine` whose refactored `__init__` only accepts `order_store=`, `position_store=`, `quote_store=` → `TypeError` | Task C |
| C4 | 1 | Dhan harness: `gateway.get_order(order_id)` has no `GET /orders/{id}` fixture → FakeTransport returns `{}` → `_canon_iid('')` → `MappingError` | Task D |
| C5 | 2 | Live smoke tests run because credentials exist in the shell env; must be opt-in (`--run-live`) | Task E |
| C6 | 1 | `test_dhan_history_daily_columnar` compares naive `datetime.fromtimestamp(...)` against tz-aware UTC from adapter | Task F |
| C7 | — | `uv.lock` stale (hypothesis added; fastapi to be added); `uv` not installed | Task G |
| C8 | — | Repo hygiene: CLAUDE.md stale refs, `.env.local` tracked, plan checkboxes, Ruff | Task H |

## Global Constraints

- Do NOT alter `src/application/execution/execution_engine.py` or any production behavior in C3 — the engine signature is the source of truth; tests are stale.
- Never log/print access tokens, refresh tokens, PINs, TOTP secrets, or client secrets.
- Each task is file-disjoint: no two tasks modify the same file (verified).
- Use TDD (write failing test → watch fail → minimal fix → green) unless the task is pure config/doc.
- Run `PYTHONPATH=src pytest <files>` for verification; full-suite run only in the final gate.
- `git diff --check` must stay clean; follow the repo's Ruff config (`line-length=100`).

---

### Task A: Declare and install FastAPI runtime dependencies

**Files:**
- Modify: `pyproject.toml` (`[project.dependencies]`, `[project.optional-dependencies].dev`)
- Test: `tests/unit/interface/test_interface.py`, `tests/unit/interface/test_health_api.py`

**Interfaces:**
- Consumes: existing `src/interface/api/app.py` (lazy `from fastapi import FastAPI` with stdlib fallback) and `src/interface/api/health.py`.
- Produces: `fastapi`, `uvicorn` in `[project.dependencies]`; `httpx` in the `dev` group (required by `fastapi.testclient.TestClient`).

- [ ] **Step 1: Confirm the failure is the missing dependency**

Run: `PYTHONPATH=src pytest -q tests/unit/interface/test_interface.py tests/unit/interface/test_health_api.py`
Expected: 7 failures, all `ModuleNotFoundError: No module named 'fastapi'`.

- [ ] **Step 2: Add dependencies to pyproject.toml**

Edit `[project.dependencies]` to append:
```toml
    "fastapi>=0.110",
    "uvicorn>=0.29",
```
Edit the `dev` group to append:
```toml
    "httpx>=0.27",
```
Keep existing entries unchanged.

- [ ] **Step 3: Install and re-run**

```bash
python -m pip install "fastapi>=0.110" "uvicorn>=0.29" "httpx>=0.27"
PYTHONPATH=src pytest -q tests/unit/interface/test_interface.py tests/unit/interface/test_health_api.py
```
Expected: all pass (7 passed).

- [ ] **Step 4: Verify the runtime surface imports**

```bash
PYTHONPATH=src python -c "from interface.api.app import create_app; assert create_app() is not None"
PYTHONPATH=src python -c "from interface.api.main import create_app" 2>&1 | head -3
```
If `interface.api.main` fails, record the missing symbol as a finding (do not fix in this task unless it is also a missing declared dependency).

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml
git commit -m "fix(interface): declare fastapi/uvicorn/httpx dependencies"
```

---

### Task B: Add `close()` to the MessageLog protocol and implementations

**Files:**
- Modify: `src/domain/ports/message_log.py`
- Modify: `src/infrastructure/message_bus/log.py`
- Test: `tests/unit/infrastructure/test_message_log.py`, `tests/determinism/test_parity.py`

**Interfaces:**
- Consumes: existing `MessageLog` protocol (`append`, `read`, `read_session`, `clear`).
- Produces: `MessageLog.close()` on the protocol and both `InMemoryMessageLog.close()` and `SQLiteMessageLog.close()` (idempotent no-op; connections are per-operation via `_connect()` context managers, so there is no persistent handle to close).

- [ ] **Step 1: Confirm the failures**

Run: `PYTHONPATH=src pytest -q tests/unit/infrastructure/test_message_log.py`
Expected: 4 failures, `AttributeError: 'SQLiteMessageLog' object has no attribute 'close'`.
Also run: `PYTHONPATH=src pytest -q tests/determinism/test_parity.py`
Expected: 1 error in `TestDeterminismMessageLogReplay::test_live_to_replay_via_messagelog` teardown — same `close()` `AttributeError`.

- [ ] **Step 2: Add `close()` to the protocol**

In `src/domain/ports/message_log.py`, after `clear()`:
```python
    def close(self) -> None:
        """Release any resources held by the log. Idempotent; safe to call twice."""
        ...
```

- [ ] **Step 3: Implement `close()` on both implementations**

In `src/infrastructure/message_bus/log.py`, add to `InMemoryMessageLog`:
```python
    def close(self) -> None:
        """Release resources (none held). Idempotent."""
```
Add to `SQLiteMessageLog` (connections are opened per operation via `_connect()`, so no persistent handle exists):
```python
    def close(self) -> None:
        """No persistent connection is held; provided for MessageLog contract. Idempotent."""
```

- [ ] **Step 4: Re-run both suites**

```bash
PYTHONPATH=src pytest -q tests/unit/infrastructure/test_message_log.py tests/determinism/test_parity.py
```
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/domain/ports/message_log.py src/infrastructure/message_bus/log.py
git commit -m "fix(message-log): add close() to MessageLog protocol and implementations"
```

---

### Task C: Align parity and e2e tests with the current `ExecutionEngine` signature

**Files:**
- Modify: `tests/parity/test_four_mode_parity.py`
- Modify: `tests/parity/test_backtest_replay_parity.py`
- Modify: `tests/integration/test_e2e_flow.py`
- Test: `tests/parity/`, `tests/integration/test_e2e_flow.py`

**Interfaces:**
- Consumes: `ExecutionEngine` (current `__init__` kwargs: `fill_source`, `risk_manager`, `idempotency_guard`, `order_store`, `position_store`, `quote_store`, `message_bus`, `clock`, `audit_sink`, `metrics`, `tracing`) and `application.execution.execution_engine._TradingCacheStore` (private, used by `src/runtime/factory.py` to adapt `TradingCache` → `OrderStore`).
- Produces: test wiring that matches the composition root (`src/runtime/factory.py`):
  ```python
  order_store=_TradingCacheStore(cache), position_store=cache, quote_store=cache
  ```

- [ ] **Step 1: Confirm the TypeError cluster**

Run: `PYTHONPATH=src pytest -q tests/parity/`
Expected: 9 failures, `TypeError: ExecutionEngine.__init__() got an unexpected keyword argument 'order_manager'`.
Run: `PYTHONPATH=src pytest -q tests/integration/test_e2e_flow.py`
Expected: 11 failures, same TypeError.

- [ ] **Step 2: Update `tests/parity/test_four_mode_parity.py`**

- Add import:
  ```python
  from application.execution.execution_engine import _TradingCacheStore
  ```
- Remove now-unused `OrderManager`/`PositionManager` imports if no longer referenced.
- Replace `_build_engine` (lines ~108–121):
  ```python
  def _build_engine(fill_source, *, cache=None, bus=None, clock=None):
      """Wire ExecutionEngine with real OMS stores (parity with composition root)."""
      cache = cache or TradingCache()
      engine = ExecutionEngine(
          fill_source=fill_source,
          risk_manager=ApproveRisk(),
          idempotency_guard=PassthroughIdempotency(),
          order_store=_TradingCacheStore(cache),
          position_store=cache,
          quote_store=cache,
          message_bus=bus,
          clock=clock,
      )
      return engine, cache
  ```
- Inline constructions that already use `order_store=InMemoryOrderStore()` (e.g. the replay branch) are already correct — leave them.

- [ ] **Step 3: Update `tests/parity/test_backtest_replay_parity.py`**

For every `ExecutionEngine(` call that passes `order_manager=...`, `position_manager=...`, or `trading_cache=...` (lines ~102, 290, 320, 348, 374, 387, 421, 464), replace those three kwargs with the store wiring, using the cache the test already builds:
```python
order_store=_TradingCacheStore(cache1), position_store=cache1, quote_store=cache1
```
(Use the test's own cache variable name; remove the now-unused `OrderManager`/`PositionManager` locals and imports.)
If a test builds `om1 = OrderManager(cache1)` / `pm1 = PositionManager(cache1)` only to pass them into the engine, delete those locals.

- [ ] **Step 4: Update `tests/integration/test_e2e_flow.py`**

- Add import:
  ```python
  from application.execution.execution_engine import _TradingCacheStore
  ```
- Replace `_build_engine` (lines ~56–86): drop `order_manager`, `position_manager`, `trading_cache` parameters; build cache internally and wire stores:
  ```python
  def _build_engine(
      fill_source,
      *,
      risk_manager=None,
      message_bus=None,
      clock=None,
  ):
      """Wire a fresh ExecutionEngine with real components."""
      cache = TradingCache()
      risk = risk_manager or RiskManager(rules=[OrderSizeRule(max_qty=Decimal("1000"))])
      idem = _EngineIdempotency(IdempotencyGuard())
      engine = ExecutionEngine(
          fill_source=fill_source,
          risk_manager=risk,
          idempotency_guard=idem,
          order_store=_TradingCacheStore(cache),
          position_store=cache,
          quote_store=cache,
          message_bus=message_bus,
          clock=clock,
      )
      return engine, cache
  ```
- Update every caller: `engine, cache, om, pm = _build_engine(...)` → `engine, cache = _build_engine(...)` and remove `om`/`pm` references (none are asserted on — verified).

- [ ] **Step 5: Run the fixed suites**

```bash
PYTHONPATH=src pytest -q tests/parity/ tests/integration/test_e2e_flow.py tests/determinism/test_parity.py
```
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add tests/parity/test_four_mode_parity.py tests/parity/test_backtest_replay_parity.py tests/integration/test_e2e_flow.py
git commit -m "test(execution): align parity/e2e tests with current ExecutionEngine signature"
```

---

### Task D: Fix Dhan adapter harness — missing GET /orders/{id} fixture

**Files:**
- Modify: `tests/integration/test_dhan_adapter_harness.py`
- Test: `tests/integration/test_dhan_adapter_harness.py`

**Interfaces:**
- Consumes: `FakeTransport` in the test, `DhanGateway.get_order(order_id)`, `DhanWire` mapping (raises `MappingError: no canonical instrument for Dhan securityId=''` at `src/plugins/brokers/dhan/wire.py:166` when a row lacks both `securityId` and `symbol`).
- Produces: a `("GET", "/orders/DHAN-ORD-42")` fixture so `get_order()` returns a parseable order; if the real path shape differs, the fix uses the path observed in the traceback.

- [ ] **Step 1: Reproduce with full traceback**

```bash
PYTHONPATH=src pytest tests/integration/test_dhan_adapter_harness.py::test_dhan_adapter_harness_quote_and_place_order -x --tb=long -vv 2>&1 | tail -60
```
Confirm the `MappingError` originates from `gateway.get_order(order_id)` (order id `DHAN-ORD-42`) whose HTTP call hits `FakeTransport` with no fixture → empty dict → wire maps empty `securityId`.

- [ ] **Step 2: Add the missing fixture**

In the `FakeTransport(responses={...})` dict, add:
```python
("GET", "/orders/DHAN-ORD-42"): _place_ack_fixture(),
```
If the traceback shows a different path (e.g. `/orders/{orderId}` with a different literal), use the exact path from the traceback and an equivalent ack body that includes `securityId: "2885"` so `_canon_iid` resolves after registration.

- [ ] **Step 3: Re-run the harness**

```bash
PYTHONPATH=src pytest -q tests/integration/test_dhan_adapter_harness.py
```
Expected: pass. Also run `tests/integration/test_upstox_adapter_harness.py` to confirm no regression (should already pass).

- [ ] **Step 4: Commit**

```bash
git add tests/integration/test_dhan_adapter_harness.py
git commit -m "test(dhan): add GET /orders/{id} fixture to adapter harness"
```

---

### Task E: Gate live smoke tests behind `--run-live`

**Files:**
- Modify: `tests/conftest.py`
- Modify: `tests/integration/test_live_smoke.py`
- Test: `tests/integration/test_live_smoke.py`

**Interfaces:**
- Consumes: existing `@pytest.mark.live` markers and credential `skipif` in `test_live_smoke.py`.
- Produces: `--run-live` CLI option; live-marked tests skip by default and only run with `--run-live` (credentials still required).

- [ ] **Step 1: Confirm live tests run without opt-in**

Run: `PYTHONPATH=src pytest -q tests/integration/test_live_smoke.py`
Expected: 2 failures (`assert gw._authenticate() is True`) because credentials exist in the shell environment.

- [ ] **Step 2: Add the opt-in gate to `tests/conftest.py`**

Append:
```python
def pytest_addoption(parser: "pytest.Parser") -> None:
    parser.addoption(
        "--run-live",
        action="store_true",
        default=False,
        help="run live broker tests (requires valid broker credentials)",
    )


def pytest_collection_modifyitems(config: "pytest.Config", items: list["pytest.Item"]) -> None:
    if config.getoption("--run-live"):
        return
    skip_live = pytest.mark.skip(reason="live tests require --run-live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)
```
Keep the file's existing `sys.path` setup. Keep `test_live_smoke.py`'s credential `skipif` decorators unchanged (they still apply when `--run-live` is passed without credentials).

- [ ] **Step 3: Verify default skip and explicit run behavior**

```bash
PYTHONPATH=src pytest -q tests/integration/test_live_smoke.py
```
Expected: 2 skipped.
```bash
PYTHONPATH=src pytest -q tests/integration/test_live_smoke.py --run-live
```
Expected: 2 skipped (reason: credentials may be present but `_authenticate()` returning False is expected behavior in this env — if the run fails here, do not chase it; the gate's job is the default skip).
Confirm other tests are unaffected:
```bash
PYTHONPATH=src pytest -q tests/unit/plugins/brokers/test_auto_reauth.py tests/unit/interface/test_interface.py
```

- [ ] **Step 4: Commit**

```bash
git add tests/conftest.py tests/integration/test_live_smoke.py
git commit -m "test(live): gate live broker smoke tests behind --run-live"
```

---

### Task F: Fix timezone comparison in `test_dhan_history_daily_columnar`

**Files:**
- Modify: `tests/unit/plugins/brokers/test_market_data_parity.py`
- Test: `tests/unit/plugins/brokers/test_market_data_parity.py`

**Interfaces:**
- Consumes: `DhanMarketDataAdapter.get_history(...)` returning tz-aware UTC `Bar.timestamp`.
- Produces: test assertion comparing against a tz-aware `datetime.fromtimestamp(..., tz=UTC)`.

- [ ] **Step 1: Confirm failure**

Run: `PYTHONPATH=src pytest -q tests/unit/plugins/brokers/test_market_data_parity.py::test_dhan_history_daily_columnar`
Expected: `AssertionError` — adapter returns `datetime(2024, 3, 9, 16, 0, tzinfo=timezone.utc)`, test compares against naive `datetime.fromtimestamp(1710000000)`.

- [ ] **Step 2: Fix the assertion**

Replace line ~181:
```python
    assert bars[0].timestamp == datetime.fromtimestamp(1710000000)
```
with:
```python
    assert bars[0].timestamp == datetime.fromtimestamp(1710000000, tz=UTC)
```
Ensure `UTC` is imported (`from datetime import UTC, datetime` — add `UTC` to the existing import if missing).

- [ ] **Step 3: Run the file**

```bash
PYTHONPATH=src pytest -q tests/unit/plugins/brokers/test_market_data_parity.py
```
Expected: all pass.

- [ ] **Step 4: Commit**

```bash
git add tests/unit/plugins/brokers/test_market_data_parity.py
git commit -m "test(parity): compare dhan history timestamp with tz-aware UTC"
```

---

### Task G: Regenerate `uv.lock`

**Files:**
- Modify: `uv.lock`
- Environment: install `uv` (pip) for this task only.

**Interfaces:**
- Consumes: `pyproject.toml` after Tasks A and the earlier hypothesis addition.
- Produces: `uv.lock` matching declared dependencies (hypothesis, fastapi, uvicorn, httpx).

- [ ] **Step 1: Install uv and regenerate**

```bash
python -m pip install uv
uv lock --project .
```
Expected: `uv.lock` updated; `git diff --stat uv.lock` shows added hypothesis/fastapi/uvicorn/httpx packages.

- [ ] **Step 2: Sanity-check the lock**

```bash
uv lock --check 2>&1 | tail -5
```
Report the exact output. If `uv lock --check` is unavailable in this version, validate by confirming hypothesis appears in `uv.lock`.

- [ ] **Step 3: Commit**

```bash
git add uv.lock
git commit -m "chore(deps): regenerate uv.lock for hypothesis/fastapi/uvicorn/httpx"
```

---

### Task H: Repo hygiene (docs, tracked secrets, plan checkboxes, Ruff)

**Files:**
- Modify: `CLAUDE.md` (stale references)
- Modify: `.gitignore` (tracked-secret handling) and remove `.env.local` from the index
- Modify: `docs/superpowers/plans/2026-07-31-token-generation-state-machine.md` (tick completed steps)
- Modify (optional): Ruff findings in the files touched by Tasks A–F only — do NOT reformat unrelated files.

**Interfaces:**
- Consumes: the completed Tasks A–G state.
- Produces: CLAUDE.md consistent with the post-cleanup layout; `.env.local` untracked; plan checkboxes accurate; no new Ruff regressions.

- [ ] **Step 1: Fix CLAUDE.md stale references**

`CLAUDE.md` instructs reading `context/*.md` and running `graphify` per `.cursor/rules/graphify.mdc`. Both `context/` and `.cursor/` were deleted by the cleanup commit. Update CLAUDE.md to point at the surviving docs (`docs/architecture/`, `docs/constitution/`, `specs/`, `docs/superpowers/`) and drop the graphify rule (or mark it optional/unavailable).

- [ ] **Step 2: Untrack `.env.local`**

```bash
git rm --cached .env.local
git commit -m "chore(security): stop tracking .env.local (real credentials)"
```
Confirm the working copy remains (`.env.local` must not be deleted from disk — `git rm --cached` only removes it from the index).

- [ ] **Step 3: Tick completed plan checkboxes**

In `docs/superpowers/plans/2026-07-31-token-generation-state-machine.md`, mark the 25 `- [ ]` steps as `- [x]` (implementation, tests, review, and commit are complete). Do not change plan wording.

- [ ] **Step 4: Ruff hygiene on touched files only**

```bash
ruff check src/domain/ports/message_log.py src/infrastructure/message_bus/log.py tests/conftest.py tests/integration/test_live_smoke.py tests/parity/ tests/integration/test_e2e_flow.py tests/unit/plugins/brokers/test_market_data_parity.py tests/unit/infrastructure/test_message_log.py
```
Fix only findings in those files (prefer `ruff check --fix` for safe rules; leave intentional `BLE001` boundary catches as-is with a `# noqa` only if the file already uses that convention).

- [ ] **Step 5: Commit**

```bash
git add CLAUDE.md .gitignore docs/superpowers/plans/2026-07-31-token-generation-state-machine.md
git commit -m "chore: refresh CLAUDE.md, untrack .env.local, tick completed plan steps"
```

---

### Final Gate: Full-suite verification + review

**Depends on:** Tasks A–H.

- [ ] **Step 1: Full suite**

```bash
PYTHONPATH=src pytest -q
```
Expected: all tests pass (or only the documented `--run-live`/credential-dependent tests skip). Record exact totals.

- [ ] **Step 2: Static checks**

```bash
python -m compileall -q src tests
ruff check src tests
git diff --check
```
Record exact statuses. Pre-existing repo-wide Ruff findings outside Tasks A–F are out of scope; list them separately.

- [ ] **Step 3: Whole-branch review**

Dispatch a code review of the diff from `6ba138c5..HEAD` covering: the MessageLog `close()` contract, the ExecutionEngine test alignment (no production change), the Dhan harness fixture, the `--run-live` gate, the timezone fix, and the dependency/lockfile changes. Resolve all Critical/Important findings before declaring done.

- [ ] **Step 4: Report**

Summarize per-cluster before/after test counts and any environment prerequisites (uv install, live credentials) still required.
