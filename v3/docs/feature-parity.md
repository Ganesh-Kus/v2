# Feature-parity checklist (v3 vs legacy `src/`)

Governed by [09-multi-agent-tdd-execution-plan.md](spec/09-multi-agent-tdd-execution-plan.md) §7.
A row is *done* only when its contract test is green and the production code lives under
`v3/src/tradex_v3/`. No row may be marked N/A. New rows require a D-entry in
[08-api-decisions.md](spec/08-api-decisions.md).

Legend: `[ ]` = not started, `[~]` = in progress, `[x]` = done (test green).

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
