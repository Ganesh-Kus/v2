# 09 — Multi-Agent TDD Execution Plan (v3, clean-room, feature parity vs src)

> **Status:** governing execution plan for completing v3.
> **Binds to:** [05-framework-sdk-design.md](05-framework-sdk-design.md) (FDS contract),
> [08-api-decisions.md](08-api-decisions.md) (ratified decisions),
> [07-implementation-plan-based-on-spec.md](07-implementation-plan-based-on-spec.md) (phase gates).
>
> This plan answers the question: *how do a parallel team of agents finish v3 using TDD, inside the
> v3 tree only, with zero code reuse from the legacy `src/` tree, while still reaching feature
> parity (functional + non-functional) against what `src/` already implements?*
>
> **Status note (2026-08-01):** The implementation workstreams below are complete and
> reconciled against `docs/feature-parity.md`, the full v3 contract suite, Ruff,
> compileall, and import-linter. Their historical checkboxes are marked `[x]`.
> Deployment, production approval, and rollback remain separate release activities.

---

## 1. Goals and hard constraints

### 1.1 Goals
- Complete the v3 implementation **end-to-end** (full scope: domain, SDK, adapters, runtime,
  execution, scanner/strategy, analytics, datalake, replay/backtest, interfaces).
- **TDD-first**: every behavior starts as a failing contract test; no production code without a
  red test.
- **Parallel multi-agent execution**: independent workstreams run concurrently; coordination
  happens through frozen interfaces and contract tests, not through shared mutable code.
- **Clean-room feature parity vs `src/`**: v3 must implement the *same* functional and
  non-functional features the legacy tree has (the inventory in §4 is derived from `src/`), but
  must **reimplement them from scratch** inside `v3/`.

### 1.2 Hard constraints (non-negotiable)
1. **v3-only scope.** No file outside `v3/` is created, edited, or deleted. The plan, the code,
   and the tests all live under `v3/`.
2. **Zero imports from outside v3.** No module under `v3/src/` may import `src.*`, `application.*`,
   `domain.*` (legacy), `infrastructure.*`, `plugins.*`, or any other non-v3 package. The only
   allowed third-party imports are stdlib, `dataclasses`, and the dependencies declared for v3
   itself (serialization policy per [08](08-api-decisions.md) D-10).
3. **Zero code copy.** Reimplementation means *rewriting*, not `cp`-ing files or porting bodies
   verbatim. The v3 object model is the FDS ([05](05-framework-sdk-design.md)), not the legacy model.
4. **TDD gate.** A workstream's contract tests must fail before implementation starts in that
   workstream, and the same tests must pass before it reports done.
5. **Import-linter enforcement.** v3 adds an import rule: `forbidden_imports` from the legacy
   namespaces and absolute-path confinement (`v3/src` may only import within `v3/src`).
6. **Interface freeze.** Once a contract is frozen in [05](05-framework-sdk-design.md) and
   [08](08-api-decisions.md), parallel workstreams depend on it and must not change it unilaterally.

---

## 2. How the multi-agent team runs

Each workstream (§6) is owned by **one agent** with a distinct concern. Agents run in parallel
when their dependencies are satisfied. The coordinator (lead agent) owns the frozen contract set,
the integration gates, and conflict resolution.

```text
Coordinator (freezes 05/08 contracts, owns gates)
   │
   ├── WS-A  Domain layer           wave 1 (foundation — no deps)
   │
   ├── WS-B  SDK services           ─┐
   ├── WS-C  Adapter contracts      ─┤  wave 2 — all depend only on WS-A
   ├── WS-G  Analytics + Datalake   ─┘
   │
   ├── WS-D  Non-functional layer   (needs C)            ─┐
   ├── WS-F  Scanner + Strategy     (needs A+B)          ─┤  wave 3
   ├── WS-H  Replay + Backtest      (needs A+C)          ─┘
   │
   ├── WS-E  Execution + OMS        (needs B+D)          ─┐
   ├── WS-I  Paper adapter          (needs C+D)          ─┤  wave 4
   ├── WS-J  Dhan adapter           (needs C+D)          ─┤
   ├── WS-K  Upstox adapter         (needs C+D)          ─┘
   │
   ├── WS-L  Runtime + safety       (needs B+C+D+E)      wave 5
   ├── WS-M  Interfaces (CLI/API)   (needs B+L)          wave 6
   │
   └── WS-N  Parity + regression    (needs everything)   wave 7
```

### 2.1 Agent communication rules
- Agents never edit a frozen contract file. They only *read* it.
- Cross-workstream needs are expressed as **new failing contract tests** against the frozen
  interface, never as ad-hoc changes to another agent's module.
- Every agent commits only when its own suite is green (`red → green → refactor → commit`).
- The coordinator runs the integration gates (§8) after each wave and resolves interface drift.

---

## 3. TDD workflow per workstream

1. **Freeze the interface** — copy the ratified signature from 05/08 into a `Protocol`/dataclass.
2. **Write the failing contract test** in `v3/tests/contracts/<workstream>/`.
3. **Run and confirm red** (fail because the production type doesn't exist).
4. **Implement the minimal production code** in `v3/src/tradex_v3/...`.
5. **Run and confirm green**.
6. **Refactor** — run `ruff`, `mypy` (if configured for v3), `compileall`.
7. **Commit** with a message naming the contract test it satisfies.

Production code and test code are written by the *same* agent per workstream — parallelization is
across workstreams, not across red/green within one workstream (a single agent's edits must stay
atomic).

---

## 4. Feature inventory (clean-room parity target vs `src/`)

This inventory is derived by scanning the legacy tree. v3 implements every row **fresh**, with the
FDS object model, inside `v3/`. It is the acceptance checklist for "zero parity" = *feature
parity with zero code reuse*.

### 4.1 Functional features

| # | Feature | Legacy reference (inventory only) | v3 contract |
|---|---|---|---|
| F1 | Canonical `InstrumentId` + symbol normalization | `src/domain/symbols.py`, `value_objects` | [06](06-instrument-identity-and-symbol-mapping.md) |
| F2 | `Instrument` hierarchy (Equity/Future/Option/Index/Currency/Commodity) | `src/domain/entities` | 05 §3/§6 |
| F3 | Quote / Depth / OHLC / Candle / HistoricalSeries | `src/domain/entities`, `application/analytics` | 05 §6.1/§6.2/§6.8 |
| F4 | OptionChain / Expiry / OptionPair | Dhan/Upstox option adapters | 05 §6.3–§6.5 |
| F5 | OrderRequest / Order / OrderReceipt / Fill / lifecycle state machine | `src/domain/entities`, `src/application/oms/order_manager.py` | 05 §6.7, §7.3 |
| F6 | Position / PortfolioSnapshot / AccountSnapshot | `src/application/oms/position_manager.py`, `snapshotter.py` | 05 §6.8 |
| F7 | MarketService (quote/ltp/depth/history/option_chain/search, batch quote/LTP) | `src/domain/ports/broker_adapter.py` | 05 §5.2 |
| F8 | TradeService (place/cancel/modify/get/orderbook) | same | 05 §5.3 |
| F9 | PortfolioService (positions/holdings/account/portfolio) | same | 05 §5.4 |
| F10 | ScannerService + ScannerDefinition + Condition + ScannerResult | `src/application/analytics/suite/scanner.py`, `ranking.py` | 05 §5.5/§6.6, D-12 |
| F11 | Strategy API (Signal, StrategyContext, strategy engine) | `src/application/strategy/strategy_engine.py`, `buy_and_hold.py` | 05 §3, P-5 |
| F12 | Execution engine (idempotency, risk gate, fill sources) | `src/application/execution/execution_engine.py`, `fill_sources.py` | 07 Phase 6 |
| F13 | OMS (position/order management, trading cache, snapshot) | `src/application/oms/*` | 07 Phase 6 |
| F14 | Streaming (StreamService, WS reconnect, order/portfolio streams) | `src/plugins/brokers/*/streaming.py`, `common/ws_reconnect.py` | 05 §5.1, P-2 |
| F15 | Analytics suite (indicators, volatility, options/futures, reports, breadth, volume profile, walk-forward, sector, fundamentals, probability, orderflow, ranking) | `src/application/analytics/suite/*` | 05 §5.1, P-2 |
| F16 | Datalake (catalog, quality, source selection, MCP server) | `src/datalake/*` | 07 Phase 5 |
| F17 | Replay + Backtest engines (deterministic, mode parity) | `src/runtime/*`, replay/backtest tests | 07 Phase 9 |
| F18 | Paper adapter (in-memory simulation) | `src/plugins/brokers/paper/*` | 02 broker capabilities |
| F19 | Dhan adapter (orders, options, streaming, depth feed, future chain, batch market data, eDIS, super/forever/slice) | `src/plugins/brokers/dhan/*` | 02 capability matrix |
| F20 | Upstox adapter (orders, options, streaming, portfolio stream, future chain, batch market data, news/fundamentals) | `src/plugins/brokers/upstox/*` | 02 capability matrix |
| F21 | Interfaces: CLI, HTTP API, health endpoint | `src/interface/*`, `src/tradex/cli.py` | 07 Phase 8 |
| F22 | Config: schema, loader, environment | `src/config/*` | 07 Phase 8 |
| F23 | Event bus + message log (publish/subscribe, replayable log) | `src/infrastructure/message_bus/*`, `message_log.py` | 05 §7, 03 |
| F24 | Fee calculator + pricing services | `src/domain/services/fee_calculator.py`, `pricing.py` | 07 Phase 6 |
| F25 | Reconciliation engine | `src/application/reconciliation/*` | 07 Phase 6 |
| F26 | Exchange calendar (NSE holidays/sessions) | `src/plugins/exchanges/nse/calendar.py` | 07 Phase 8 |
| F27 | TUI + diagnostics (interactive console, connection probe) | `src/interface/tui/*`, `src/tradex/node.py`, `check_connection.py` | 07 Phase 8 |
| F28 | Datalake corporate actions | `src/datalake/corporate_actions.py` | 07 Phase 5 |

### 4.2 Non-functional features

| # | Feature | Legacy reference (inventory only) | v3 contract |
|---|---|---|---|
| N1 | Typed error model (`SDKError` + subclasses) | `src/shared/errors.py` | 05 §8, D-8 |
| N2 | Token lifecycle: `ensure_token(force_refresh, rejected_token)`, durable state, generation-aware refresh | `src/plugins/brokers/common/token_lifecycle.py`, dhan/upstox `auth.py` | 04 §2.2 |
| N3 | Token broadcast + background refresh scheduler | same | 04 §2.2 |
| N4 | Rate limiting: bucket limiter, 429 cooldown, per-bucket min interval | `src/plugins/brokers/common/rate_limit.py`, `capabilities.py` | 04 §2.3 |
| N5 | Retry: exponential backoff + jitter, safe-vs-write classification, retryable statuses | `src/plugins/brokers/common/retry.py`, `transport.py` | 04 §2.4 |
| N6 | Circuit breaker | `src/plugins/brokers/common/circuit_breaker.py` | 04 §2.4 |
| N7 | HTTP + WS transport with auth-refresh-on-401 and 401-once policy | `src/plugins/brokers/common/transport.py`, `http_client.py` | 04 |
| N8 | Idempotency (correlation id, order dedupe) | `src/runtime/idempotency.py`, `infrastructure/idempotency/guard.py` | 04 §2.1, 01 §7.3 |
| N9 | Kill switch + live-order gating (disabled by default) | `src/application/risk/*`, `runtime/startup.py` | 04 §2.5 |
| N10 | Startup/shutdown lifecycle, fail-closed boot, env freeze | `src/runtime/startup.py`, `infrastructure/component/base.py` | 03 |
| N11 | Health checks + metrics + audit + tracing | `src/infrastructure/observability/*` | 04 §3 |
| N12 | Serialization (`to_dict`/`from_dict` on all domain objects) | legacy value objects | D-10 |
| N13 | Thread-safety rules (immutable snapshots, locked token state) | legacy token/bus | D-10, 05 §12 |
| N14 | Capability model + `CapabilityNotSupportedError` gating | `src/domain/capabilities`, `src/domain/ports/broker_adapter.py` | 02, D-8 |

---

## 5. Package layout (v3-only)

```text
v3/src/tradex_v3/
├── __init__.py
├── domain/          # WS-A  (entities, value_objects, enums, errors)
├── sdk/             # WS-B  (session, services, return types)
├── adapters/        # WS-C  (protocols, capabilities, wire mapping)
├── infra/           # WS-D  (token, rate limit, retry, breaker, idempotency, transport, event bus + message log)
├── execution/       # WS-E  (execution engine, oms, fill sources)
├── strategy/        # WS-F  (scanner, strategy engine)
├── analytics/       # WS-G  (indicators, reports, datalake)
├── replay/          # WS-H  (replay + backtest engines)
├── brokers/
│   ├── paper/       # WS-I
│   ├── dhan/        # WS-J
│   └── upstox/      # WS-K
├── runtime/         # WS-L  (startup, factory, config, lifecycle)
└── interface/       # WS-M  (cli, api)

v3/tests/
├── contracts/       # frozen contract suites (one dir per workstream)
├── unit/
├── integration/
└── parity/
```

No module under `v3/src/tradex_v3/` may import a module that lives outside `v3/src/tradex_v3/`.

---

## 6. Workstreams (agents) — TDD task list

### Phase 0 — Freeze contracts (coordinator, sequential, prerequisite)

**Deliverable:** the contract-test skeleton for every public type in 05/08, the import-linter rule, and the feature-parity checklist.
- [x] Add `v3/import-linter` config (in `v3/pyproject.toml`) forbidding legacy namespaces (`src`, `application`, `infrastructure`, `plugins`, legacy `domain`) and enforcing absolute confinement to `v3/src`.
- [x] Create `v3/docs/feature-parity.md` — the running tick-off checklist of §4 rows (F1–F28, N1–N14); no row may be marked N/A (see §7).
- [x] Write contract tests (red) for: `InstrumentId`, all `Instrument` subclasses, `Quote`, `Depth`, `OHLC`, `Candle`, `HistoricalSeries`, `OptionChain`/`Expiry`/`OptionPair`, `OrderRequest`, `Order`, `OrderReceipt`, `Fill`, `Position`, `PortfolioSnapshot`, `AccountSnapshot`, `ScannerResult`, `Condition`, `ScannerDefinition`, `Signal`, `StrategyContext`, `ProviderMetadata`.
- [x] Write contract tests (red) for service method signatures in 05 §5 and the error model in 05 §8.
- **Exit:** coordinator freezes; all later workstreams depend on these files.

### WS-A — Domain layer
**Dependencies:** Phase 0. **Owns:** `domain/`.
- [x] `InstrumentId` (canonical, parse/serialize) — red tests for normalization, aliases, futures/options, equality/hash.
- [x] Instrument hierarchy + `InstrumentMeta` (05 §3/§6) — red tests for construction and inheritance.
- [x] Value objects: `Price`, `Quantity`, `Money`, `Timeframe`, `CorrelationId`, `OrderId`, `AccountId`.
- [x] Market/analytics objects: `Quote`, `Depth`, `OHLC`, `Candle`, `HistoricalSeries` (incl. `to_dataframe/to_polars/to_arrow/resample/slice/rolling/indicator/window/stream` — D-5).
- [x] Options: `OptionChain` (`expiries()`, `expiry(date)`), `Expiry` (`atm/otm/itm`), `OptionPair` (D-2, D-3).
- [x] Execution objects: `OrderRequest`, `Order` + state-machine transitions, `OrderReceipt`, `Fill`, `Position`, `PortfolioSnapshot`, `AccountSnapshot`.
- [x] Error model (`SDKError` + 7 subclasses, D-8) and serialization (`to_dict`/`from_dict`, D-10).
- **Exit:** `pytest v3/tests/contracts/test_domain*` green; no broker imports.

### WS-B — SDK services
**Dependencies:** Phase 0, WS-A. **Owns:** `sdk/`.
- [x] `TradingSession` (market/trade/portfolio/scanner/stream/analytics/extension/close + instrument factories) — red tests per 05 §5.1.
- [x] `MarketService`, `TradeService`, `PortfolioService`, `ScannerService` — red tests per 05 §5.2–§5.5; capability-loud errors (D-8), no `hasattr` fallbacks, no silent `[]`.
- [x] `StreamService`, `AnalyticsService`, `ExtensionService` method sets (ratify P-2/P-3 first, then test).
- **Exit:** service contract tests green against a stub broker.

### WS-C — Adapter contracts + capabilities
**Dependencies:** Phase 0, WS-A. **Owns:** `adapters/`.
- [x] `BrokerAdapter` protocol (orders, portfolio, market data, instruments, capabilities) per 02/05 — red tests.
- [x] `BrokerCapabilities` dataclass (full matrix from 02 §3) — red tests for flags.
- [x] Wire-mapping boundary: canonical `InstrumentId` ↔ broker-native keys (06 §9 `WireAdapter` contract) — red tests for reversibility and collision rejection.
- **Exit:** adapter protocol contract tests green; no legacy payload types.

### WS-D — Non-functional layer
**Dependencies:** WS-C. **Owns:** `infra/`.
- [x] Token lifecycle: `TokenLifecyclePort`, generation-aware `ensure_token(rejected_token=...)`, durable state file, `TokenBroadcast`, `TokenRefreshScheduler` (N2/N3) — red tests for stale-401 reuse, 401-once, broadcast isolation.
- [x] Rate limiter: bucket limiter, 429 cooldown, per-bucket min interval (N4).
- [x] Retry: backoff + jitter, safe-vs-write classification, retryable statuses (N5).
- [x] Circuit breaker (N6) and transport with auth-refresh-on-401 (N7).
- [x] Idempotency guard (N8).
- [x] Event bus + message log (F23) — publish/subscribe, replayable log, subscriber isolation — red tests per 03/05 §7.
- **Exit:** non-functional contract tests green; no live credentials or network in tests.

### WS-E — Execution + OMS
**Dependencies:** WS-B, WS-D. **Owns:** `execution/`.
- [x] Execution engine: risk gate, idempotency, fill sources (F12) — red tests for order lifecycle, rejections, correlation id dedupe.
- [x] OMS: position manager (weighted avg, realized/unrealized PnL), order manager, trading cache, snapshot (F13) — red tests per 07 Phase 6.
- **Exit:** execution contract tests green.

### WS-F — Scanner + Strategy
**Dependencies:** WS-A, WS-B. **Owns:** `strategy/`.
- [x] `ScannerService.run()/top()` with `Condition` evaluation and ranking (F10) — red tests for scoring, ranking, `indicator_values`, `matched_conditions`.
- [x] `Signal`, `StrategyContext`, strategy engine + buy-and-hold example (F11, P-5) — red tests.
- **Exit:** scanner/strategy contract tests green.

### WS-G — Analytics + Datalake
**Dependencies:** WS-A. **Owns:** `analytics/` + `datalake/` (may run as two parallel agents — they share no dependency beyond WS-A).
- [x] Indicators, volatility, options/futures helpers, reports (F15).
- [x] Datalake catalog, quality engine, source selection, MCP server (F16).
- **Exit:** analytics/datalake contract tests green.

### WS-H — Replay + Backtest
**Dependencies:** WS-A, WS-C. **Owns:** `replay/`.
- [x] Replay engine: deterministic event stream from historical series (F17) — red tests for timestamp simulation and determinism.
- [x] Backtest engine: strategy over replayed stream, metrics (F17).
- **Exit:** replay/backtest contract tests green.

### WS-I / WS-J / WS-K — Paper, Dhan, Upstox adapters
**Dependencies:** WS-C, WS-D. **Owns:** `brokers/{paper,dhan,upstox}/`.
- [x] **Paper:** in-memory market simulation, paper order execution, no network (F18).
- [x] **Dhan:** market/trade/portfolio adapters, options + depth feed, eDIS, super/forever/slice, capability flags per 02 (F19).
- [x] **Upstox:** market/trade/portfolio adapters, options, streaming + portfolio stream, news/fundamentals, capability flags per 02 (F20).
- **Exit:** each adapter satisfies the frozen `BrokerAdapter` protocol contract; capability matrix is truthful (02 §8).

### WS-L — Runtime + safety
**Dependencies:** WS-B, WS-C, WS-D, WS-E. **Owns:** `runtime/`, `config/`.
- [x] Session lifecycle state machine (`NEW→…→STOPPED`) with service-call gating (05 §7.1) — red tests.
- [x] Startup boot: fail-closed LIVE auth gate, env freeze, non-fatal warmup continuation (N10, 03).
- [x] Kill switch + live-order gating disabled by default (N9).
- [x] Health checks, metrics, audit (N11).
- **Exit:** runtime safety contract tests green.

### WS-M — Interfaces
**Dependencies:** WS-B, WS-L. **Owns:** `interface/`.
- [x] CLI (session, quote, order, scanner commands) (F21).
- [x] HTTP API + health endpoint (F21) — red tests with a test client.
- [x] Config schema/loader/environment (F22).
- **Exit:** interface contract tests green.

### WS-N — Parity + regression (final wave)
**Dependencies:** all. **Owns:** `tests/parity/`, `tests/integration/`.
- [x] Cross-provider contract suite: Dhan/Upstox/Paper/Replay return identical types (07 Phase 9).
- [x] Live-order gating regression; token/rate-limit/retry behavior regression (N-features).
- [x] Clean-room lint: assert zero legacy imports across `v3/src`.
- **Exit:** full v3 suite green; feature inventory §4 fully ticked.

---

## 7. Feature-inventory tick-off rule

Every feature row in §4 must be ticked exactly once, by naming the workstream + contract test
file in the running `v3/docs/feature-parity.md` checklist (created in Phase 0). The coordinator
owns this file. A row is "done" only when its contract test is green and the production code
lives under `v3/src/tradex_v3/`. **No row may be ticked as "N/A"** — if the legacy tree
implements it, v3 reimplements it (zero parity = feature parity). F23–F28 extend the legacy
surface beyond the FDS object model; their contract shapes are ratified when their workstream
starts (WS-G for F28, WS-E for F24/F25, WS-D for F23, WS-L for F26, WS-M for F27).

---

## 8. Integration gates (run after each wave)

```bash
cd v3
python -m compileall -q src tests                                   # 1. compiles
pytest -q tests/contracts tests/unit                                # 2. contracts + unit green
ruff check src tests                                                # 3. lint clean
python -m importlinter lint                                         # 4. no legacy imports, confined to v3/src
git diff --check                                                    # 5. no whitespace errors
```

The coordinator runs gates after every wave. Wave order (matching §2's dependency graph):

```text
Phase 0 (freeze) → wave 1 [WS-A]
                → wave 2 [WS-B, WS-C, WS-G]
                → wave 3 [WS-D, WS-F, WS-H]
                → wave 4 [WS-E, WS-I, WS-J, WS-K]
                → wave 5 [WS-L]
                → wave 6 [WS-M]
                → wave 7 [WS-N]
```

WS-A runs alone in wave 1 because WS-B, WS-C, and WS-G all depend on its domain types. WS-E
intentionally starts a wave later than WS-D because it depends on WS-D's non-functional layer.
A workstream is *not* complete until its suite passes and gates 1–4 hold for the whole tree.

---

## 9. Definition of done (v3 complete)

1. Every §4 functional (F1–F28) and non-functional (N1–N14) row is ticked in
   `v3/docs/feature-parity.md` with a green contract test.
2. The FDS [05](05-framework-sdk-design.md) §11 acceptance criteria all hold.
3. Every decision in [08](08-api-decisions.md) (D-1…D-13) is implemented; P-1…P-5 are ratified or
   closed.
4. Zero imports from outside `v3/src` (gate 4 enforced).
5. Dhan/Upstox/Paper/Replay pass the same contract suite (WS-N).
6. Full v3 test suite green; no file outside `v3/` modified.
