# v3 Coverage Report

Branch-coverage snapshot of the v3 clean-room SDK (`v3/src/tradex_v3`), generated
by running the full test suite with `pytest-cov` + `coverage`.

## How to reproduce

```bash
cd v3
PYTHONPATH=src python -m pytest tests/ \
  --cov=src/tradex_v3 --cov-branch \
  --cov-report=term-missing \
  --cov-report=html:/tmp/v3-htmlcov \
  --cov-report=json:/tmp/v3-coverage.json
```

Reports: terminal `term-missing`, browsable HTML in `/tmp/v3-htmlcov/`.

> **Update:** the interface/infra/fill-sources gaps are now closed too.
> `interface/cli.py` 53% → **94%**, `interface/api.py` 66% → **100%** (real
> loopback HTTP round-trip through `serve_forever`), `infra/message_log.py`
> 64% → **95%**, `infra/bus.py` 77% → **97%**, `execution/fill_sources.py`
> 76% → **94%**. The contract tests caught and fixed **two real production
> bugs**: (1) `SQLiteMessageLog.read()` generated invalid SQL (`WHERE` after
> `ORDER BY`) whenever `start`/`end` filters were used; (2) `EventBus.replay()`
> re-appended replayed messages into the log it was reading, causing an
> infinite feedback loop on live in-memory logs — fixed by extracting
> `_deliver()` so replay never re-logs. New suites: `test_fill_sources_edges.py`,
> `test_interface_branches.py`, `test_infra_log_bus.py`.
>
> **Update 2:** the sdk/infra/execution residual gaps are closed too.
> `sdk/session.py` 83% → **92%** (capability-gate + lifecycle edges),
> `infra/streaming.py` 79% → **100%**, `runtime/health.py` 85% → **100%**,
> `analytics/volatility.py` 73% → **100%**, `execution/engine.py` 83% → **99%**
> (kill-switch, reconcile positions, idempotency release-on-error),
> `execution/reconciliation.py` → **100%**. New suites: `test_sdk_session_edges.py`,
> `test_infra_stream_health.py`, `test_execution_engine_edges.py`.

## Totals (branch coverage)

| Metric | Covered | Total | Coverage |
|---|---|---|---|
| Statements (lines) | 3264 | 3384 | **96%** |
| Branches | 596 | 662 | **90%** |
| Overall (coverage.py combined) | — | — | **95%** |

> The overall 95% is coverage.py's *combined* line+branch rate. The per-package
> table below reports statement-only line % and branch % separately. The fresh
> run had 3,384 statements, 120 missed lines, 662 branches, and 66 partial
> branches in the terminal report. The package rows intentionally exclude the
> four top-level statements in `tradex_v3/__init__.py`; those are included in
> the TOTAL row.

## Per-package snapshot

| Package | Stmts | Miss | Line % | Branches | BrPart | Branch % |
|---|---|---|---|---|---|---|
| adapters | 136 | 12 | 91% | 30 | 6 | 80% |
| analytics | 225 | 5 | 98% | 66 | 5 | 92% |
| brokers | 329 | 24 | 93% | 34 | 6 | 82% |
| config | 81 | 2 | 98% | 16 | 1 | 94% |
| datalake | 128 | 5 | 96% | 34 | 5 | 85% |
| domain | 759 | 19 | 97% | 142 | 8 | 94% |
| execution | 477 | 10 | 98% | 114 | 7 | 94% |
| infra | 520 | 19 | 96% | 104 | 14 | 87% |
| interface | 134 | 5 | 96% | 24 | 2 | 92% |
| replay | 70 | 1 | 99% | 14 | 3 | 79% |
| runtime | 160 | 0 | 100% | 22 | 0 | 100% |
| sdk | 232 | 10 | 96% | 34 | 9 | 74% |
| strategy | 129 | 8 | 94% | 28 | 0 | 100% |
| **TOTAL** | **3384** | **120** | **96%** | **662** | **66** | **90%** |

## Untested-branch hotspots (priority order)

> Percentages quoted here are coverage.py's reported (combined) rates for each
> file; the statement-only line rate is slightly higher.

### ~~1. `domain/market.py` — 47% lines, 65 missing~~ RESOLVED
Closed by `tests/contracts/test_historical_series.py` (20 tests): the lazy-import
conversions (guard + stub happy paths for to_dataframe/to_polars/to_arrow),
`resample()`/`_bucketize()`, `slice()`, `window()`, `rolling()`/`_aggregate()`,
`indicator()`/`_sma()`, `indicators()` chaining, and the `stream()` error branch.
Now **100% lines / 100% branches**. The contract tests also caught a real bug:
`_bucketize`/`_aggregate` emitted `OHLC.high`/`low` as raw `Decimal` instead of
`Price` — fixed in `domain/market.py` (the `.value` accessors would have raised
`AttributeError` on resampled/rolled candles).

### ~~2. `domain/value_objects.py`~~ mostly RESOLVED (77% -> 92%)
`InstrumentId.parse()` edge cases (incl. a real bug: the canonical `str()` of a
Future `NFO:NIFTY:20260730:FUT` was mis-parsed as a Decimal strike and raised
`ValueError` — fixed in `InstrumentId.parse`), `Price`/`Quantity`/`Money` type
guards, and `display_symbol`/`__str__` formatting. Remaining: a few serialization
`from_dict` fallback branches in `serialization.py` (95%).

### ~~3. `analytics/engine.py` — 59% lines, 3 missing branches~~ RESOLVED
All five `report()` branches (`max_drawdown`, `sharpe`, `realized_vol`, `win_rate`,
`advance_decline`), the unknown-indicator / unknown-report `CapabilityNotSupportedError`
branches, and `indicators()` chaining are covered — now **100% lines / branches**.

### ~~4. `interface/cli.py` (53%) + `interface/api.py` (66%)~~ RESOLVED
Closed by `tests/contracts/test_interface_branches.py` (16 tests): CLI command
dispatch (`quote`/`order`/`scanner`/`health`, KeyError + generic-exception paths)
and the HTTP request-handler branches (`/health/live`, `/health/ready` RUNNING vs
ERROR, 404, 405, default-aggregate construction + live clock check, and a real
loopback HTTP GET through `serve_forever`). Now **cli.py 94% / api.py 100%**; the
unblockable daemon-thread cleanup line is excluded with an inline coverage pragma.

### ~~5. `infra/message_log.py` — 64% lines, 4 missing branches~~ RESOLVED
Closed by `tests/contracts/test_infra_log_bus.py` (9 tests): `_serialize`/
`_deserialize` variants, InMemory + SQLite range/session/clear filters, and bus
publish-with-log / replay / type-mismatch / inactive-cancel. Now **message_log.py
95%, bus.py 97%**. Caught + fixed two real bugs: invalid SQL ordering in
`SQLiteMessageLog.read()` with filters, and the `EventBus.replay()` feedback loop.

### ~~6. `execution/fill_sources.py` — 76% lines, 7 missing branches~~ RESOLVED
Closed by `tests/contracts/test_fill_sources_edges.py` (10 tests): `PaperFillSource`
with an order-returning gateway and `place_order` fallback, missing-method
TypeError, gateway `cancel`, `BrokerFillSource` Order-return + no-adapter
ValueError, `ReplayFillSource` str-key record/from-mapping. Now **94%**.
`execution/engine.py` is now **99%**; the only remaining item is one partial
kill-switch activation branch when the optional risk collaborator has no
activation hook.

### ~~7. `domain/serialization.py` — 82% lines, 14 missing branches~~ mostly RESOLVED (95%)
Generic `to_dict`/`from_dict` coercion (tuple/list/dict/Enum/UUID/date, nested
dataclasses, `__type__` marker resolution + foreign-marker rejection) and the
`to_dict` unsupported-type error are now covered. A few `_coerce` fallbacks remain.

### ~~8. `domain/entities.py` — 0% (7 statements, dead)~~ DELETED
The dead re-export hub had zero importers (verified by code search; `tradex_v3`
and `tradex_v3.domain` import the canonical modules directly). Deleted — the
`Bar`/`MarketDepth` aliases it carried are unused. Suite stays green.

### ~~9. `sdk/session.py` — 83% lines, 6 missing branches~~ mostly RESOLVED (92%)
Closed by `tests/contracts/test_sdk_session_edges.py` and
`test_followup_execution_session.py`: fail-closed `_broker_capabilities`
(no-attribute + None), str order-id coercion, cancel/modify and STOP-type gates,
StreamService orders/positions/portfolio-stream/close, AnalyticsService
indicator/indicators, ScannerService.top, all service accessors before READY and
after STOPPED, start-without-broker, close-closes-backend, and float-strike option.
Remaining gaps are provider-specific Market/Portfolio/Extension method paths and
one capability-map branch that is intentionally outside the typed `OrderType`
contract.

### ~~10. `infra/streaming.py` (79%) + `runtime/health.py` (85%) + `analytics/volatility.py` (73%)~~ RESOLVED
Closed by `tests/contracts/test_infra_stream_health.py`: streaming reconnect
across all kinds + unsubscribe pool + stale-handle suppression; health
stopped-bus ERROR, cache snapshot counts, clock-error branch, empty-aggregate
RUNNING, `is_ready()`; realized-vol single/two-point guards. All now **100%**.

### ~~11. `runtime/metrics.py` (72%) + `config/loader.py` (70%) + `strategy/engine.py` (70%)~~ RESOLVED
Closed by `tests/contracts/test_followup_runtime_strategy.py`: gauge/histogram
wrappers and label-compatible calls, missing/invalid/non-object config files and
nested sections, plus StrategyEngine fill/event/start/stop/no-op routing. Fresh
coverage is **metrics 100%**, **loader 100%**, and **strategy engine 100%**.

### 12. Pending edge coverage wave — substantially closed
`tests/contracts/test_pending_edges.py` adds scanner empty/error/tie behavior,
indicator and option boundary cases, atomic wire registration, rate-limit/retry/
circuit-breaker/transport/token failures, datalake empty/MCP surfaces, and
variadic serialization. The fresh run raises combined coverage from **94% to
95%**, with notable target results: scanner **92%**, indicators **93%**, options
**100%**, reports **92%**, wire remains **80%**, datalake catalog/MCP **91%/100%**,
infra rate-limit **97%**, circuit breaker **91%**, retry **92%**, token lifecycle
**96%**, and transport **85%**.

## Fully covered (100%) — no action needed

`runtime/startup.py` (boot, thanks to the WS-O smoke suite), `replay/engine.py`,
`execution/fees.py`, `domain/strategy.py`, `domain/market.py`, `domain/options.py`,
`analytics/engine.py`, `analytics/breadth.py`, `analytics/orderflow.py`,
`analytics/probability.py`, `analytics/ranking.py`, `analytics/volume_profile.py`,
`datalake/quality.py`, `datalake/source_selection.py`, `domain/enums.py`,
`domain/errors.py`, `domain/execution.py`, `adapters/protocols.py`,
`adapters/capabilities.py`, `strategy/protocols.py`, `sdk/streaming.py`,
`execution/order_manager.py`, `infra/idempotency.py`, `runtime/calendar.py`.

## Fresh target coverage and recommended next wave

The followup waves added 25 contract tests across
`test_followup_runtime_strategy.py`, `test_followup_execution_session.py`, and
`test_pending_edges.py`. The fresh full-suite run reports:

| Target | Line coverage | Remaining |
|---|---:|---|
| `runtime/metrics.py` | **100%** | none |
| `config/loader.py` | **100%** | none |
| `strategy/engine.py` | **100%** | none |
| `execution/engine.py` | **99%** | one partial optional risk activation branch |
| `sdk/session.py` | **92%** | provider-specific service paths |

Next highest-ROI coverage targets are now:

1. Adapter wire mapping (`adapters/wire.py` 80%) and provider-specific Dhan,
   Upstox, and Paper edge paths.
2. Residual domain serialization/value-object branches and datalake catalog error
   paths.
3. `infra/transport.py` (85%) and the remaining provider-auth/network failure
   matrix, which needs integration or controlled fault-injection evidence.
4. Remaining analytics/report and scanner branches where additional behavioral
   cases are justified.

These are coverage improvements, not missing feature-parity rows: all F1–F28 and
N1–N14 rows remain green in `docs/feature-parity.md`.
