# TradeX V2 — System Model Summary

Evidence base: graphify v0.9.4 graph built from commit `22f6456b` (2026-07-26) — 6,044 nodes, 15,607 edges, 319 communities, 68% edges statically EXTRACTED. Module view: `docs/system-model.dot` (render: `dot -Tsvg docs/system-model.dot -o docs/system-model.svg`). Interactive graph: `graphify-out/graph.json` (HTML viz skipped — >5,000 nodes).

## Scope

Repo `/Users/apple/Downloads/Trade_XV2/v2` only (v2-only constraint). Current-state only.

## System boundary & actors

- **Operator** drives the system via the `tradex` console script (`tradex.cli:main`) and `python -m tradex.check_connection`.
- **External systems:** Dhan API, Upstox API (REST + WebSocket), reached only through `plugins/brokers/*` gateways. NSE calendar via `plugins/exchanges/nse`.
- **External consumers:** ASGI server (module-level `app` in `interface/api/app.py`), MCP clients (`datalake/mcp_server.py`).

## Confirmed spine (statically evidenced)

`TradingNode.configure` → `load_config` (config/*.yaml → AppConfig) → `discover_brokers` (entry points, dynamic) → `RuntimeFactory.build` → `Runtime` dataclass → `startup.boot`.
Order flow: `StrategyEngine` publishes `PlaceOrderCommand` → `MessageBus` (typed, class-routed) → `ExecutionEngine` (degree-113 hub: idempotency → risk → fill_source → OMS) → `PositionManager`/`TradingCache` → `OrderPlaced`/`OrderFilled` events.
Graph confirms shortest path `TradingNode → RuntimeFactory → PositionManager` (2 hops).

## Dead / duplicate nodes (graph-confirmed)

| Node | Graph evidence |
|---|---|
| `runtime/builder.py` (`RuntimeBuilder` + 2nd `Runtime`) | 42 edges, ALL outbound; `graphify affected RuntimeBuilder` → only its own methods |
| `interface/mcp/server.py` (`MCPServer`) | `graphify affected MCPServer` → "No affected nodes found" |
| `infrastructure/message_log.py` (2nd MessageLog) | inbound only from dead `builder.py` + `tests/determinism` |
| `application/reconciliation/` | alias package, zero inbound imports |
| `interface/api/health.py`, `interface/cli.py` | test-only duplicates of `api/app.py` / `tradex/cli.py` |

## Dynamic edges (invisible to static graph — deletion landmines)

- Entry points `tradex.brokers` / `tradex.exchanges` (pyproject) → plugin `register()` functions.
- `startup.boot` LIVE auth via `getattr(adapter, "_authenticate")` reflection.
- ASGI `app` symbol; MCP tool contract on `DatalakeMcpServer`; runtime token/cooldown JSON files.

## Unknowns / low-confidence

- 32% of graph edges are INFERRED (avg confidence 0.61) — treat single INFERRED edges as hints, not proof.
- Whether broker `load_instruments()` resolves the dated snapshot files in `src/runtime/` by pattern (verify before deleting snapshots).
- `datalake` package: no runtime wiring found; scoped as research/MCP surface, not dead.

## Validation steps

1. `graphify update .` after any deletion pass; expect node count to drop (use `--force` since rebuild will have fewer nodes).
2. `graphify affected "<Symbol>" --depth 2` before each deletion to confirm zero live dependents.
3. `pytest && lint-imports` as behavioral gate (see ARCHITECTURE-REVIEW audit, sections 3/6).
