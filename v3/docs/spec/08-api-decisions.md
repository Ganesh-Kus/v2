# API Decisions Register

This document ratifies the API decisions for the v3 SDK. It exists so that every public-object
question in the [Framework Design Specification](05-framework-sdk-design.md) §12 has a written,
traceable answer — and so implementers stop inventing APIs as they go.

Each decision is recorded as:

- **D-<n>** — identifier
- **Status** — `RATIFIED` (locked) or `PENDING` (needs owner sign-off)
- **Question** — the FDS question being answered
- **Decision** — the ratified answer
- **Rationale** — why
- **Impact** — what code must conform

---

## D-1 Service ownership: session-owned services

- **Status:** RATIFIED
- **Question:** Who owns `MarketService`, `TradeService`, etc.? (FDS example: `call.trade.buy()` on an `Option`)
- **Decision:** Services are owned by `TradingSession`, not by `Instrument`/`Option`. `Instrument`
  and its subclasses are passive, immutable value objects. `Option.quote()`/`Option.trade` are
  **not** part of the contract.
- **Rationale:** Passive instruments keep the domain layer free of runtime wiring, serialize
  cleanly, and avoid circular dependencies (`Instrument -> service -> broker -> Instrument`).
  Ergonomic per-instrument access is provided by session factories + service calls:
  `session.trade().place_order(...)`.
- **Impact:** `session.market()`/`trade()`/`portfolio()` are the only entry points. Instrument
  factories (`session.equity(...)`, `session.option(...)`) create value objects only. This is a
  deliberate deviation from the pasted FDS example; documented here so it is a decision, not drift.

## D-2 `OptionChain.expiries()` is a method

- **Status:** RATIFIED
- **Question:** `chain.expiries()` vs `chain.expiries` attribute vs `expiries_list()`.
- **Provider precondition:** the shared `option_chain(underlying, expiry=None)` slot remains optional for providers that can discover expiries (for example Dhan). Paper does not claim option-chain capability and raises `CapabilityNotSupportedError`. Upstox requires an explicit expiry and raises typed `CapabilityNotSupportedError` before connection or network work when it is omitted.

- **Decision:** `expiries()` is a method returning `list[Expiry]`; `expiry(date)` returns
  `Expiry | None` (deviation from the FDS's bare `-> Expiry`: `None` when the requested date is
  not in the chain). No public `expiries` attribute and no `expiries_list()` method.
- **Rationale:** Matches the FDS spelling (`chain.expiries()`), avoids attribute/method collision,
  and keeps `OptionChain` a thin immutable value object.
- **Impact:** The old spec draft's `expiries_list()` is removed. The `expiries` attribute idea is dropped.

## D-3 Expiry strike selection returns pairs, single offset allowed

- **Status:** RATIFIED
- **Question:** What do `Expiry.atm()/otm()/itm()` return — single `Option` or `OptionPair`?
- **Decision:**
  - `atm(offset=0) -> OptionPair`; positive `offset` moves toward ITM (call-side) strikes, negative toward OTM.
  - `otm(strikes=5) -> list[OptionPair]` (nearest-strike first).
  - `itm(strikes=5) -> list[OptionPair]` (nearest-strike first).
- **Rationale:** Options are traded as pairs in strategy code (straddles, spreads); returning
  `OptionPair` preserves call/put symmetry and strike metadata. Offset in `atm()` gives the
  FDS-style `atm(+1)`/`atm(-2)` access while keeping one return type.
- **Impact:** No method returns a bare `Option` from `Expiry`. Single-leg access is `pair.call` / `pair.put`.

## D-4 Quote always carries OHLC + Depth slots

- **Status:** RATIFIED
- **Question:** Does `Quote` include `ohlc` and `depth`?
- **Decision:** Yes — `ohlc: OHLC | None` and `depth: Depth | None` are fields on `Quote`.
  They may be `None` when the provider does not expose them.
- **Rationale:** A single `quote()` call should return a complete market snapshot (FDS fields:
  instrument, bid, ask, ltp, volume, timestamp, ohlc, depth, exchange, provider, metadata)
  instead of forcing separate `depth()` calls.
- **Impact:** `depth()` remains a separate convenience method; `Quote.depth` mirrors it when available.

## D-5 HistoricalSeries is the only history return type

- **Status:** RATIFIED
- **Question:** Should `history()` return pandas/`list[Candle]`/`HistoricalSeries`?
- **Decision:** `history()` returns `HistoricalSeries`. Raw `list[Candle]` and raw pandas are never
  public return types. Conversion methods (`to_dataframe`, `to_polars`, `to_arrow`) are the only
  escape hatches.
- **Rationale:** The framework must never lock itself to pandas (FDS). A single canonical series
  type supports resample/slice/rolling/indicator/stream uniformly across providers and replay.
- **Impact:** The v3 skeleton's `history() -> list[Any]` is a contract violation and must change.

## D-6 ScannerResult includes indicator_values

- **Status:** RATIFIED
- **Question:** Does `ScannerResult` carry per-condition indicator values?
- **Decision:** Yes — `indicator_values: dict[str, float]` is a required field, alongside
  `instrument`, `score`, `matched_conditions`, `rank`, `metadata`.
- **Rationale:** Scanners rank, score, explain, and filter (FDS). `indicator_values` lets
  strategies see *why* a result scored the way it did.
- **Impact:** `scanner.run()`/`top()` must produce these five fields; `RankItem` is removed as a dead name.

## D-7 Timeframe naming and consolidation

- **Status:** RATIFIED
- **Question:** `Timeframe` (lowercase f) vs `TimeFrame`; enum vs dataclass?
- **Decision:** Canonical public type is `Timeframe`, a single `StrEnum` with values
  `"1m", "5m", "15m", "1h", "1d", "1w"`. The skeleton's duplicate `TimeFrame` (enum) and
  `TimeFrame` (value object) must be consolidated into this one enum before implementation.
- **Rationale:** One canonical timeframe type for both API parameters and serialization; the
  duplicated types in the skeleton create ambiguity (see review finding).
- **Impact:** All signatures use `Timeframe`. `value_objects.TimeFrame` is deleted; `enums.TimeFrame`
  is renamed `Timeframe`.

## D-8 Error model is capability-loud

- **Status:** RATIFIED
- **Question:** What happens when a provider lacks a feature?
- **Decision:** Public services raise `CapabilityNotSupportedError` (subclass of `SDKError`).
  Silent `[]` returns and bare `NotImplementedError` are prohibited in public methods.
- **Rationale:** Fail loudly (FDS §10); silent empty results hide missing capability and corrupt
  strategy decisions.
- **Impact:** Replace every `hasattr(broker, ...)` fallback returning `[]`/`NotImplementedError`
  in the skeleton with capability-gated typed errors.

## D-9 Sync-first public API

- **Status:** RATIFIED
- **Question:** Are public service methods `async` or sync?
- **Decision:** Public SDK methods are synchronous by default. Async variants, if introduced,
  are opt-in names (`aquote`, `ahistory`) and never change return semantics.
- **Rationale:** Strategy and scanner code is simplest with blocking calls; the v3 skeleton and
  legacy adapters are sync. Async threading can be added without changing the object model.
- **Impact:** No public signature contains `async def` in the v3 contract.

## D-10 Domain objects are frozen and JSON-serializable

- **Status:** RATIFIED
- **Question:** Mutability and serialization rules for domain objects?
- **Decision:** All domain objects are `@dataclass(frozen=True)` and implement
  `to_dict()`/`from_dict()` for JSON round-trips. `Order` status changes via a transition method,
  not field writes. Objects are comparable/hashable by value; snapshot objects are safe to pass
  between threads.
- **Rationale:** FDS §12 answers — immutable, serializable, comparable, thread-safe snapshots;
  explicit lifecycle for runtime objects.
- **Impact:** Every domain dataclass must add `to_dict`/`from_dict`; `Order` needs a state-machine transition API.

---

## D-11 Skeleton renames ratified (MarketDepth -> Depth, Bar -> Candle, Quote.instrument_id -> instrument)

- **Status:** RATIFIED
- **Question:** The v3 skeleton exposes `MarketDepth`, `Bar`, and `Quote.instrument_id`; the FDS
  spec names are `Depth`, `Candle`, and `Quote.instrument`. Are these renames ratified?
- **Decision:** Yes. Public names are `Depth`, `Candle`, and `Quote.instrument` (an `Instrument`
  value, not an id). Skeleton names are implementation details to be migrated.
- **Rationale:** The FDS defines `Depth` and `Candle`; `Quote.instrument` matches the FDS's
  `instrument: Instrument` field and D-1's passive-instrument model.
- **Impact:** `MarketDepth` -> `Depth`, `Bar` -> `Candle`, and `Quote.instrument_id` ->
  `Quote.instrument` during implementation. No decision entry means a rename is drift, not intent.

## D-12 Condition type for scanner definitions

- **Status:** RATIFIED
- **Question:** What type do `ScannerDefinition.conditions` contain? (Original draft used `list[Any]`.)
- **Decision:** `Condition` — a frozen dataclass with `name`, `params: dict[str, Any]`,
  `operator: str`, and `threshold: float | int | None` (see 05 §6.8). No `Any` in public contracts.
- **Rationale:** Scanner conditions need a stable, serializable shape so `ScannerResult` can explain
  why a result matched (`matched_conditions`) and `indicator_values` can be compared against
  `threshold`. A bare `Any` reintroduces the exact drift the FDS review eliminated.
- **Impact:** `ScannerDefinition.conditions: list[Condition]`; scanner adapter implementations
  translate provider/indicator evaluation into `Condition` instances. The evaluation engine schema
  is finalized in Phase 7, but the public type is locked here.

## D-13 AccountSnapshot contract migration

- **Status:** RATIFIED
- **Question:** The skeleton's `AccountSnapshot` uses `account_id: Any` and float fields; the
  spec (05 §6.8) uses `AccountId` and `Money | None`. Which is the contract?
- **Decision:** The spec version (`account_id: AccountId`, `balance/margin/equity: Money | None`)
  is the contract. The skeleton's `Any`/`float` fields are a stub to be migrated.
- **Rationale:** Consistency with the typed value-object model (`Money` everywhere) and the
  no-`Any` rule in public contracts.
- **Impact:** `PortfolioService.get_account() -> AccountSnapshot` uses typed fields; skeleton
  `session.py` `AccountSnapshot` is updated during implementation and re-exported from
  `tradex_v3/__init__.py` (currently missing from `__all__`).

## D-14 OrderStatus reconciliation (resolves P-1)

- **Status:** RATIFIED
- **Question:** Skeleton `OrderStatus.SUBMITTED`/`UNKNOWN` vs the ratified lifecycle
  `NEW -> PENDING -> ACK -> PARTIALLY_FILLED -> FILLED -> CANCELLED -> REJECTED` (P-1).
- **Decision:** The canonical chain is `NEW -> PENDING -> ACK -> PARTIALLY_FILLED -> FILLED`
  (`CANCELLED`/`REJECTED` terminal). `SUBMITTED` is a pre-ACK alias used by `OrderReceipt`
  (legal exits: `PARTIALLY_FILLED`/`FILLED`/`CANCELLED`); `UNKNOWN` is a terminal error state
  with no outgoing transitions. Implemented in `domain/execution.py` `_LEGAL_TRANSITIONS`.
- **Rationale:** The receipt is emitted before the broker ACK, so it needs a distinct
  pre-ACK status; `UNKNOWN` records unmappable broker statuses without pretending progress.
- **Impact:** No public code transitions through `SUBMITTED` as a lifecycle step; it appears
  only in `OrderReceipt`. `UNKNOWN` never transitions.

## D-15 StreamService + AnalyticsService method sets (resolves P-2)

- **Status:** RATIFIED
- **Question:** What methods do `StreamService` and `AnalyticsService` expose (P-2)?
- **Decision:**
  - `StreamService`: `subscribe_quotes(instruments, handler) -> StreamSubscription`,
    `subscribe_orders(handler) -> StreamSubscription`,
    `subscribe_positions(handler) -> StreamSubscription` (gated on
    `supports_portfolio_stream`), `unsubscribe(subscription) -> None`, `close() -> None`.
    All sync (D-9). `StreamService` delegates to an injectable `StreamBackend`; when no
    backend is bound, calls raise `CapabilityNotSupportedError` (D-8).
  - `AnalyticsService`: `indicator(series, name, **params) -> HistoricalSeries`,
    `indicators(series, names, **params) -> HistoricalSeries`, `report(name, series, **params)
    -> dict[str, Any]`. Delegates to an injectable `AnalyticsEngine`; no engine bound =>
    `CapabilityNotSupportedError`. Indicator output replaces the close of the trailing
    `len(values)` candles of the input series.
- **Rationale:** Live streams and analytics are opt-in runtime capabilities, so their absence
  must fail loudly rather than silently no-op. Engine/backend injection keeps WS-B (SDK
  shell) independent of WS-G (analytics/datalake implementations) — both depend only on WS-A.
- **Impact:** `TradingSession` accepts optional `stream_backend`/`analytics_engine`/`scanner_engine`;
  WS-G implements `analytics/engine.py` conforming to the `AnalyticsEngine` protocol.

## D-16 ExtensionService contract (resolves P-3)

- **Status:** RATIFIED
- **Question:** What does `ExtensionService` expose for capability-exposed broker features
  such as super-order, forever-order, slice-order, eDIS (P-3)?
- **Decision:**
  - `super_order(request: OrderRequest) -> OrderReceipt` — gated on `supports_super_order`. For Dhan, `OrderRequest.target_price` and `OrderRequest.stop_loss_price` are required, with optional `trailing_jump`; omission is rejected before any provider call because the frozen request cannot safely infer two distinct protective legs. Protective prices must be side-aware: BUY requires `stop_loss_price < price < target_price`; SELL requires `target_price < price < stop_loss_price`.
  - `forever_order(request: OrderRequest) -> OrderReceipt` — gated on `supports_forever_order`.
  - `slice_order(request: OrderRequest, slices: int, interval: timedelta | None = None)
    -> list[OrderReceipt]` — gated on `supports_slice_order`.
  - `edis(request: OrderRequest) -> OrderReceipt` — gated on `supports_edis`.
  Each gates on the broker `BrokerCapabilities` flag first and raises
  `CapabilityNotSupportedError` before any broker call when the flag is false (D-8).
  Delegation targets are the `ExtensionAdapter` protocol methods
  (`submit_super_order`/`submit_forever_order`/`submit_slice_order`/`submit_edis`).
- **Rationale:** These are broker-specific surfaces; capability flags from 02 §3/§4 are the
  single gate, and the typed `ExtensionAdapter` protocol keeps the delegation non-hasattr.
- **Impact:** `ExtensionAdapter` protocol lives in `adapters/protocols.py`; broker plugins
  implement it only when their capability matrix claims the feature.

## D-17 Session lifecycle + service gating

- **Status:** RATIFIED
- **Question:** How are FDS §7.1 session states and the "refuses service calls outside
  READY/RUNNING" rule implemented?
- **Decision:** `SessionState` StrEnum with `NEW -> CONFIGURED -> INITIALIZED -> READY ->
  RUNNING -> STOPPING -> STOPPED`; transitions are one-way and enforced by
  `TradingSession._transition` (illegal moves raise `SessionStateError`). `start()` moves
  `NEW -> READY` with fail-closed checks (no broker bound => `SessionStateError`) and calls
  `broker.connect()`. The seven service accessors (`market/trade/portfolio/scanner/stream/
  analytics/extension`) raise `SessionStateError` unless `state in {READY, RUNNING}`.
  Instrument factories are pure value constructors (D-1) and are allowed in any state.
  `close()` -> `STOPPING` -> `STOPPED` and closes the stream backend before the broker.
- **Rationale:** Safe-by-default runtime (03); factories need no runtime wiring.
- **Impact:** `SessionState` lives in `sdk/session.py`; WS-L extends boot with auth/env gates.

## D-18 Execution engine + OMS contracts (F12/F13)

- **Status:** RATIFIED
- **Question:** What are the ``ExecutionEngine`` and OMS contracts (F12/F13)?
- **Decision:**
  - ``execution.trading_cache.TradingCache`` — in-memory orders/positions/quotes keyed
    by ``OrderId``/``InstrumentId``, with ``snapshot()``/``restore()`` (F13).
  - ``execution.order_manager.OrderManager`` — drives the FDS §7.3 state machine:
    ``create_pending`` (PENDING) → ``apply_ack`` (ACK) → ``apply_fill``
    (PARTIALLY_FILLED or FILLED; over-fill raises ``OrderRejectedError``).
    ``apply_cancel``/``apply_reject``/``apply_unknown``; a missing order raises
    ``KeyError``. Broker acks land in ``ACK`` (PENDING→ACK is the legal v3
    transition); ``SUBMITTED`` remains a receipt-only alias (D-14) and is never
    reached from PENDING as an Order status.
  - ``execution.position_manager.PositionManager`` — weighted average on open /
    same-side increase; realized PnL on reduce/flip (fill price vs avg); operates
    from a ``Fill`` or a filled ``Order``; results stored in the cache keyed by
    instrument (F6/F13).
  - ``execution.fill_sources`` — ``FillSource`` protocol ``submit(OrderRequest) ->
    Order``, ``cancel(OrderId)``. ``SimulatedFillSource`` (immediate FILLED at LIMIT
    price or injected fill price; a MARKET request without any price raises),
    ``PaperFillSource`` (gateway or simulate), ``BrokerFillSource`` (ack shell in
    ACK; never invents FILLED from an ack id alone — real-money safety),
    ``ReplayFillSource`` (recorded fills keyed by correlation id).
  - ``execution.engine.ExecutionEngine`` — single order spine (F12): idempotency
    (correlation-id dedupe via ``IdempotencyGuard``) → risk gate (deny raises
    ``OrderRejectedError``; the fill source is never invoked) → fill → OMS (order
    store upsert; position apply on FILLED). ``submit(OrderRequest) ->
    OrderReceipt``, ``cancel(order_id)``, ``get_order(order_id)``, optional
    ``trip_kill_switch``. ``idempotency_guard``/``order_store`` default to
    in-process implementations; ``position_manager``/``message_bus`` default to
    no-ops. ``risk_manager`` is injectable and when ``None`` NO risk gate runs
    (fail-open by default) — WS-L must wire the real risk manager before any
    live use.
- **Rationale:** One spine for all modes (sim/paper/live/replay) mirrors the legacy
  engine, while the v3 typed error model replaces legacy ``ValueError``/``None``
  paths (D-8).
- **Impact:** ``execution/`` package; WS-I/J/K adapters feed ``BrokerFillSource``;
  WS-L wires risk + bus.

## D-19 Fee calculator + pricing services (F24)

- **Status:** RATIFIED
- **Question:** What do the fee/pricing services (F24) expose?
- **Decision:**
  - ``execution.fees.FeeBreakdown`` — frozen ``stt``/``brokerage``/``exchange``/
    ``gst`` Decimals plus a ``total`` property.
  - ``execution.fees.FeeCalculator`` — ``equity_delivery(*, side, price,
    quantity) -> FeeBreakdown`` and ``equity_intraday(*, side, price, quantity)
    -> FeeBreakdown``. Indian equity-cash rates: STT 0.1% on delivery sells,
    0.025% on intraday sells (0 on buys); brokerage 0.03% capped at ₹20 per
    order; NSE txn charge 0.00345%; GST 18% on (brokerage + exchange). All
    values quantized to 2dp ``ROUND_HALF_UP``.
  - ``execution.fees.PricingService`` — ``vwap(prices, quantities) -> Decimal``
    (raises ``ValueError`` on empty/mismatched input) and
    ``slippage_bps(expected_price, fill_price) -> Decimal`` (raises
    ``ValueError`` on a zero expected price).
- **Rationale:** Pure Decimal math, no I/O — parity with the legacy
  ``src/domain/services/fee_calculator.py`` and ``pricing.py``.
- **Impact:** ``execution/`` package; WS-E is the only owner.

## D-20 Reconciliation engine (F25)

- **Status:** RATIFIED
- **Question:** What does the reconciliation engine (F25) expose?
- **Decision:**
  - ``execution.reconciliation.DriftSeverity`` (StrEnum ``LOW``/``MEDIUM``/
    ``HIGH``) and ``DriftItem(kind, key, severity, reason, local=None,
    remote=None)``.
  - ``execution.reconciliation.ReconciliationEngine`` — side-effect free
    comparators, each returning ``list[DriftItem]``:
    ``compare_orders(local, broker, *, price_tolerance=0.01)`` (missing on
    either side → HIGH; quantity/filled_quantity mismatch → HIGH; price drift →
    MEDIUM; status lag → LOW), ``compare_positions(local, broker, *,
    price_tolerance=0.01)`` (missing → HIGH; quantity mismatch → HIGH;
    avg_price drift → MEDIUM), ``compare_funds(local: Account, broker: Account,
    *, money_tolerance=0.01)`` (balance mismatch → HIGH; equity drift → MEDIUM).
  - ``ExecutionEngine.reconcile(*, broker_orders=None, broker_positions=None,
    local_positions=None) -> list[DriftItem]`` compares the engine order store
    (and an optional injected position cache) against broker snapshots.
- **Rationale:** Parity with ``src/domain/reconciliation/engine.py``; the engine
  wiring matches the legacy ``ExecutionEngine.reconcile``.
- **Impact:** ``execution/`` package; WS-N runs cross-provider reconcile
  regressions.

## D-21 Paper broker adapter (F18)

- **Status:** RATIFIED
- **Question:** What does the paper broker adapter (F18) expose?
- **Decision:** ``brokers/paper.PaperBroker`` implements the frozen
  ``BrokerAdapter`` protocol (runtime-checkable) with ``capabilities =
  paper_capabilities()`` (truthful, conservative). In-memory simulation:
  - lifecycle ``connect()``/``close()`` with a connected gate (loud when
    disconnected);
  - immediate auto-fill: LIMIT fills at the request price; MARKET fills at the
    tape LTP set via ``set_quote(instrument, ltp)``; a MARKET order with no
    tape quote raises ``ValueError``;
  - ``auto_fill=False`` mode yields ACK orders so ``cancel_order``/
    ``modify_order`` flows are exercisable (cancel/modify on auto-filled orders
    raise ``OrderRejectedError`` via the frozen state machine);
  - positions are projected through the execution ``PositionManager`` over an
    internal ``TradingCache``; a cash ledger honours ``starting_cash``;
  - ``history`` returns an empty ``HistoricalSeries`` (no historical tape),
    ``get_option_chain`` raises ``CapabilityNotSupportedError`` (paper claims
    no option chain, D-8), ``search`` scans the tape, ``load_instruments`` is a
    documented no-op.
  ``PaperBroker`` is deliberately NOT an ``ExtensionAdapter``.
  End-to-end: usable directly by ``TradingSession`` and by
  ``ExecutionEngine`` through ``BrokerFillSource``.
- **Rationale:** Parity with the legacy PaperGateway/PaperConnection; typed,
  capability-loud failures per D-8.
- **Impact:** ``brokers/paper/``; WS-N runs the cross-provider parity suite.

## D-22 Infra layer — event bus, message log, non-functional guards (F23, N2-N8)

- **Status:** RATIFIED
- **Question:** What do the WS-D infrastructure surfaces expose (F23 event bus + message
  log; N2/N3 token lifecycle; N4 rate limit; N5 retry; N6 circuit breaker; N7 transport;
  N8 idempotency)?
- **Decision:** ``infra/`` package, clean-room parity with the legacy
  ``infrastructure/`` + ``plugins/brokers/common/`` surfaces:
  - ``infra.bus.EventBus`` — ``subscribe(msg_type, handler) -> Subscription``,
    ``unsubscribe(subscription)``, ``publish(message)`` with per-subscriber isolation
    (a handler exception never breaks other subscribers; it is reported via an
    injectable ``on_error`` callback), ``stop()``, and optional ``replay(log)``.
  - ``infra.message_log.MessageLog`` protocol + ``InMemoryMessageLog`` and
    ``SQLiteMessageLog`` — ``append(message)``, ``read(start=None, end=None)
    -> Iterator[object]``, ``read_session(session_id)``, ``clear()``, ``close()``.
    Messages serialize via their ``to_dict()`` (D-10); ``read`` returns
    ``MessageEnvelope(timestamp, message)`` wrappers.
  - ``infra.rate_limit`` — ``RateLimitConfig``, ``TokenBucketRateLimiter``
    (``acquire(tokens=1, timeout=None) -> bool``, ``trigger_cooldown()``,
    ``reduce_rate(factor)``), ``RollingWindowCounter``, ``MultiBucketRateLimiter``.
  - ``infra.retry`` — ``RetryConfig(max_attempts, base_delay, max_delay, jitter)``,
    ``retryable(method)`` safe-vs-write classification, ``RetryExhaustedError``.
  - ``infra.circuit_breaker`` — ``CircuitState`` (CLOSED/OPEN/HALF_OPEN),
    ``CircuitBreakerConfig``, ``CircuitBreakerOpenError``, ``CircuitBreaker``
    (``request(...)`` fails fast while OPEN, resets after cooldown).
  - ``infra.token_lifecycle`` — ``TokenLifecyclePort`` protocol
    (``ensure_token(*, force_refresh=False, rejected_token=None) -> str``,
    ``current() -> str``), ``TokenBroadcast`` (register/broadcast), and
    ``TokenRefreshScheduler`` (background thread; ``start()``/``stop()``;
    generation-aware: a rejected token may only mint when it is the current
    durable generation).
  - ``infra.idempotency.IdempotencyGuard`` protocol + ``MemoryIdempotencyGuard``
    (already exercised by the execution engine, D-18).
- **Rationale:** Non-functional parity rows N2-N8 + F23; typed failures per D-8;
  no live credentials or network in tests.
- **Impact:** ``infra/`` package; WS-H replay uses the message log; WS-L health
  checks the bus.

## D-23 Strategy + scanner engines (F10/F11)

- **Status:** RATIFIED
- **Question:** What do the scanner and strategy engines (WS-F) expose?
- **Decision:** ``strategy/`` package:
  - ``strategy.scanner.ScannerEngine`` — ``run(definition) -> list[ScannerResult]``
    and ``top(definition, limit=20) -> list[ScannerResult]`` (D-6/D-12). For each
    instrument in the universe it fetches a default D1 window via an injectable
    market-data provider, computes the named indicator values (reusing
    ``analytics.engine.AnalyticsEngine``), evaluates each ``Condition``
    (``indicator_values[name] <operator> threshold``), and builds
    ``ScannerResult`` with ``score`` (matched/total ratio), ``matched_conditions``,
    ``indicator_values``, and ``rank`` (1-based, highest score first).
    ``top()`` truncates the ranked list to ``limit``.
  - ``strategy.protocols.Strategy`` protocol — ``on_start(event)``,
    ``on_stop(event)``, ``on_bar(candle, features=None)``, ``on_quote(quote)``,
    ``on_fill(fill)``, ``on_event(event)``, ``strategy_id`` attribute.
  - ``strategy.engine.StrategyEngine`` — ``register(strategy)``,
    ``unregister(strategy_id)``, ``on_bar/on_quote/on_fill/on_event`` fan-out,
    ``emit_order(request)`` (delegates to an injectable order callback),
    ``start_strategy(strategy_id)``/``stop_strategy(strategy_id)``.
  - ``strategy.buy_and_hold.BuyAndHold`` — example strategy: buys once on the
    first bar close (LIMIT) via the order callback.
- **Rationale:** Parity with legacy ``application/strategy/*`` and
  ``application/analytics/suite/scanner.py``; P-5 resolved here.
- **Impact:** ``strategy/`` package; WS-B ``ScannerService`` already delegates
  to an injectable engine.

## D-24 Replay + backtest engines (F17)

- **Status:** RATIFIED
- **Question:** What do the replay and backtest engines (WS-H) expose?
- **Decision:** ``replay/`` package:
  - ``replay.engine.ReplayEngine`` — deterministic event replay over a
    ``MessageLog``: ``run(start=None, end=None) -> int`` reads enveloped
    messages in timestamp order and dispatches each to the bus; returns the
    count replayed. Determinism contract: same log + same range yields the same
    sequence every run.
  - ``replay.backtest.BacktestResult`` — ``bars_processed: int``,
    ``orders_placed: int``, ``fills: int``, ``final_cash: Decimal``,
    ``realized_pnl: Decimal``.
  - ``replay.backtest.BacktestEngine`` — ``run(bars, strategy=None) ->
    BacktestResult``: advances a ``FakeClock`` per bar, feeds candles to the
    strategy, routes emitted orders through the ``ExecutionEngine`` with a
    ``SimulatedFillSource``, and records fills/cash via a ``TradingCache`` +
    ``PositionManager``.
- **Rationale:** Parity with legacy ``application/analytics/engines.py``
  (ReplayEngine/BacktestEngine) and the replay/backtest mode tests.
- **Impact:** ``replay/`` package.

## D-25 Runtime + safety layer (F22, F26, N9-N11)

- **Status:** RATIFIED
- **Question:** What do the runtime/config/observability surfaces (WS-L) expose?
- **Decision:** ``runtime/`` + ``config/`` packages:
  - ``config.schema`` — frozen dataclass config tree (``AppConfig`` with
    ``environment``, ``broker``, ``risk``, ``logging``, ``observability``
    sections; ``RiskConfig`` carries ``kill_switch_default``); ``config.loader``
    (``load_config(path) -> AppConfig`` from JSON/YAML via stdlib json) and
    ``config.env`` (``from_env(prefix="TRADEX_")`` with explicit allowlist,
    fail-closed on unknown keys).
  - ``runtime.calendar.NSETradingCalendar`` — ``is_trading_day(date) -> bool``
    (weekends + configurable holiday set; default NSE holidays).
  - ``runtime.health`` — ``HealthCheck`` protocol, ``ComponentHealth``
    (component_id/state/details), ``AggregateHealthCheck`` (worst-state
    aggregation); concrete checks for bus + trading cache + clock.
  - ``runtime.metrics.MetricsRegistry`` — counters/gauges/histograms with a
    ``_NoOpMetric`` fallback when prometheus is absent (stdlib-only).
  - ``runtime.startup`` — fail-closed boot: ``boot(config) -> RuntimeContext``
    raises ``SDKError`` unless the environment is one of the allowlist
    (``PAPER``/``SANDBOX``/``LIVE``) and LIVE requires an explicit
    ``live_enabled=True`` flag (N9); ``RuntimeContext`` holds the session,
    engine, bus, and calendar.
- **Rationale:** Parity with legacy ``config/*``, ``runtime/*``,
  ``infrastructure/observability/*``, and the NSE calendar.
- **Impact:** ``runtime/`` + ``config/`` packages; WS-M interfaces consume the
  runtime context and health checks.

## D-26 Interface layer — CLI, HTTP API, TUI diagnostics (F21, F27)

- **Status:** RATIFIED
- **Question:** What do the CLI/API/TUI surfaces (WS-M) expose?
- **Decision:** ``interface/`` package (stdlib-only, no FastAPI dependency):
  - ``interface.cli`` — ``run_cli(argv) -> int`` with ``quote``, ``order``
    (place/cancel), ``scanner``, and ``health`` subcommands over a
    ``RuntimeContext``; argparse-based.
  - ``interface.api.HealthApp`` — minimal stdlib HTTP health server:
    ``request(method, path) -> (status, bytes)`` with ``/health/live`` (always
    200) and ``/health/ready`` (aggregate health; 503 when not ready) plus
    ``serve_forever(host, port)`` and ``shutdown()`` via ``http.server``;
    shutdown is idempotent when no server is running.
  - ``interface.tui`` — ``diagnose(runtime) -> dict[str, object]`` connectivity
    probe (broker connected, session state, order/position counts) and a
    minimal ``render_status(runtime) -> str`` console summary.
- **Rationale:** Parity with legacy ``interface/*`` and ``src/tradex/*``; stdlib
  keeps the clean-room dependency policy (D-10).
- **Impact:** ``interface/`` package.

## D-27/D-28 Dhan + Upstox adapter surfaces (F19/F20)

- **Status:** RATIFIED
- **Question:** What do the Dhan/Upstox adapters expose (F19/F20)?
- **Decision:** ``brokers/dhan.py`` + ``brokers/upstox.py`` implement the frozen
  ``BrokerAdapter`` protocol with truthful ``dhan_capabilities()`` /
  ``upstox_capabilities()`` and are ``ExtensionAdapter`` instances (D-16).
  Without a transport/credentials they are capability-loud: market-data and
  order methods raise ``BrokerUnavailableError`` (not connected) while
  ``capabilities``, ``load_instruments``, and wire mapping remain usable.
  ``load_instruments`` registers the canonical instrument universe into an
  ``InstrumentRegistry``. Both adapters are constructed with an optional
  ``transport``-like ``Any`` and ``wire`` mapping; contract tests assert
  protocol conformance, truthful capability flags, extension-method presence,
  and loud failures when no transport is bound.
- **Rationale:** WS-J/K exit criterion is protocol conformance + truthful
  capabilities (02 §8) with no live credentials in tests.
- **Impact:** ``brokers/dhan.py``, ``brokers/upstox.py``.

## Resolved historical items

- **P-4 — RESOLVED:** Instrument subclass extensions, including `Option.right`, are implemented
  in `domain/instruments.py` and covered by the domain/options contracts.
- **P-5 — PARTIALLY RESOLVED:** `Signal`, `Condition`, `ScannerDefinition`, and `ScannerResult`
  baseline schemas are implemented in `domain/strategy.py`; the strategy engine, scanner engine,
  and WS-F contracts cover their committed synchronous behavior. `StrategyContext.session` remains
  intentionally typed as `Any` to keep the domain package independent of the SDK runtime; a future
  typed protocol boundary is still open.

No currently open API decision blocks the v3 contract-complete checkpoint. Production parity
limitations remain tracked separately in `feature-parity.md` and are not silently promoted to
contract parity.

## How to use this register

1. Before implementing any public object, confirm its questions are answered in §12 of the FDS
   and referenced by a decision here.
2. New API surface requires a new D-entry (RATIFIED) before code is written.
3. Deviating from a RATIFIED decision requires a new decision, not a silent code change.
