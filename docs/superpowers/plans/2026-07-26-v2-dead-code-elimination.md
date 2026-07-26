
# v2/ Dead Code Elimination & OMS Test Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Delete confirmed-dead code, repair a currently-broken 20-test parity/e2e suite that was silently left on a stale `ExecutionEngine` constructor signature, close the `application → infrastructure` dependency-rule violation, and collapse a redundant broker-extension double-path — all in `v2/`, all backed by file:line evidence gathered in the preceding architecture review, no speculative rewrites.

**Architecture:** `v2/src/` under Clean Architecture layering (domain → application → infrastructure → runtime → plugins → interface). `RuntimeFactory` (`runtime/factory.py`) is the one live composition root; `RuntimeBuilder` (`runtime/builder.py`) is a second, fully dead one. `ExecutionEngine` (`application/execution/execution_engine.py`) is the order-placement spine, currently wired with `order_store=_TradingCacheStore(cache)` — NOT `application/oms/order_manager.py::OrderManager`, which is dead in production but is still what 20 tests across 3 files construct `ExecutionEngine` against, using a constructor signature (`order_manager=`/`position_manager=`/`trading_cache=`) that no longer exists. Those tests currently fail with `TypeError`.

**Tech Stack:** Python 3.13, pytest, stdlib `dataclasses`/`Protocol`.

## Global Constraints

- No behavior changes to any code that isn't explicitly named in this plan as a delete/modify target.
- Every deletion must be preceded by a grep confirming zero remaining production/test references (already done for every item below during the review — re-verify at execution time in case the tree has moved).
- Run the affected test file(s) after every task; do not proceed to the next task on a red suite.
- Commit after every task, not after every step within a task.
- Working directory for all commands: `/Users/apple/Downloads/Trade_XV2/v2` with `PYTHONPATH=src`.

---

## Phase 0 — Repair the broken parity/e2e suite (do this first — it unblocks Phase 2's deletions safely)

These 3 files currently fail with `TypeError: ExecutionEngine.__init__() got an unexpected keyword argument 'order_manager'` because `ExecutionEngine`'s constructor moved to `order_store=`/`position_store=`/`quote_store=` at some point and these tests were never migrated. In all 3 files, the `OrderManager`/`PositionManager` instances built for this call are **never used for anything else** (verified: zero `om.`/`pm.` references anywhere in test bodies beyond the constructor call) — this is a pure signature migration, not a logic change.

### Task 1: Fix `tests/parity/test_four_mode_parity.py`

**Files:**
- Modify: `v2/tests/parity/test_four_mode_parity.py:108-123`

**Interfaces:**
- Consumes: `application.execution.execution_engine._TradingCacheStore` (existing, currently imported by `runtime/factory.py` the same way)
- Produces: nothing new — this is a test-only fix

- [ ] **Step 1: Confirm the current failure**

Run: `PYTHONPATH=src python -m pytest tests/parity/test_four_mode_parity.py -q`
Expected: 3 failures, `TypeError: ... unexpected keyword argument 'order_manager'`

- [ ] **Step 2: Fix `_build_engine`**

Replace:
```python
def _build_engine(fill_source, *, cache=None, bus=None, clock=None):
    """Wire ExecutionEngine with real OMS components (parity with E2E)."""
    cache = cache or TradingCache()
    om = OrderManager(cache)
    pm = PositionManager(cache)
    engine = ExecutionEngine(
        fill_source=fill_source,
        risk_manager=ApproveRisk(),
        idempotency_guard=PassthroughIdempotency(),
        order_manager=om,
        position_manager=pm,
        trading_cache=cache,
        message_bus=bus,
        clock=clock,
    )
    return engine, cache
```
With:
```python
def _build_engine(fill_source, *, cache=None, bus=None, clock=None):
    """Wire ExecutionEngine with real OMS components (parity with E2E)."""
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

- [ ] **Step 3: Update imports**

Replace:
```python
from application.execution import (
    BrokerFillSource,
    ExecutionEngine,
    InMemoryOrderStore,
    PaperFillSource,
    ReplayFillSource,
    SimulatedFillSource,
)
from application.execution.protocols import RiskCheckResult
from application.oms.order_manager import OrderManager
from application.oms.position_manager import PositionManager
from application.oms.trading_cache import TradingCache
```
With:
```python
from application.execution import (
    BrokerFillSource,
    ExecutionEngine,
    InMemoryOrderStore,
    PaperFillSource,
    ReplayFillSource,
    SimulatedFillSource,
)
from application.execution.execution_engine import _TradingCacheStore
from application.execution.protocols import RiskCheckResult
from application.oms.trading_cache import TradingCache
```

- [ ] **Step 4: Run tests, verify pass**

Run: `PYTHONPATH=src python -m pytest tests/parity/test_four_mode_parity.py -q`
Expected: `3 passed`

- [ ] **Step 5: Commit**

```bash
git add tests/parity/test_four_mode_parity.py
git commit -m "fix: migrate test_four_mode_parity.py off stale ExecutionEngine ctor signature"
```

---

### Task 2: Fix `tests/integration/test_e2e_flow.py`

**Files:**
- Modify: `v2/tests/integration/test_e2e_flow.py:60-87` (the `_build_engine` helper) and all 11 call sites that unpack its return value.

**Interfaces:**
- Consumes: `application.execution.execution_engine._TradingCacheStore`
- Produces: `_build_engine(...)` now returns a 2-tuple `(engine, cache)` instead of a 4-tuple `(engine, cache, om, pm)` — every caller in this file must be updated to match.

- [ ] **Step 1: Confirm the current failure**

Run: `PYTHONPATH=src python -m pytest tests/integration/test_e2e_flow.py -q`
Expected: 11 failures, same `TypeError` as Task 1.

- [ ] **Step 2: Fix `_build_engine`**

Replace:
```python
def _build_engine(
    fill_source,
    *,
    risk_manager=None,
    order_manager=None,
    position_manager=None,
    trading_cache=None,
    message_bus=None,
    clock=None,
):
    """Wire a fresh ExecutionEngine with real components."""
    cache = trading_cache or TradingCache()
    om = order_manager or OrderManager(cache)
    pm = position_manager or PositionManager(cache)
    risk = risk_manager or RiskManager(rules=[OrderSizeRule(max_qty=Decimal("1000"))])
    idem = _EngineIdempotency(IdempotencyGuard())
    engine = ExecutionEngine(
        fill_source=fill_source,
        risk_manager=risk,
        idempotency_guard=idem,
        order_manager=om,
        position_manager=pm,
        trading_cache=cache,
        message_bus=message_bus,
        clock=clock,
    )
    return engine, cache, om, pm
```
With:
```python
def _build_engine(
    fill_source,
    *,
    risk_manager=None,
    trading_cache=None,
    message_bus=None,
    clock=None,
):
    """Wire a fresh ExecutionEngine with real components."""
    cache = trading_cache or TradingCache()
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

- [ ] **Step 3: Update imports**

Replace:
```python
from application.execution.execution_engine import ExecutionEngine
from application.execution.fill_sources import PaperFillSource, SimulatedFillSource
from application.oms.order_manager import OrderManager
from application.oms.position_manager import PositionManager
from application.oms.trading_cache import TradingCache
```
With:
```python
from application.execution.execution_engine import ExecutionEngine, _TradingCacheStore
from application.execution.fill_sources import PaperFillSource, SimulatedFillSource
from application.oms.trading_cache import TradingCache
```

- [ ] **Step 4: Fix all 11 call-site unpackings**

At every one of these line numbers, replace `engine, cache, om, pm = _build_engine(...)` with `engine, cache = _build_engine(...)` (the call arguments inside the parens are unchanged — only the left-hand unpacking target changes): lines `135`, `151`, `163`, `176`, `218`, `224`, `239`, `249`, `262`, `299`, `311`.

Example (line 135):
```python
        engine, cache, om, pm = _build_engine(SimulatedFillSource())
```
becomes
```python
        engine, cache = _build_engine(SimulatedFillSource())
```
Apply the identical left-hand-side change at each of the other 10 line numbers listed above — the right-hand side (arguments to `_build_engine`) is untouched at every site.

- [ ] **Step 5: Run tests, verify pass**

Run: `PYTHONPATH=src python -m pytest tests/integration/test_e2e_flow.py -q`
Expected: `11 passed`

- [ ] **Step 6: Commit**

```bash
git add tests/integration/test_e2e_flow.py
git commit -m "fix: migrate test_e2e_flow.py off stale ExecutionEngine ctor signature"
```

---

### Task 3: Fix `tests/parity/test_backtest_replay_parity.py`

**Files:**
- Modify: `v2/tests/parity/test_backtest_replay_parity.py` — 8 construction sites: the shared helper `_build_backtest_components` (lines 89-124) plus 7 inline sites inside `test_fill_source_parity_simulated_vs_replay`, `test_replay_fill_source_deterministic` (2 sites), and `test_backtest_with_replay_fill_source_parity` (2 sites).

**Interfaces:**
- Consumes: `application.execution.execution_engine._TradingCacheStore`
- Produces: nothing new — test-only fix

- [ ] **Step 1: Confirm the current failure**

Run: `PYTHONPATH=src python -m pytest tests/parity/test_backtest_replay_parity.py -q`
Expected: 6 failures (some helper reuse means fewer failing tests than construction sites).

- [ ] **Step 2: Update imports**

Replace:
```python
from application.oms.order_manager import OrderManager
from application.oms.position_manager import PositionManager
from application.oms.trading_cache import TradingCache
```
With:
```python
from application.execution.execution_engine import _TradingCacheStore
from application.oms.trading_cache import TradingCache
```

- [ ] **Step 3: Fix `_build_backtest_components` (lines 89-124)**

Replace:
```python
    if cache is None:
        cache = TradingCache()
    om = OrderManager(cache)
    pm = PositionManager(cache)

    ee = ExecutionEngine(
        fill_source=SimulatedFillSource(),
        risk_manager=_ApproveRisk(),
        idempotency_guard=_MemoryIdempotency(),
        order_manager=om,
        position_manager=pm,
        trading_cache=cache,
        message_bus=bus,
        clock=clock,
    )
```
With:
```python
    if cache is None:
        cache = TradingCache()

    ee = ExecutionEngine(
        fill_source=SimulatedFillSource(),
        risk_manager=_ApproveRisk(),
        idempotency_guard=_MemoryIdempotency(),
        order_store=_TradingCacheStore(cache),
        position_store=cache,
        quote_store=cache,
        message_bus=bus,
        clock=clock,
    )
```

- [ ] **Step 4: Fix `test_fill_source_parity_simulated_vs_replay` (2 sites, ~lines 290-296 and ~320-326)**

At each of the two `ExecutionEngine(` calls in this test, apply the same transformation: delete the `om{N} = OrderManager(cache{N})` and `pm{N} = PositionManager(cache{N})` lines immediately above, and change `order_manager=om{N}, position_manager=pm{N}, trading_cache=cache{N}` to `order_store=_TradingCacheStore(cache{N}), position_store=cache{N}, quote_store=cache{N}`, using that call's own cache variable name (`cache1` for the first site, `cache2` for the second).

- [ ] **Step 5: Fix `test_replay_fill_source_deterministic` (2 sites, ~lines 348-354 and ~374-393 which contains two: `ee2a`/`ee2b`)**

Apply the identical transformation at all instances in this test — cache variable names in this test are `cache1`, `cache2a`, `cache2b`; match each `ExecutionEngine(` call to the `om`/`pm` pair built immediately above it and use that same cache variable.

- [ ] **Step 6: Fix `test_backtest_with_replay_fill_source_parity` (2 sites, ~lines 421-427 and ~464-470)**

Apply the identical transformation; cache variable names in this test are `cache1`, `cache2`.

- [ ] **Step 7: Run tests, verify pass**

Run: `PYTHONPATH=src python -m pytest tests/parity/test_backtest_replay_parity.py -q`
Expected: `6 passed`

- [ ] **Step 8: Commit**

```bash
git add tests/parity/test_backtest_replay_parity.py
git commit -m "fix: migrate test_backtest_replay_parity.py off stale ExecutionEngine ctor signature"
```

---

## Phase 1 — Independent, low-risk fixes (no dependency on Phase 0)

### Task 4: Point the scanner CLI stub at the code that already exists

**Files:**
- Modify: `v2/src/tradex/cli.py:28-38`

**Interfaces:**
- Consumes: `application.analytics.suite.scanner` (already exists, built, tested — confirmed via `ls application/analytics/suite/scanner.py`)
- Produces: nothing new

- [ ] **Step 1: Confirm current (silent no-op) behavior**

Run: `PYTHONPATH=src python -m tradex.cli scanner momentum_scan` (from `v2/`)
Expected output: `ok` (the try/except ImportError fallback — the real module is never reached)

- [ ] **Step 2: Fix the import path**

In `_cmd_scanner`, replace:
```python
def _cmd_scanner(args: argparse.Namespace) -> int:
    # ponytail: stub until analytics suite lands; try import then "ok"
    name = args.name
    try:
        from application.analytics import scanner  # type: ignore[attr-defined]

        result = getattr(scanner, name, None)
        if callable(result):
            print(result())
            return 0
        print(f"scanner {name}: {scanner!r}")
    except ImportError:
        print("ok")
    return 0
```
With:
```python
def _cmd_scanner(args: argparse.Namespace) -> int:
    name = args.name
    from application.analytics.suite import scanner

    result = getattr(scanner, name, None)
    if callable(result):
        print(result())
        return 0
    print(f"unknown scanner: {name}")
    return 1
```

- [ ] **Step 3: Add a regression test**

Create/append in `v2/tests/unit/interface/test_cli.py`:
```python
def test_scanner_unknown_name_returns_1(capsys) -> None:
    from tradex.cli import main

    code = main(["scanner", "not_a_real_scanner"])
    assert code == 1
    out = capsys.readouterr().out
    assert "unknown scanner" in out
```

- [ ] **Step 4: Run tests, verify the new test passes and existing CLI tests still pass**

Run: `PYTHONPATH=src python -m pytest tests/unit/interface/test_cli.py -q`
Expected: all pass, including the new test.

- [ ] **Step 5: Commit**

```bash
git add src/tradex/cli.py tests/unit/interface/test_cli.py
git commit -m "fix: point tradex scanner CLI at application.analytics.suite (was a pre-suite stub path)"
```

---

### Task 5: Delete the dead interface files

**Files:**
- Delete: `v2/src/interface/api/health.py`
- Delete: `v2/src/interface/cli.py`
- Delete: `v2/src/interface/mcp/server.py`
- Modify: `v2/tests/unit/interface/test_interface.py` (remove `TestHealthAPI` and `TestCLIStructure` classes; keep `TestTUI`)

**Interfaces:** none — purely deletions with zero remaining references (re-verified below).

- [ ] **Step 1: Re-confirm zero production/test references before deleting**

Run each of these from `v2/`:
```bash
grep -rn "interface.api.health\|interface\.cli\b\|interface\.mcp\.server" src tests --include="*.py"
```
Expected: only hits inside `tests/unit/interface/test_interface.py` (the file being edited in this task) and the 3 files themselves.

- [ ] **Step 2: Delete the 3 dead source files**

```bash
git rm src/interface/api/health.py src/interface/cli.py src/interface/mcp/server.py
```

- [ ] **Step 3: Edit `test_interface.py` to remove the two dead-code test classes**

Replace the full file content with:
```python
"""Interface layer — consolidated smoke tests.

Tests TUI render. (FastAPI health and CLI-structure smoke tests were removed
with the dead interface/api/health.py and interface/cli.py they exercised —
see interface/api/app.py::create_app and tradex/cli.py for the real,
production-wired equivalents, covered by test_health_api.py and test_cli.py.)
"""

from __future__ import annotations


class TestTUI:
    """Minimal TUI smoke test."""

    def test_tui_renders(self) -> None:
        from interface.tui.app import TradeXTUI

        text = TradeXTUI().render()
        assert isinstance(text, str)
        assert text.strip()
```

- [ ] **Step 4: Run the interface test suite**

Run: `PYTHONPATH=src python -m pytest tests/unit/interface/ -q`
Expected: all pass (the real `test_health_api.py` and `test_cli.py` are untouched and still exercise the live `interface/api/app.py` and `tradex/cli.py`).

- [ ] **Step 5: Commit**

```bash
git add tests/unit/interface/test_interface.py
git commit -m "chore: delete dead interface/api/health.py, interface/cli.py, interface/mcp/server.py

None of the three had a single production caller (grep-confirmed) — each is
either a fake duplicate (health.py returns hardcoded {status: ok} with no
dependency checks, unlike the real interface/api/app.py::create_app) or
fully unregistered (cli.py isn't in pyproject.toml's console script; mcp/
server.py has zero references anywhere including tests)."
```

---

## Phase 2 — Delete confirmed-dead OMS/runtime/infra files (run after Phase 0)

Phase 0 removed the last test references to `OrderManager`/`TradingContext`. The only remaining references are their own dedicated tests, which this task also removes.

### Task 6: Delete `OrderManager`, `snapshotter.py`, `trading_context.py`

**Files:**
- Delete: `v2/src/application/oms/order_manager.py`
- Delete: `v2/src/application/oms/snapshotter.py`
- Delete: `v2/src/application/oms/trading_context.py`
- Delete: `v2/tests/component/test_order_manager.py`
- Delete: `v2/tests/unit/application/test_snapshotter.py`
- Modify: `v2/src/application/oms/__init__.py`
- Modify: `v2/tests/unit/application/test_oms.py` (remove `TestOrderManager` and `TestTradingContext` classes and the now-orphaned `_order_manager()` helper; fix `_create_order()` to not depend on `OrderManager`)

**Interfaces:**
- Produces: `_create_order(cache, oid=..., sym=..., side=..., qty=..., price=...)` — signature changes from taking an `OrderManager` first argument to taking a `TradingCache` directly.

- [ ] **Step 1: Re-confirm zero references outside this task's file list**

Run from `v2/`:
```bash
grep -rln "OrderManager\|application\.oms\.snapshotter\|application\.oms\.trading_context\|TradingContext\b" src tests --include="*.py"
```
Expected: only `src/application/oms/order_manager.py`, `src/application/oms/snapshotter.py`, `src/application/oms/trading_context.py`, `src/application/oms/__init__.py`, `tests/component/test_order_manager.py`, `tests/unit/application/test_snapshotter.py`, `tests/unit/application/test_oms.py`. (Phase 0 must be committed before this step — otherwise the 3 parity/e2e files will still show up here.)

- [ ] **Step 2: Delete the 3 dead source files and their dedicated tests**

```bash
git rm src/application/oms/order_manager.py src/application/oms/snapshotter.py src/application/oms/trading_context.py
git rm tests/component/test_order_manager.py tests/unit/application/test_snapshotter.py
```

- [ ] **Step 3: Fix `application/oms/__init__.py`**

Replace:
```python
"""OMS — order/position managers and authoritative TradingCache."""

from application.oms.order_manager import OrderManager
from application.oms.position_manager import PositionManager
from application.oms.trading_cache import TradingCache
from application.oms.trading_context import TradingContext

__all__ = [
    "OrderManager",
    "PositionManager",
    "TradingCache",
    "TradingContext",
]
```
With:
```python
"""OMS — PositionManager and the authoritative TradingCache."""

from application.oms.position_manager import PositionManager
from application.oms.trading_cache import TradingCache

__all__ = [
    "PositionManager",
    "TradingCache",
]
```

- [ ] **Step 4: Fix `test_oms.py` — imports**

Replace:
```python
from application.oms.order_manager import OrderManager
from application.oms.position_manager import PositionManager
from application.oms.trading_cache import TradingCache
from application.oms.trading_context import TradingContext
```
With:
```python
from application.oms.position_manager import PositionManager
from application.oms.trading_cache import TradingCache
from domain.enums import OrderStatus
```
(`OrderStatus` is newly needed directly since `_create_order` will construct an `Order` inline instead of delegating to `OrderManager.create_pending`.)

- [ ] **Step 5: Fix `test_oms.py` — remove the `_order_manager()` helper and rewrite `_create_order()`**

Replace:
```python
def _order_manager() -> tuple[OrderManager, TradingCache]:
    cache = TradingCache()
    return OrderManager(cache), cache


def _position_manager() -> tuple[PositionManager, TradingCache]:
    cache = TradingCache()
    return PositionManager(cache), cache


def _iid(sym: str = "RELIANCE") -> InstrumentId:
    return InstrumentId.parse(f"NSE:{sym}")


def _oid(val: str = "o1") -> OrderId:
    return OrderId(value=val)
```
With:
```python
def _position_manager() -> tuple[PositionManager, TradingCache]:
    cache = TradingCache()
    return PositionManager(cache), cache


def _iid(sym: str = "RELIANCE") -> InstrumentId:
    return InstrumentId.parse(f"NSE:{sym}")


def _oid(val: str = "o1") -> OrderId:
    return OrderId(value=val)
```
Then replace:
```python
def _create_order(
    om: OrderManager,
    oid: str = "o1",
    sym: str = "RELIANCE",
    side: OrderSide = OrderSide.BUY,
    qty: int = 10,
    price: int | None = 2500,
) -> Order:
    return om.create_pending(
        order_id=_oid(oid),
        instrument_id=_iid(sym),
        side=side,
        order_type=OrderType.LIMIT if price is not None else OrderType.MARKET,
        quantity=Quantity(value=Decimal(str(qty))),
        price=Price(value=Decimal(str(price))) if price is not None else None,
        time_in_force=TimeInForce.DAY,
        correlation_id=CorrelationId(value=uuid4()),
    )
```
With:
```python
def _create_order(
    cache: TradingCache,
    oid: str = "o1",
    sym: str = "RELIANCE",
    side: OrderSide = OrderSide.BUY,
    qty: int = 10,
    price: int | None = 2500,
) -> Order:
    order = Order(
        order_id=_oid(oid),
        instrument_id=_iid(sym),
        side=side,
        order_type=OrderType.LIMIT if price is not None else OrderType.MARKET,
        quantity=Quantity(value=Decimal(str(qty))),
        price=Price(value=Decimal(str(price))) if price is not None else None,
        time_in_force=TimeInForce.DAY,
        status=OrderStatus.PENDING,
        correlation_id=CorrelationId(value=uuid4()),
    )
    cache.set_order(order)
    return order
```

- [ ] **Step 6: Fix `TestTradingCache`'s two direct `OrderManager(cache)` call sites**

Replace:
```python
    def test_set_and_get_order(self) -> None:
        cache = TradingCache()
        order = _create_order(OrderManager(cache), oid="c1")
        got = cache.get_order(_oid("c1"))
        assert got is order

    def test_get_order_by_string_key(self) -> None:
        cache = TradingCache()
        order = _create_order(OrderManager(cache), oid="c2")
        got = cache.get_order("c2")
        assert got is order
```
With:
```python
    def test_set_and_get_order(self) -> None:
        cache = TradingCache()
        order = _create_order(cache, oid="c1")
        got = cache.get_order(_oid("c1"))
        assert got is order

    def test_get_order_by_string_key(self) -> None:
        cache = TradingCache()
        order = _create_order(cache, oid="c2")
        got = cache.get_order("c2")
        assert got is order
```

- [ ] **Step 7: Delete the `TestOrderManager` class**

Read the file first to get exact current line numbers (they will have shifted from the review's `186-284`, since Step 5/6 changed line counts above it), then delete the full class — from its `# OrderManager` section-header comment down to (but not including) the `# PositionManager` section-header comment that follows it. Every test method in this class calls `_order_manager()`, which no longer exists after Step 5 — this class cannot compile if left in place, so it must be fully removed, not just left broken.

- [ ] **Step 8: Delete the `TestTradingContext` class**

Same approach: delete from the `# TradingContext` section-header comment to the end of the file (this is the file's last class).

- [ ] **Step 9: Run the OMS test suite**

Run: `PYTHONPATH=src python -m pytest tests/unit/application/test_oms.py -q`
Expected: all remaining tests (`TestTradingCache`, `TestPositionManager`) pass.

- [ ] **Step 10: Run the full application + component suite for regressions**

Run: `PYTHONPATH=src python -m pytest tests/unit/application tests/component -q`
Expected: no failures introduced by this task (pre-existing unrelated failures, if any, are unaffected).

- [ ] **Step 11: Commit**

```bash
git add src/application/oms/__init__.py tests/unit/application/test_oms.py
git commit -m "chore: delete dead OrderManager, snapshotter.py, trading_context.py

OrderManager was never instantiated by the live composition root
(runtime/factory.py wires _TradingCacheStore instead) — confirmed zero
production callers. snapshotter.py and trading_context.py were each
referenced only by their own now-deleted test file. The 3 parity/e2e test
files that used to construct OrderManager directly were migrated to the
live ExecutionEngine constructor signature in the preceding phase."
```

---

### Task 7: Delete `runtime/builder.py`, `fill_recorder.py`, `infrastructure/message_log.py`

**Files:**
- Delete: `v2/src/runtime/builder.py`
- Delete: `v2/src/application/execution/fill_recorder.py`
- Delete: `v2/src/infrastructure/message_log.py`
- Delete: `v2/tests/unit/infrastructure/test_message_log.py`
- Modify: `v2/tests/determinism/test_parity.py` (remove the 2-3 references to `infrastructure.message_log`, confirmed at lines 39 and 292 during the review — read the file first, since exact lines may have shifted)

**Interfaces:** none — purely deletions.

- [ ] **Step 1: Re-confirm zero references**

Run from `v2/`:
```bash
grep -rln "runtime\.builder\|RuntimeBuilder\|fill_recorder\|FillRecorder\|infrastructure\.message_log\b" src tests --include="*.py"
```
Expected: `src/runtime/builder.py`, `src/application/execution/fill_recorder.py`, `src/infrastructure/message_log.py`, `tests/unit/infrastructure/test_message_log.py`, `tests/determinism/test_parity.py`.

- [ ] **Step 2: Read `tests/determinism/test_parity.py` to see exactly how it uses `infrastructure.message_log`**

This file is NOT being deleted — only its dependency on the dead module needs removing. Read it in full before editing; determine whether it should switch to `infrastructure.message_bus.log.InMemoryMessageLog`/`SQLiteMessageLog` (the working implementation) or whether the specific assertions it makes only made sense against the broken raw-JSON reader and should be dropped. Do not guess — this file's actual content determines which; if unclear, stop and ask rather than silently changing what the test proves.

- [ ] **Step 3: Delete the 3 dead source files and the fully-dead test**

```bash
git rm src/runtime/builder.py src/application/execution/fill_recorder.py src/infrastructure/message_log.py
git rm tests/unit/infrastructure/test_message_log.py
```

- [ ] **Step 4: Apply whatever edit Step 2 determined to `tests/determinism/test_parity.py`**

- [ ] **Step 5: Run the affected suites**

Run: `PYTHONPATH=src python -m pytest tests/determinism tests/unit/infrastructure tests/unit/runtime -q`
Expected: no failures.

- [ ] **Step 6: Commit**

```bash
git add tests/determinism/test_parity.py
git commit -m "chore: delete dead runtime/builder.py, fill_recorder.py, infrastructure/message_log.py

RuntimeBuilder has zero references anywhere including its own tests (there
are none) — the live composition root is RuntimeFactory. fill_recorder.py
was RuntimeBuilder's only caller. infrastructure/message_log.py's read()
never deserializes events (own comment: 'yields raw JSON... for consumers
to reconstruct') and was only reachable through these two dead modules —
superseded by the working infrastructure/message_bus/log.py::SQLiteMessageLog
that runtime/factory.py actually uses."
```

---

## Phase 3 — Close the application→infrastructure dependency violation

### Task 8: Inject metrics/tracing instead of importing infrastructure directly

**Files:**
- Modify: `v2/src/application/execution/protocols.py` (add 2 Protocols)
- Modify: `v2/src/application/execution/execution_engine.py` (remove infra imports, add DI + no-op defaults, tag execution mode)
- Modify: `v2/src/runtime/factory.py` (inject the real metrics/tracing adapters + execution mode)
- Test: `v2/tests/unit/application/test_execution.py` (add coverage for no-op defaults working without infra)

**Interfaces:**
- Produces: `MetricsPort` and `TracingPort` Protocols in `application/execution/protocols.py`; `ExecutionEngine.__init__` gains `metrics: MetricsPort | None = None`, `tracing: TracingPort | None = None`, `execution_mode: str = "unknown"` keyword-only parameters.

- [ ] **Step 1: Confirm the current violation**

Run: `PYTHONPATH=src python -m pytest tests/architecture/test_import_contract.py -q`
Expected: 2 failed (`execution_engine.py` and `fill_recorder.py` — the latter is already gone after Task 7, so only `execution_engine.py` should remain failing at this point).

- [ ] **Step 2: Add `MetricsPort` and `TracingPort` to `application/execution/protocols.py`**

Append to the end of the file:
```python
class MetricsPort(Protocol):
    orders_submitted: Any
    orders_filled: Any
    orders_rejected: Any
    order_latency: Any
    fill_source_latency: Any
    reconciliation_drifts: Any
    reconciliation_duration: Any
    kill_switch_active: Any


class TracingPort(Protocol):
    def trace_risk_check(self) -> Any: ...

    def trace_fill_source_submit(self, mode: str) -> Any: ...
```
(Not `@runtime_checkable` — these are structural typing hints only, `ExecutionEngine` never does `isinstance` checks against them.)

- [ ] **Step 3: Write the failing test for no-op defaults**

Add to `v2/tests/unit/application/test_execution.py`:
```python
def test_execution_engine_works_without_metrics_or_tracing_injected() -> None:
    """ExecutionEngine must not require infrastructure.observability.* — it
    should run correctly with its built-in no-op metrics/tracing defaults."""
    from application.execution.execution_engine import ExecutionEngine
    from application.execution.fill_sources import SimulatedFillSource
    from application.risk.context import RiskCheckResult

    class _ApproveRisk:
        def check_order(self, command, context=None):
            return RiskCheckResult(approved=True)

    class _MemIdem:
        def __init__(self):
            self._r = {}

        def check_and_reserve(self, correlation_id):
            return self._r.get(correlation_id.value)

        def record_result(self, correlation_id, result):
            self._r[correlation_id.value] = result

    engine = ExecutionEngine(
        fill_source=SimulatedFillSource(),
        risk_manager=_ApproveRisk(),
        idempotency_guard=_MemIdem(),
    )
    from decimal import Decimal
    from uuid import uuid4

    from domain.commands import PlaceOrderCommand
    from domain.enums import OrderSide, OrderType, TimeInForce
    from domain.value_objects import CorrelationId, InstrumentId, Price, Quantity

    cmd = PlaceOrderCommand(
        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=Quantity(value=Decimal("1")),
        price=Price(value=Decimal("100")),
        time_in_force=TimeInForce.DAY,
        correlation_id=CorrelationId(value=uuid4()),
    )
    order = engine.submit(cmd)
    assert order is not None
```

- [ ] **Step 4: Run it, confirm it currently fails (or errors, since the class doesn't yet accept these params — it will actually pass today since metrics/tracing aren't yet parameters; this step establishes the baseline before the refactor)**

Run: `PYTHONPATH=src python -m pytest tests/unit/application/test_execution.py::test_execution_engine_works_without_metrics_or_tracing_injected -v`
Expected: PASS today (this test is here to catch a regression during the refactor in the next step, not to drive new behavior — it must still pass after Step 5).

- [ ] **Step 5: Rewrite `execution_engine.py`'s infra coupling**

Replace the import block:
```python
from application.execution.order_store import InMemoryOrderStore
from application.execution.protocols import (
    FillSource,
    IdempotencyGuard,
    MessageBusPort,
    OrderStore,
    RiskCheckResult,
    RiskManager,
)
from application.oms.position_manager import PositionManager
from domain.ports import AuditSink, PositionStore, QuoteStore
from domain.reconciliation import DriftItem, ReconciliationEngine
from application.risk.context import RiskContext
from domain.commands import PlaceOrderCommand
from domain.entities import Order, Position
from domain.enums import DriftSeverity, OrderStatus, RiskLevel
from domain.events import OrderFilled, OrderPlaced, ReconciliationCompleted, ReconciliationDrift, RiskBreached, Shutdown
from domain.value_objects import (
    ComponentId,
    CorrelationId,
    InstrumentId,
    OrderId,
    Quantity,
)
from infrastructure.observability.metrics import metrics
from shared.logging.setup import correlation_context
from infrastructure.observability.tracing import trace_fill_source_submit, trace_risk_check
```
With:
```python
from contextlib import contextmanager

from application.execution.order_store import InMemoryOrderStore
from application.execution.protocols import (
    FillSource,
    IdempotencyGuard,
    MessageBusPort,
    MetricsPort,
    OrderStore,
    RiskCheckResult,
    RiskManager,
    TracingPort,
)
from application.oms.position_manager import PositionManager
from domain.ports import AuditSink, PositionStore, QuoteStore
from domain.reconciliation import DriftItem, ReconciliationEngine
from application.risk.context import RiskContext
from domain.commands import PlaceOrderCommand
from domain.entities import Order, Position
from domain.enums import DriftSeverity, OrderStatus, RiskLevel
from domain.events import OrderFilled, OrderPlaced, ReconciliationCompleted, ReconciliationDrift, RiskBreached, Shutdown
from domain.value_objects import (
    ComponentId,
    CorrelationId,
    InstrumentId,
    OrderId,
    Quantity,
)
from shared.logging.setup import correlation_context


class _NoOpMetric:
    def inc(self, amount: float = 1, **labels) -> None:
        pass

    def observe(self, amount: float, **labels) -> None:
        pass

    def set(self, value: float, **labels) -> None:
        pass


class _NoOpMetrics:
    """Default MetricsPort when the caller doesn't inject a real one — keeps
    application/ free of any infrastructure.observability import."""

    def __init__(self) -> None:
        self.orders_submitted = _NoOpMetric()
        self.orders_filled = _NoOpMetric()
        self.orders_rejected = _NoOpMetric()
        self.order_latency = _NoOpMetric()
        self.fill_source_latency = _NoOpMetric()
        self.reconciliation_drifts = _NoOpMetric()
        self.reconciliation_duration = _NoOpMetric()
        self.kill_switch_active = _NoOpMetric()


class _NoOpTracing:
    """Default TracingPort when the caller doesn't inject a real one."""

    @contextmanager
    def trace_risk_check(self):
        yield None

    @contextmanager
    def trace_fill_source_submit(self, mode: str):
        yield None
```

- [ ] **Step 6: Update `ExecutionEngine.__init__`**

Replace:
```python
    def __init__(
        self,
        *,
        fill_source: FillSource,
        risk_manager: RiskManager,
        idempotency_guard: IdempotencyGuard,
        order_store: OrderStore | None = None,
        position_store: PositionStore | None = None,
        quote_store: QuoteStore | None = None,
        message_bus: MessageBusPort | None = None,
        clock: Any | None = None,
        audit_sink: AuditSink | None = None,
    ) -> None:
        self._fill = fill_source
        self._risk = risk_manager
        self._idem = idempotency_guard
        self._bus = message_bus
        self._clock = clock
        self._audit_sink = audit_sink
        self._reconciler = ReconciliationEngine()
        self._order_count = 0
        if order_store is not None:
            self._store: OrderStore = order_store
        else:
            self._store = InMemoryOrderStore()
        self._position_store = position_store
        self._quote_store = quote_store
```
With:
```python
    def __init__(
        self,
        *,
        fill_source: FillSource,
        risk_manager: RiskManager,
        idempotency_guard: IdempotencyGuard,
        order_store: OrderStore | None = None,
        position_store: PositionStore | None = None,
        quote_store: QuoteStore | None = None,
        message_bus: MessageBusPort | None = None,
        clock: Any | None = None,
        audit_sink: AuditSink | None = None,
        metrics: MetricsPort | None = None,
        tracing: TracingPort | None = None,
        execution_mode: str = "unknown",
    ) -> None:
        self._fill = fill_source
        self._risk = risk_manager
        self._idem = idempotency_guard
        self._bus = message_bus
        self._clock = clock
        self._audit_sink = audit_sink
        self._reconciler = ReconciliationEngine()
        self._order_count = 0
        if order_store is not None:
            self._store: OrderStore = order_store
        else:
            self._store = InMemoryOrderStore()
        self._position_store = position_store
        self._quote_store = quote_store
        self._metrics = metrics if metrics is not None else _NoOpMetrics()
        self._tracing = tracing if tracing is not None else _NoOpTracing()
        self._mode = execution_mode
```

- [ ] **Step 7: Replace every `metrics.X` / `trace_risk_check()` / `trace_fill_source_submit(...)` call site in `submit()`**

Replace:
```python
            with trace_risk_check():
                check = self._risk.check_order(command, self._risk_context())
            self._audit(check)
            if not getattr(check, "approved", False):
                self._on_risk_deny(command, check)
                self._idem.record_result(command.correlation_id, None)
                metrics.orders_rejected.inc(mode="unknown", reason="risk")
                return None

            fill_start = time.perf_counter()
            with trace_fill_source_submit(mode="unknown"):
                order = self._fill.submit(command)
            metrics.fill_source_latency.observe(time.perf_counter() - fill_start, mode="unknown")

            self._order_count += 1
            self._apply_oms(order)
            self._idem.record_result(command.correlation_id, order)
            self._publish_success(order)

            metrics.orders_submitted.inc(mode="unknown")
            if order.status.name == "FILLED":
                metrics.orders_filled.inc(mode="unknown")
            metrics.order_latency.observe(time.perf_counter() - start, mode="unknown")
            return order
```
With:
```python
            with self._tracing.trace_risk_check():
                check = self._risk.check_order(command, self._risk_context())
            self._audit(check)
            if not getattr(check, "approved", False):
                self._on_risk_deny(command, check)
                self._idem.record_result(command.correlation_id, None)
                self._metrics.orders_rejected.inc(mode=self._mode, reason="risk")
                return None

            fill_start = time.perf_counter()
            with self._tracing.trace_fill_source_submit(mode=self._mode):
                order = self._fill.submit(command)
            self._metrics.fill_source_latency.observe(time.perf_counter() - fill_start, mode=self._mode)

            self._order_count += 1
            self._apply_oms(order)
            self._idem.record_result(command.correlation_id, order)
            self._publish_success(order)

            self._metrics.orders_submitted.inc(mode=self._mode)
            if order.status is OrderStatus.FILLED:
                self._metrics.orders_filled.inc(mode=self._mode)
            self._metrics.order_latency.observe(time.perf_counter() - start, mode=self._mode)
            return order
```
(Also fixed the `order.status.name == "FILLED"` string comparison to `order.status is OrderStatus.FILLED`, matching the enum-identity check already used elsewhere in this same file at `_apply_oms`.)

- [ ] **Step 8: Fix the `reconcile()` method's metrics calls**

Replace:
```python
                for d in drifts:
                    metrics.reconciliation_drifts.inc(kind=d.kind, severity=d.severity.name)
            duration_ms = int((time.perf_counter() - started) * 1000)
```
With:
```python
                for d in drifts:
                    self._metrics.reconciliation_drifts.inc(kind=d.kind, severity=d.severity.name)
            duration_ms = int((time.perf_counter() - started) * 1000)
```
And replace:
```python
        metrics.reconciliation_duration.observe(time.perf_counter() - started)
        return drifts
```
With:
```python
        self._metrics.reconciliation_duration.observe(time.perf_counter() - started)
        return drifts
```

- [ ] **Step 9: Fix `trip_kill_switch()`'s metrics call**

Replace:
```python
        metrics.kill_switch_active.set(1)
```
With:
```python
        self._metrics.kill_switch_active.set(1)
```

- [ ] **Step 10: Wire the real adapters in `runtime/factory.py`**

Replace the import block's end:
```python
from infrastructure.observability.audit import AuditSink
from runtime.execution_target import resolve_clock, resolve_fill_source
from runtime.runtime import Runtime
```
With:
```python
from infrastructure.observability.audit import AuditSink
from infrastructure.observability.metrics import metrics as _real_metrics
from infrastructure.observability.tracing import trace_fill_source_submit, trace_risk_check
from runtime.execution_target import resolve_clock, resolve_fill_source
from runtime.runtime import Runtime


class _RealTracing:
    """Adapts the module-level tracing functions to the TracingPort shape."""

    def trace_risk_check(self):
        return trace_risk_check()

    def trace_fill_source_submit(self, mode: str):
        return trace_fill_source_submit(mode)
```

Then replace the `ExecutionEngine(` construction:
```python
        engine = ExecutionEngine(
            fill_source=fill_source,
            risk_manager=risk,
            idempotency_guard=idem,
            order_store=order_store,
            position_store=cache,
            quote_store=cache,
            message_bus=bus,
            clock=clock,
            audit_sink=AuditSink(),
        )
```
With:
```python
        engine = ExecutionEngine(
            fill_source=fill_source,
            risk_manager=risk,
            idempotency_guard=idem,
            order_store=order_store,
            position_store=cache,
            quote_store=cache,
            message_bus=bus,
            clock=clock,
            audit_sink=AuditSink(),
            metrics=_real_metrics,
            tracing=_RealTracing(),
            execution_mode=config.environment.value,
        )
```

- [ ] **Step 11: Run the architecture gate**

Run: `PYTHONPATH=src python -m pytest tests/architecture/test_import_contract.py -q`
Expected: `18 passed` (was 16 passed / 2 failed before this task; both `execution_engine.py` and `fill_recorder.py` — the latter deleted in Task 7 — are now clean).

- [ ] **Step 12: Run the no-op-defaults regression test and the full execution/runtime suite**

Run: `PYTHONPATH=src python -m pytest tests/unit/application/test_execution.py tests/unit/runtime tests/component -q`
Expected: all pass, including the Step 3 test.

- [ ] **Step 13: Commit**

```bash
git add src/application/execution/protocols.py src/application/execution/execution_engine.py src/runtime/factory.py tests/unit/application/test_execution.py
git commit -m "fix: inject metrics/tracing into ExecutionEngine instead of importing infrastructure directly

Closes the application->infrastructure dependency-rule violation flagged by
tests/architecture/test_import_contract.py (previously 2 failing, now
green — fill_recorder.py's half of the violation was removed by deleting
the dead file in an earlier task). Follows the same optional-DI pattern
already used for audit_sink/message_bus/clock on this class. As a side
effect, every metrics/trace call now carries the real execution_mode
(REPLAY/BACKTEST/PAPER/LIVE) instead of the hardcoded 'unknown' string."
```

---

## Phase 4 — Collapse the broker-extension double-path

### Task 9: Delete pass-through `BrokerExtensions` wrapper classes

**Files:**
- Modify: `v2/src/plugins/brokers/dhan/gateway.py` (remove extension registration for the 3 pass-through classes)
- Modify: `v2/src/plugins/brokers/dhan/extensions.py` (remove `DhanSuperOrderExtension`, `DhanForeverOrderExtension`, `DhanCommonExtensions` — keep `DhanDepth20Extension`/`DhanDepth200Extension`, which wrap real streaming behavior, not gateway pass-throughs)
- Modify: `v2/src/plugins/brokers/upstox/gateway.py` (same)
- Modify: `v2/src/plugins/brokers/upstox/extensions.py` (remove `UpstoxForeverOrderExtension`, `UpstoxCommonExtensions` — keep `UpstoxDepth20Extension`/`UpstoxDepth30Extension`)
- Delete: `v2/tests/unit/plugins/brokers/test_dhan_extensions.py` tests for the removed classes (read the file first — if it tests ONLY the removed classes, delete the whole file; if it also tests the kept depth extensions, keep those test classes)
- Delete/modify: `v2/tests/unit/plugins/brokers/test_upstox_extensions.py` (same approach)

**Interfaces:** none — the flat `Gateway` methods (`place_super_order`, `cancel_super_order`, `modify_super_order`, `place_forever`, `modify_forever`, `cancel_forever`, `get_forever`, `kill_switch`, `status_kill_switch`, `fund_limits`, `margin_calculator`) are unchanged; only the redundant typed-wrapper access path (`gateway.extension(DhanSuperOrderExtension)` etc.) goes away.

- [ ] **Step 1: Re-confirm zero production callers of `.extension(Dhan...)` / `.extension(Upstox...)`**

Run from `v2/`:
```bash
grep -rn "\.extension(Dhan\|\.extension(Upstox" src tests --include="*.py"
```
Expected: hits only in `tests/unit/plugins/brokers/test_dhan_extensions.py` and `test_upstox_extensions.py`.

- [ ] **Step 2: Read `plugins/brokers/dhan/extensions.py` in full and remove the 3 pass-through classes**

Delete `DhanSuperOrderExtension`, `DhanForeverOrderExtension`, `DhanCommonExtensions` (each is a thin wrapper whose every method body is `return self._gateway.X(...)` — confirmed during the review). Keep `DhanDepth20Extension`/`DhanDepth200Extension` (these wrap real streaming subscription behavior via `BaseDepthExtension`, not a pass-through to an equivalent flat gateway method — no flat-gateway equivalent exists for them).

- [ ] **Step 3: Fix `DhanGateway.__init__`**

In `plugins/brokers/dhan/gateway.py`, remove these three lines from `__init__` (they register the now-deleted classes):
```python
        self.extensions.register(DhanSuperOrderExtension(self))
        self.extensions.register(DhanForeverOrderExtension(self))
        self.extensions.register(DhanCommonExtensions(self))
```
And remove `DhanSuperOrderExtension`, `DhanForeverOrderExtension`, `DhanCommonExtensions` from the `from plugins.brokers.dhan.extensions import (...)` import block at the top of the file, keeping `DhanDepth20Extension`, `DhanDepth200Extension`.

- [ ] **Step 4: Repeat Steps 2-3 for Upstox**

In `plugins/brokers/upstox/extensions.py`: remove `UpstoxForeverOrderExtension`, `UpstoxCommonExtensions`; keep `UpstoxDepth20Extension`, `UpstoxDepth30Extension`.
In `plugins/brokers/upstox/gateway.py`'s `__init__`: remove the corresponding `self.extensions.register(...)` calls and prune the import block the same way.

- [ ] **Step 5: Fix the two extension test files**

Read `test_dhan_extensions.py` and `test_upstox_extensions.py` in full. Delete every test class/function that constructs or asserts against `DhanSuperOrderExtension`/`DhanForeverOrderExtension`/`DhanCommonExtensions`/`UpstoxForeverOrderExtension`/`UpstoxCommonExtensions`. Keep any tests covering the depth extensions (`DhanDepth20Extension`, `DhanDepth200Extension`, `UpstoxDepth20Extension`, `UpstoxDepth30Extension`) — these classes are not being deleted.

- [ ] **Step 6: Run the affected test files**

Run: `PYTHONPATH=src python -m pytest tests/unit/plugins/brokers/test_dhan_extensions.py tests/unit/plugins/brokers/test_upstox_extensions.py tests/unit/plugins/test_dhan_broker.py tests/unit/plugins/test_upstox_broker.py -q`
Expected: all pass (the flat gateway methods these extensions used to wrap are untouched, so any test calling `gateway.place_super_order(...)` directly is unaffected).

- [ ] **Step 7: Run the full broker suite for regressions**

Run: `PYTHONPATH=src python -m pytest tests/unit/plugins/brokers -q`
Expected: no new failures vs. the pre-task baseline.

- [ ] **Step 8: Commit**

```bash
git add src/plugins/brokers/dhan/gateway.py src/plugins/brokers/dhan/extensions.py src/plugins/brokers/upstox/gateway.py src/plugins/brokers/upstox/extensions.py tests/unit/plugins/brokers/test_dhan_extensions.py tests/unit/plugins/brokers/test_upstox_extensions.py
git commit -m "chore: delete pass-through BrokerExtensions wrapper classes

DhanSuperOrderExtension/DhanForeverOrderExtension/DhanCommonExtensions and
their Upstox equivalents were confirmed to have zero production callers
(grep: only their own test files reference .extension(...)) and every
method body was a pure 'return self._gateway.X(...)' pass-through with no
independent behavior — a second, typed calling convention for operations
the flat Gateway methods already expose, not a reduction in Gateway's
surface area as the extension mechanism's docstring intends. The flat
Gateway methods (place_super_order, exit_all, etc.) are unchanged. Depth
extensions, which wrap real streaming behavior with no flat-gateway
equivalent, are kept."
```

---

## Phase 5 — Final verification

### Task 10: Full-suite regression run + architecture gate confirmation

**Files:** none — verification only.

- [ ] **Step 1: Run the full architecture test suite**

Run: `PYTHONPATH=src python -m pytest tests/architecture/ -q`
Expected: `22 passed` (0 failed — was 20 passed / 2 failed at the start of this plan).

- [ ] **Step 2: Run the full v2 test suite**

Run: `PYTHONPATH=src python -m pytest -q 2>&1 | tail -40`
Expected: no failures beyond the single pre-existing, unrelated `test_dhan_history_daily_columnar` tz bug documented in `context/progress-tracker.md` (predates this plan entirely — not introduced or touched by any task above).

- [ ] **Step 3: Confirm net line-count reduction**

Run: `git log --stat <first-commit-of-this-plan>..HEAD | tail -5`
Expected: net deletions substantially exceed net insertions (this plan deletes ~8 source files and their dedicated tests, and only adds DI plumbing + 2 regression tests in Task 4/8).

- [ ] **Step 4: Update `context/progress-tracker.md`**

Append an entry under "Current Phase" summarizing: which files were deleted, the parity/e2e test repair (with the root-cause explanation — stale `ExecutionEngine` constructor signature — so a future session doesn't rediscover this from scratch), the import-contract gate going green, and the extension consolidation. Follow the existing entries' format/verbosity in that file.

- [ ] **Step 5: Final commit**

```bash
git add context/progress-tracker.md
git commit -m "docs: record v2 dead-code elimination + OMS test repair in progress tracker"
```

---

## Explicitly deferred (not in this plan — flagged, not silently dropped)

- **Reconnecting `StrategyEngine`/`FeaturePipeline`/`ReplayEngine`/`BacktestEngine` to `RuntimeFactory`** (the useful half of the now-deleted `RuntimeBuilder`): real, working code, but wiring it into the live composition root requires CLI/UX design decisions (how should `tradex backtest`/`tradex paper` actually invoke it — bar source, date range args?) that are out of scope for a corrective cleanup plan. `PaperTradingEngine`/`LiveTradingEngine` in `application/analytics/engines.py` are empty stub classes (constructor-only, no `run()` method) with the same problem, one level worse. Recommend a separate brainstorming session before planning this.
- **Deciding whether Dhan's real `exit_all()` vs. Upstox's kill-switch-emulated `exit_all()` semantic mismatch needs a formal capability marker** — flagged in the review (finding F10/C7), not mechanical enough for this plan.
- **Wiring `WsReconnectManager` → `ExecutionEngine.reconcile()`** and **adding `BrokerHealthMonitor`** — both are net-new small components, not deletions/consolidations; belongs in its own plan.
