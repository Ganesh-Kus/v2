# Feature-parity checklist (v3 vs legacy `src/`)

Governed by [09-multi-agent-tdd-execution-plan.md](spec/09-multi-agent-tdd-execution-plan.md) §7.
A row is *contract-complete* only when its contract test is green and the production
code lives under `v3/src/tradex_v3/`. No row may be marked N/A. New rows require a
D-entry in [08-api-decisions.md](spec/08-api-decisions.md).

The `[x]` status below is intentionally limited to **contract parity**: the v3 API,
types, and bounded contract behavior exist and are green. It does **not** by itself
claim that every legacy v2 edge case, provider extension, durability guarantee, or
production operation has been reproduced.

Legend: `[ ]` = not started, `[~]` = in progress, `[x]` = contract-complete.
For the separate v2 audit, use:

- `B` — bounded behavioral parity demonstrated by v3 tests for the documented scope;
- `C` — contract parity only; deeper v2 behavior remains partial or unaudited;
- `P` — production parity independently verified against v2 operational behavior;
- `U` — not established.

## Functional features

| Row | Feature | Owner WS | Status | Contract test |
|---|---|---|---|---|
| F1 | Canonical `InstrumentId` + symbol normalization | WS-A | [x] | `tests/contracts/test_domain_contract.py` |
| F2 | Instrument hierarchy (Equity/Future/Option/Index/Currency/Commodity) | WS-A | [x] | `tests/contracts/test_domain_contract.py` |
| F3 | Quote / Depth / OHLC / Candle / HistoricalSeries | WS-A | [x] | `tests/contracts/test_domain_contract.py` |
| F4 | OptionChain / Expiry / OptionPair | WS-A | [x] | `tests/contracts/test_domain_contract.py` |
| F5 | OrderRequest / Order / OrderReceipt / Fill / lifecycle | WS-A | [x] | `tests/contracts/test_domain_contract.py` |
| F6 | Position / PortfolioSnapshot / AccountSnapshot | WS-A | [x] | `tests/contracts/test_domain_contract.py` |
| F7 | MarketService | WS-B | [x] | `tests/contracts/wsb/test_sdk_services.py` |
| F8 | TradeService | WS-B | [x] | `tests/contracts/wsb/test_sdk_services.py` |
| F9 | PortfolioService | WS-B | [x] | `tests/contracts/wsb/test_sdk_services.py` |
| F10 | ScannerService / ScannerDefinition / Condition / ScannerResult | WS-F | [x] | `tests/contracts/wsf/test_strategy_scanner.py` |
| F11 | Strategy API (Signal, StrategyContext, strategy engine) | WS-F | [x] | `tests/contracts/wsf/test_strategy_scanner.py` |
| F12 | Execution engine | WS-E | [x] | `tests/contracts/wse/test_execution_engine.py`, `test_fill_sources.py` |
| F13 | OMS | WS-E | [x] | `tests/contracts/wse/test_order_manager.py`, `test_position_manager.py`, `test_trading_cache.py` |
| F14 | Streaming (StreamService, WS reconnect) | WS-B | [x] | `tests/contracts/wsb/test_sdk_services.py`, `tests/contracts/wsd/test_infra.py` (ReconnectingStreamBackend) |
| F15 | Analytics suite | WS-G | [x] | `tests/contracts/wsg/test_analytics_datalake.py` |
| F16 | Datalake | WS-G | [x] | `tests/contracts/wsg/test_analytics_datalake.py` |
| F17 | Replay + Backtest | WS-H | [x] | `tests/contracts/wsh/test_replay_backtest.py` |
| F18 | Paper adapter | WS-I | [x] | `tests/contracts/wsi/test_paper_adapter.py` |
| F19 | Dhan adapter | WS-J | [x] | `tests/contracts/wsj/test_dhan_adapter.py` |
| F20 | Upstox adapter | WS-K | [x] | `tests/contracts/wsk/test_upstox_adapter.py` |
| F21 | Interfaces (CLI/API/health) | WS-M | [x] | `tests/contracts/wsm/test_interfaces.py` |
| F22 | Config | WS-L | [x] | `tests/contracts/wsl/test_runtime.py` |
| F23 | Event bus + message log | WS-D | [x] | `tests/contracts/wsd/test_infra.py` |
| F24 | Fee calculator + pricing | WS-E | [x] | `tests/contracts/wse/test_fees_pricing.py` |
| F25 | Reconciliation engine | WS-E | [x] | `tests/contracts/wse/test_reconciliation.py` |
| F26 | Exchange calendar | WS-L | [x] | `tests/contracts/wsl/test_runtime.py` |
| F27 | TUI + diagnostics | WS-M | [x] | `tests/contracts/wsm/test_interfaces.py` |
| F28 | Datalake corporate actions | WS-G | [x] | `tests/contracts/wsg/test_analytics_datalake.py` |

## Non-functional features

| Row | Feature | Owner WS | Status | Contract test |
|---|---|---|---|---|
| N1 | Typed error model | WS-A | [x] | `tests/contracts/test_domain_contract.py` |
| N2 | Token lifecycle | WS-D | [x] | `tests/contracts/wsd/test_token_lifecycle.py` |
| N3 | Token broadcast + scheduler | WS-D | [x] | `tests/contracts/wsd/test_infra.py` |
| N4 | Rate limiting | WS-D | [x] | `tests/contracts/wsd/test_infra.py` |
| N5 | Retry | WS-D | [x] | `tests/contracts/wsd/test_infra.py` |
| N6 | Circuit breaker | WS-D | [x] | `tests/contracts/wsd/test_infra.py` |
| N7 | HTTP/WS transport | WS-D | [x] | `tests/contracts/wsd/test_infra.py` |
| N8 | Idempotency | WS-D | [x] | `tests/contracts/wsd/test_infra.py` |
| N9 | Kill switch + live-order gating | WS-L | [x] | `tests/contracts/wsl/test_runtime.py` |
| N10 | Lifecycle / fail-closed boot | WS-L | [x] | `tests/contracts/wsl/test_runtime.py` |
| N11 | Health/metrics/audit/tracing | WS-L | [x] | `tests/contracts/wsl/test_runtime.py` |
| N12 | Serialization (to_dict/from_dict) | WS-A | [x] | `tests/contracts/test_domain_contract.py` |
| N13 | Thread-safety rules | WS-A | [x] | `tests/contracts/test_domain_contract.py` |
| N14 | Capability model | WS-C | [x] | `tests/contracts/wsc/test_adapter_protocol.py` |

## WS-N — cross-provider parity + clean-room (final wave)

| Row | Assertion | Status | Suite |
|---|---|---|---|
| P1 | Paper/Dhan/Upstox all satisfy `BrokerAdapter`; extension membership truthful | [x] | `tests/parity/test_cross_provider.py` |
| P2 | Identical return types (Quote/Price/Depth/HistoricalSeries/Order/Position/AccountSnapshot/PortfolioSnapshot/OrderId) through the same contract | [x] | `tests/parity/test_cross_provider.py` |
| P3 | Replay + Broker fill sources drive the same `ExecutionEngine` spine with identical receipt/order types | [x] | `tests/parity/test_cross_provider.py` |
| P4 | Clean-room lint: zero legacy imports across `v3/src` | [x] | `tests/parity/test_cross_provider.py` |

## WS-O — end-to-end session smoke (full-stack boot)

| Row | Assertion | Status | Suite |
|---|---|---|---|
| E1 | `runtime.boot()` returns a full stack (session READY, ExecutionEngine, shared broker + cache) | [x] | `tests/contracts/wso/test_session_smoke.py` |
| E2 | Full lifecycle in one process: quote -> scanner -> strategy signal -> order -> fill -> position | [x] | `tests/contracts/wso/test_session_smoke.py` |
| E3 | Scanner + analytics engines bound to the session by `boot()` (no capability-loud surprise) | [x] | `tests/contracts/wso/test_session_smoke.py` |
| E4 | Session lifecycle gating (NEW -> READY -> STOPPED) + capability-loud option chain | [x] | `tests/contracts/wso/test_session_smoke.py` |

## v2 parity audit (2026-08-01)

This audit is deliberately separate from the contract checklist above. It compares
v3's implemented surface and tests with the broader legacy v2 source tree. `P` is
not awarded merely because a contract test passes; it requires differential or
operational evidence against the v2 behavior.

### Behavioral classification

| Rows | Classification | Evidence / limitation |
|---|---|---|
| F1-F6, F24-F26, N1, N12, N14 | B | Canonical domain objects, order/fee/reconciliation/calendar semantics, typed errors, serialization, and capability behavior have bounded v3 contract coverage. Full v2 edge-case equivalence is not claimed. |
| F7-F11, F14, F17-F18, F21-F23, F27, N9-N10 | B | Basic SDK, scanner/strategy, streaming wrapper, replay/backtest, paper, interfaces, event log, configured paper risk/kill-switch gating, and fail-closed lifecycle flows are exercised. Provider-specific and operational breadth remains outside the bounded tests. |
| F12-F13, F15-F16, F28, N2-N8, N11, N13 | C | Contract surfaces and focused tests exist, but execution/OMS durability, analytics/datalake depth, broker operations, token/rate/retry/transport failure breadth, observability, and concurrency stress are not equivalent to the full v2 surface. The canonical paper boot now wires configured risk limits and one position projection cache; durable/distributed guarantees remain open. |
| F19-F20 | C | Dhan and Upstox satisfy the v3 adapter contracts, but v2's deeper broker extensions, wire/protocol edge cases, websocket recovery, partial fills, and auxiliary APIs remain only partially represented. Boot requires explicit provider injection and rejects provider/config mismatches; concrete live transport/token wiring remains open. |
| P1-P4, E1-E4 | B | Cross-provider types, clean-room isolation, and the full paper session smoke are green. These establish v3 contract/flow parity, not production equivalence for every v2 provider behavior. |

### Production parity status

**No F/N/P/E row is currently classified `P`.** Production parity remains `U`
until v3 has differential tests or controlled operational evidence covering the
legacy v2 behaviors, including:

1. Dhan/Upstox advanced extensions and provider wire/websocket edge cases;
2. durable/distributed idempotency and persistent order state; configured paper risk wiring is now covered locally, while live-provider risk composition remains open;
3. analytics/datalake algorithmic depth and corporate-action behavior;
4. token refresh, rate-limit, retry, circuit-breaker, and transport failure matrices;
5. audit/tracing/metrics behavior under realistic runtime load; and
6. staging/deployment, rollback, and production-approval validation.

The feature matrix therefore currently reports **contract completion across all
rows, bounded behavioral parity only for the rows classified `B`, contract-only
status for the rows classified `C`, and no claimed production parity**. This is the
authoritative interpretation of the checkboxes until the follow-up audit work is
completed.
