# Trade_XV2 v2 Architecture Review
**Generated:** 2026-07-26  
**Scope:** `v2/` subtree only (broker plugins, domain, runtime, infrastructure)  
**Method:** Deep source inspection + ARCHITECTURAL-AUDIT.md cross-reference + live connectivity validation

---

## Executive Summary

Trade_XV2 v2 is a **broker plugin system** built around a **Gateway→Connection→Adapter** architecture with three production implementations (Dhan, Upstox, Paper). The system achieves **strong domain isolation** (domain imports nothing inward), **protocol-driven contracts** (`BrokerAdapter` Protocol), and **shared resilience primitives** (rate limiting, circuit breaker, retry, idempotency, token/instrument lifecycle).

**Architecture grade: B+** — Solid foundation with clear boundaries, but significant shotgun-surgery debt (60 documented SMELLs) in the broker layer that impedes adding new venues.

---

## 1. Overall Architecture

### 1.1 High-Level Structure
```
domain/ (core types, ports, commands, entities) 
    ↑
application/ (OMS, risk, reconciliation, analytics)
    ↑
plugins/brokers/ (per-broker Gateway → Connection → 5 Adapters)
    ↑
runtime/ (composition root: factory, discovery, startup)
```

**Key architectural invariant:** Domain layer has **zero inward dependencies**. All broker code imports from `domain.*` and `shared.*`, never the reverse.

### 1.2 Bounded Contexts
| Context | Location | Responsibility |
|---------|----------|----------------|
| **Domain Core** | `src/domain/` | Value objects, enums, entities, commands, ports (Protocols) |
| **Application Core** | `src/application/` | OMS (order FSM), Risk (pre-trade gates), Reconciliation |
| **Broker Plugins** | `src/plugins/brokers/` | Venue-specific REST/WS adapters, wire mapping, auth |
| **Shared Broker Infra** | `src/plugins/brokers/common/` | Transport, resilience, idempotency, lifecycle, extensions |
| **Runtime/Composition** | `src/runtime/` | Plugin discovery, gateway factory, startup sequencing |
| **Interfaces** | `src/interface/` | CLI, TUI, FastAPI, MCP server |

### 1.3 Service Decomposition
Each broker plugin is a **self-contained service** with:
- **Gateway** — Public facade implementing `BrokerAdapter` Protocol
- **Connection** — Owns auth, transport, sub-adapters, schedulers
- **5 Sub-Adapters** — Orders, Market Data, Portfolio, Instruments, Streaming
- **Wire Adapter** — Domain ↔ broker-native dict translation
- **Config/Auth** — Credential management, token lifecycle

---

## 2. Module Boundaries & Coupling Analysis

### 2.1 Clean Boundaries (Verified)
| Boundary | Enforcement |
|----------|-------------|
| `domain` → nothing inward | **Verified**: `domain/__init__.py` imports only ports that exist on disk |
| `application` → `domain` + `shared` | **Verified**: No `plugins.*` or `runtime.*` imports |
| `plugins.brokers.*` → `domain` + `shared` + `common` | **Verified**: No cross-broker imports (Dhan ↔ Upstox) |
| `runtime` → everything (composition root) | **Verified**: Only layer that imports concrete gateways |

### 2.2 Coupling Hotspots (Tight Coupling)
| Location | Coupling Type | Risk |
|----------|---------------|------|
| `DhanGateway` / `UpstoxGateway` → `BrokerAdapter` Protocol | **Protocol conformity only** (good) | LOW — duck-typed, runtime-checked |
| `DhanConnection` / `UpstoxConnection` → `common/*` | **Shared infra** (transport, rate limit, retry, idempotency) | MEDIUM — changes to common affect both |
| `DhanWire` / `UpstoxWire` → `domain.commands.PlaceOrderCommand` | **Direct dependency on command shape** | MEDIUM — command field changes ripple to both wires |
| `BaseOrdersAdapter` / `BaseMarketDataAdapter` (common) | **Template Method pattern** — concrete adapters override abstract methods | LOW — well-contained |
| `BrokerExtensions` registry (per-gateway) | **Extension objects looked up by type** | LOW — explicit opt-in, no protocol bloat |

### 2.3 Hidden Dependencies (Cross-Module State Mutation)
| File | Mutation | Impact |
|------|----------|--------|
| `plugins/brokers/dhan/wire.py` | Module-level `_SECURITY_IDS` dict mutated by `DhanInstrumentAdapter.register_security()` | **HIGH** — test flakiness, shared state across test runs (SMELL-11, SMELL-23) |
| `plugins/brokers/upstox/wire.py` | Module-level `_INSTRUMENT_KEYS` dict mutated by `UpstoxInstrumentAdapter.register_key()` | **HIGH** — same issue |
| `common/idempotency.py` | In-memory `IdempotencyCache` (process-local, not distributed) | MEDIUM — works for single-process, fails in multi-instance |

---

## 3. Domain-Driven Design Assessment

### 3.1 Value Objects — Strong (Frozen Dataclasses)
| Type | Pattern | Notes |
|------|---------|-------|
| `InstrumentId` | `@dataclass(frozen=True, slots=True)` with factory methods (`.equity()`, `.option()`, `.parse()`) | Canonical identity — `EXCHANGE:UNDERLYING[:EXPIRY[:STRIKE]][:RIGHT]` |
| `OrderId`, `AccountId`, `CorrelationId`, `StrategyId` | Frozen single-field wrappers | Type-safe IDs |
| `Price`, `Quantity`, `Money` | Frozen + `Decimal` enforcement + operator overloads | No float leakage |
| `TimeFrame` | Frozen dataclass `value: str` — **NOT an Enum** | Use `TimeFrame(value="day")`, NOT `TimeFrame.DAY` (trap documented) |

### 3.2 Entities — Order FSM (Frozen + Transition)
```python
order = order.transition_to(OrderStatus.SUBMITTED)  # Returns NEW instance
```
**Bug found** (SMELL-22): `DhanOrdersAdapter` / `UpstoxOrdersAdapter` call `order.transition_to(...)` but **don't capture return value** — frozen instance discarded, cache stores stale status. `PaperOrdersAdapter` does it correctly.

### 3.3 Aggregates
- No explicit Aggregate roots — `Order` is an entity with FSM; `Position`/`Account` are snapshots
- OrderManager (application/oms) would be the aggregate root — not yet implemented in v2

### 3.4 Domain Events
- `domain/events/__init__.py` exists but empty
- `domain/ports/event_bus.py` Protocol exists but **no implementation** in v2
- Event-driven architecture is **designed but not built**

### 3.5 Repositories / Ports
Well-defined Protocols in `domain/ports/`:
- `BrokerAdapter` — gateway surface (orders, portfolio, market data, instruments)
- `OrderStore`, `PositionStore`, `QuoteStore` — persistence
- `MessageBusPort`, `MessageLog` — eventing
- `Clock`, `FillSource` — execution engine deps
- `RiskModel`, `PortfolioModel`, `Strategy` — application deps

**Missing implementations**: Most ports have no v2 implementation (Paper/Dhan/Upstox implement `BrokerAdapter` but not `OrderStore` etc.)

---

## 4. Event-Driven Architecture & CQRS/Event Sourcing

### 4.1 Current State
| Capability | Status | Notes |
|------------|--------|-------|
| **Event Bus** | Protocol only (`domain/ports/message_bus.py`) | No implementation |
| **Message Log** | Protocol only (`domain/ports/message_log.py`) | SQLite file exists at `runtime/message_log.sqlite` but no writer |
| **CQRS** | Not implemented | Commands (`PlaceOrderCommand`) exist; read models are direct gateway calls |
| **Event Sourcing** | Not implemented | Order FSM transitions not persisted as events |
| **Replay** | CLI stub (`tradex replay`) | No engine |

### 4.2 Replay Capabilities
- **Design**: `ExecutionEngine` (Phase 4) accepts `FillSource` Protocol with `REPLAY`/`BACKTEST`/`PAPER`/`BROKER` implementations
- **Current**: `tradex/check_connection.py` proves live connectivity; no replay engine
- **Gap**: Message log persistence + deterministic replay engine needed for true event sourcing

---

## 5. Strategy Execution Model

### 5.1 Current State
- `domain/ports/strategy.py` — `Strategy` Protocol (`on_start`, `on_bar`, `on_signal`, `on_stop`)
- `application/analytics/strategy_engine.py` — Not yet implemented (Phase 7)
- **No strategy registration, routing, or execution pipeline in v2**

### 5.2 Scanner Architecture
- `application/analytics/scanner_suite.py` — Planned (Phase 7)
- **No scanner implementation** in current codebase

---

## 6. Data Flow Architecture

### 6.1 Order Flow (Live)
```
Strategy/CLI → PlaceOrderCommand → Gateway.submit_order()
    → Connection.orders.place_order()
        → BaseOrdersAdapter.place_order() [idempotency reserve/commit]
            → _build_place_body() (Wire.from_place_command)
            → Transport.post() [rate limit → circuit breaker → retry → 401 re-auth]
            → _parse_place_ack() (Wire.to_order_id)
            → Order FSM transition → cache
    → OrderId returned
```

### 6.2 Market Data Flow
```
Gateway.ltp()/get_quote()/depth()/history()
    → Connection.market_data.get_*()
        → BaseMarketDataAdapter.get_*()
            → _get_instrument_key() (Wire.security_id/instrument_key)
            → Transport.get() [resilience stack]
            → Wire.to_ltp()/to_quote()/to_depth()/parse_history()
    → Domain entities (Price, Quote, MarketDepth, Bar)
```

### 6.3 Token Lifecycle (Per-Call Auto-Refresh)
```
Transport._request()
    → token_provider() = Connection._tokens.ensure_token()
        → probe memory → store (JSON) → env JWT → mint via TOTP/refresh
    → on 401/403: on_auth_failure() = _reauth_on_401()
        → ensure_token(force_refresh=True) → retry once
```
**Background**: `TokenRefreshScheduler` (5-min interval, probe-only) + `TokenBroadcast` (not yet wired to streaming adapters)

### 6.4 Instrument Master Lifecycle (Daily Auto-Load)
```
Gateway.connect() → spawn daemon thread → ensure_fresh()
    → Connection.ensure_fresh(force_refresh=False) [single-flight lock]
        → instruments.load_instruments(force_refresh) [downloads CDN/JSON, registers wire]
    → daily: InstrumentRefreshScheduler (86400s) → ensure_fresh(force_refresh=True)
```

---

## 7. Broker Abstraction Layer

### 7.1 Gateway Facade Pattern
Each broker exposes a **Gateway** class implementing `BrokerAdapter` Protocol:
| Broker | Gateway | Connection | Wire | Adapters |
|--------|---------|------------|------|----------|
| Dhan | `DhanGateway` | `DhanConnection` | `DhanWire` | 7 (orders, mkt_data, portfolio, instruments, options, streaming, depth_feed) |
| Upstox | `UpstoxGateway` | `UpstoxConnection` | `UpstoxWire` | 7 (orders, mkt_data, portfolio, instruments, options, streaming, extras) |
| Paper | `PaperGateway` | `PaperConnection` | `PaperWire` | 5 (orders, mkt_data, portfolio, instruments, streaming) |

### 7.2 Interface Consistency (BrokerAdapter Protocol)
**Protocol surface (63 lines)**: Lifecycle, Orders, Portfolio, Market Data, Instruments, Capabilities

**Inconsistencies (SMELL-29 through SMELL-35)**:
| Method | Dhan/Upstox | Paper | Issue |
|--------|-------------|-------|-------|
| LTP | `ltp()` | `get_ltp()` + `ltp()` alias | Paper added alias; Dhan/Upstox didn't |
| Depth | `depth()` | `get_depth()` + `depth()` alias | Same |
| History | `history(..., timeframe)` | `get_history(..., timeframe)` + `history()` alias | Paper requires `TimeFrame`; Dhan/Upstox same |
| `get_balance()` | ✓ | ✓ (alias) | OK |
| `get_holdings()` | ✓ | ✓ (returns positions) | Paper fakes it |
| `authenticate()` | ✓ (private `_authenticate()`) | ✓ (public, returns True) | Paper shouldn't need it |
| `disconnect()` | ✓ | ✓ (alias) | OK |
| `mass_status()` | `BrokerSnapshot` | `BrokerSnapshot` | **Upstox returns `dict`** (SMELL-30) |

### 7.3 Extension Mechanism (Broker-Specific Features)
`BrokerExtensions` registry per gateway — avoids Protocol bloat:
- **Dhan**: `DhanDepth20Extension`, `DhanDepth200Extension`, `DhanSuperOrderExtension`, `DhanForeverOrderExtension`, `DhanCommonExtensions`
- **Upstox**: `UpstoxDepth20Extension`, `UpstoxDepth30Extension`, `UpstoxForeverOrderExtension`, `UpstoxCommonExtensions`
- **Paper**: Empty registry

Callers use `gateway.extension(ExtensionType)` — explicit, type-safe, no `isinstance` branching.

---

## 8. Plugin Architecture & Extensibility

### 8.1 Plugin Discovery
```python
# pyproject.toml entry points
[project.entry-points."tradex.brokers"]
paper = "plugins.brokers.paper:register"
dhan = "plugins.brokers.dhan:register"
upstox = "plugins.brokers.upstox:register"

# runtime/discovery.py
discover_brokers() → importlib.metadata.entry_points(group="tradex.brokers")
    → fallback explicit imports for editable installs
```

### 8.2 Registry
`plugins/brokers/registry.py` — `dict[BrokerId, {"gateway": cls, "capabilities": BrokerCapabilities}]`

### 8.3 Adding a New Broker
1. Create `plugins/brokers/<new>/` with gateway, connection, wire, config, auth, 5 adapters
2. Implement `register()` returning `BrokerId`
3. Add entry point in `pyproject.toml`
4. Add config profile in `config/profiles/`
5. **Current friction**: Must duplicate ~2000 lines of gateway/connection/adapter boilerplate (SMELL-1 through SMELL-6)

### 8.4 Extensibility Score: 6/10
- ✅ Protocol-based contract
- ✅ Entry-point discovery
- ✅ Extension registry for broker-unique features
- ❌ **Massive boilerplate per broker** (no shared base Gateway/Connection)
- ❌ **No shared streaming base** (Dhan/Upstox/Paper streaming adapters fully duplicated)

---

## 9. Broker Integration Review

### 9.1 Dhan (`plugins/brokers/dhan/`)
| Area | Status | Notes |
|------|--------|-------|
| **REST Auth** | ✅ | Token manager: probe memory→store→env→TOTP mint; 401 retry in transport |
| **WebSocket** | ✅ | `DhanStreamingAdapter` — quote + depth on same feed (RequestCode 15); reconnect manager |
| **Depth Feeds** | ✅ | Separate `DhanDepthFeedAdapter` for 20-level (50 instruments/conn) and 200-level (1 instrument/conn) |
| **Rate Limits** | ✅ | `DHAN_RATE_LIMITS` in `common/rate_limit.py`; bucket per endpoint |
| **Circuit Breaker** | ✅ | Shared `CircuitBreakerHttpClient` wrapper |
| **Retry** | ✅ | Shared `RetryableHttpClient`; write-endpoint detection avoids unsafe retries |
| **Idempotency** | ✅ | `IdempotencyCache` reserve/commit/clear in `BaseOrdersAdapter` |
| **Instrument Master** | ✅ | Tokenless CDN CSV (28 MB) + MCX supplement; auto-load on first use + daily refresh |
| **Capabilities** | ✅ | `DHAN_CAPABILITIES` — honest: EQUITY, DERIVATIVE, COMMODITY, CURRENCY |
| **Gaps** | ⚠️ | Force-refresh not threaded to adapter (known bug); malformed JWT trusted forever (known bug) |

### 9.2 Upstox (`plugins/brokers/upstox/`)
| Area | Status | Notes |
|------|--------|-------|
| **REST Auth** | ✅ | Token manager: probe memory→store→env JWT→refresh_token mint; 401 retry in transport |
| **WebSocket** | ✅ | `UpstoxStreamingAdapter` — quote feed + **separate authorized portfolio stream** (order updates) |
| **Depth** | ⚠️ | 20-level via quote feed; 30-level L3 via distinct `full_d30` mode (NSE-only) |
| **Rate Limits** | ✅ | `UPSTOX_RATE_LIMITS`; bucket per endpoint |
| **Circuit Breaker** | ✅ | Shared |
| **Retry** | ✅ | Shared; HFT host (`api-hft.upstox.com`) for mutating endpoints |
| **Idempotency** | ✅ | Same `BaseOrdersAdapter` |
| **Instrument Master** | ✅ | Tokenless CDN `complete.json.gz` (3.6 MB); auto-load + daily refresh |
| **Capabilities** | ✅ | `UPSTOX_CAPABILITIES` — honest: EQUITY, DERIVATIVE, COMMODITY, CURRENCY |
| **Gaps** | ⚠️ | No server-side slice (client-side only); no list-all GTT endpoint; force-refresh not threaded to adapter |

### 9.3 Paper (`plugins/brokers/paper/`)
| Area | Status | Notes |
|------|--------|-------|
| **Orders** | ✅ | In-memory FSM, auto-fill configurable, **correctly captures `transition_to()` return** |
| **Market Data** | ✅ | Settable quote/ltp/depth; synthetic history |
| **Portfolio** | ✅ | In-memory positions, funds, holdings |
| **Streaming** | ✅ | Callback multiplex (no real WS) |
| **Instrument Master** | ✅ | No-op (no external source needed) |
| **Capabilities** | ✅ | `PAPER_CAPABILITIES` — EQUITY only (accurate) |

### 9.4 WebSocket & Reconnection (Verified in Source)
| Broker | Reconnect Logic | Subscription Replay | Token Rotation Broadcast |
|--------|-----------------|---------------------|--------------------------|
| Dhan | `WsReconnectManager` (exponential backoff, max attempts, jitter) | `_replay_subscriptions()` re-sends RequestCode 15 for all subscribed instruments | `TokenBroadcast` exists but **no streaming adapter registers as receiver** |
| Upstox | Same `WsReconnectManager` | `_replay_subscriptions()` re-sends auth + subscribe for quote + portfolio streams | Same — broadcast wired to token manager but **no receiver registered** |
| Paper | N/A (in-memory callbacks) | N/A | N/A |

**Critical Gap**: Token rotation broadcast has **zero production subscribers**. Streaming adapters will see stale tokens on reconnect.

### 9.5 Rate Limit Handling
- **Local**: `MultiBucketRateLimiter` (token bucket per endpoint category: orders, quotes, historical, admin)
- **Remote 429**: `HttpTransport` triggers bucket cooldown + raises `RateLimitExceeded`
- **Config**: `DHAN_RATE_LIMITS` / `UPSTOX_RATE_LIMITS` in `common/rate_limit.py`
- **Profile override**: `limiter_from_profile("dhan"|"upstox", RateLimitProfile)` for env-specific tuning

### 9.6 Error Recovery
| Error Type | Handling |
|------------|----------|
| Network timeout | Retry (config: 3×, exponential backoff, jitter) |
| 5xx | Retry (same) |
| 429 | Bucket cooldown + retry once |
| 401/403 | **One-shot re-auth**: `on_auth_failure` → `ensure_token(force_refresh=True)` → retry once |
| WS close | `WsReconnectManager` → exponential backoff → `_replay_subscriptions()` |
| Malformed JWT | **BUG**: Treated as valid static token forever (SMELL-2 in lifecycle bugs) |

---

## 10. Architectural Bottlenecks & Risks

### 10.1 Shotgun Surgery (High Impact)
| SMELL Cluster | Files Affected | Adding a New Broker Requires |
|---------------|----------------|------------------------------|
| Gateway facade duplication (SMELL-1) | 3 gateways | Edit all 3 for any new `BrokerAdapter` method |
| Connection class duplication (SMELL-2) | 2 connections | Edit both for any connection-level concern |
| Streaming adapter duplication (SMELL-3) | 2 streaming adapters | Edit both for reconnect logic changes |
| Orders adapter duplication (SMELL-4) | 2 orders adapters | Edit both for order logic changes |
| Market data adapter duplication (SMELL-5) | 2 market data adapters | Edit both for market data logic changes |
| Portfolio adapter duplication (SMELL-6) | 2 portfolio adapters | Edit both for portfolio logic changes |

**Estimated boilerplate per new broker: ~2,000 lines** (vs ~300 lines of broker-specific code)

### 10.2 Missing Abstractions
| Missing | Current Workaround | Risk |
|---------|-------------------|------|
| **BaseGateway** abstract class | Copy-paste DhanGateway | Method drift (SMELL-29) |
| **BaseConnection** abstract class | Copy-paste DhanConnection | Lifecycle drift (SMELL-27) |
| **BaseStreamingAdapter** | Copy-paste DhanStreamingAdapter | Reconnect logic divergence |
| **Shared segment/status maps** | Duplicated in each wire (SMELL-7, SMELL-8) | Inconsistent mappings |
| **Distributed idempotency** | In-memory `IdempotencyCache` | Fails in multi-instance deployments |
| **Event bus implementation** | Protocol only | No event-driven workflows |
| **Message log persistence** | Protocol only + SQLite file | No audit trail / replay |

### 10.3 Scalability Risks
| Risk | Likelihood | Impact | Mitigation |
|------|------------|--------|------------|
| In-memory idempotency cache loses dedupe on restart | HIGH | Duplicate orders | Persist to Redis/DB |
| Token broadcast not wired to WS | HIGH | Stale tokens on reconnect | Register streaming adapters as receivers |
| Single-process rate limiter | MEDIUM | Burst limits exceeded in multi-instance | Distributed rate limiter (Redis) |
| No circuit breaker state persistence | MEDIUM | CB resets on restart | Persist CB state |
| Instrument master download blocks `connect()` | LOW (now threaded) | Cold-start latency | Already fixed: background warm-load |

### 10.4 Future Maintenance Risks
| Risk | Evidence |
|------|----------|
| **Frozen dataclass mutation bugs** | SMELL-22: 2/3 adapters discard `transition_to()` return value |
| **Module-level mutable state in wires** | SMELL-11, SMELL-23: `_SECURITY_IDS` / `_INSTRUMENT_KEYS` dicts |
| **Force-refresh not plumbed to adapters** | Lifecycle bug #1: daily scheduler no-op for re-download |
| **Malformed JWT trusted forever** | Lifecycle bug #2: `parse_expiry_epoch` returns -1 → treated as valid |
| **Stale architecture docs** | `ARCHITECTURAL-AUDIT.md` lists 60 SMELLs, many fixed; `IMPLEMENTATION-PLAN.md` aspirational |
| **No import linter enforcement** | `domain/ports/__init__.py` had 6 dead imports for months |

---

## 11. Clean Design Proposals

### 11.1 Priority 1: Extract Shared Base Classes (Eliminate Shotgun Surgery)

```python
# plugins/brokers/common/base_gateway.py (NEW)
class BaseGateway(BrokerAdapter, ABC):
    """Shared Gateway facade — concrete brokers only override broker-specifics."""
    
    def __init__(self, connection: "BaseConnection") -> None:
        self.connection = connection
        self.extensions = BrokerExtensions()
    
    # ---- Lifecycle (shared) ----
    def connect(self) -> None:
        self.connection.connect()
        # Background warm-load (shared)
        threading.Thread(target=self.ensure_fresh, daemon=True).start()
    
    def close(self) -> None:
        self.connection.disconnect()
    
    def disconnect(self) -> None:
        self.close()
    
    # ---- Market Data (shared delegation) ----
    def get_quote(self, iid: InstrumentId) -> Quote:
        self.ensure_fresh()
        return self.connection.market_data.get_quote(iid)
    
    def ltp(self, iid: InstrumentId) -> Price:
        self.ensure_fresh()
        return self.connection.market_data.get_ltp(iid)
    
    def depth(self, iid: InstrumentId) -> MarketDepth:
        self.ensure_fresh()
        return self.connection.market_data.get_depth(iid)
    
    def history(self, iid: InstrumentId, tf: TimeFrame, start: datetime, end: datetime) -> list[Bar]:
        self.ensure_fresh()
        return self.connection.market_data.get_history(iid, tf, start, end)
    
    # ---- Orders (shared delegation + live gate) ----
    def place_order(self, cmd: PlaceOrderCommand) -> OrderId:
        if not self.connection.config.allow_live_orders:
            raise RuntimeError("Live orders disabled...")
        self.ensure_fresh()
        return self.connection.orders.place_order(cmd)
    
    def submit_order(self, cmd: PlaceOrderCommand) -> OrderId:
        return self.place_order(cmd)
    
    def cancel_order(self, oid: OrderId) -> None:
        self.connection.orders.cancel_order(oid)
    
    def modify_order(self, oid: OrderId, cmd: PlaceOrderCommand) -> None:
        self.connection.orders.modify_order(oid, cmd)
    
    def get_order(self, oid: OrderId) -> Order:
        return self.connection.orders.get_order(oid)
    
    def get_orderbook(self) -> list[Order]:
        return self.connection.orders.get_orderbook()
    
    # ---- Portfolio (shared delegation) ----
    def get_positions(self) -> list[Position]:
        return self.connection.portfolio.get_positions()
    
    def get_holdings(self) -> list[Position]:
        return self.connection.portfolio.get_holdings()
    
    def get_funds(self) -> Account:
        return self.connection.portfolio.get_funds()
    
    def get_balance(self) -> Account:
        return self.get_funds()
    
    # ---- Instruments (shared) ----
    def load_instruments(self) -> None:
        self.connection.load_instruments()
    
    def search(self, query: str) -> list[Instrument]:
        return self.connection.instruments.search(query)
    
    # ---- Streaming (shared delegation) ----
    def stream(self, iid: InstrumentId, on_quote: Callable[[Quote], None] | None = None) -> None:
        self.connection.streaming.stream(iid, on_quote)
    
    def unstream(self, iid: InstrumentId) -> None:
        self.connection.streaming.unstream(iid)
    
    def stream_order(self, on_order: Callable[[Order], None] | None = None) -> None:
        self.connection.streaming.stream_order(on_order)
    
    # ---- Capabilities (abstract) ----
    @abstractmethod
    def capabilities(self) -> BrokerCapabilities: ...
    
    # ---- Auto-load (shared single-flight) ----
    def ensure_fresh(self, *, force_refresh: bool = False) -> None:
        self.connection.ensure_fresh(force_refresh=force_refresh)
    
    # ---- Broker-specific hooks (optional override) ----
    def _authenticate(self) -> bool:  # private, for boot gate only
        return self.connection.authenticate()
```

```python
# plugins/brokers/common/base_connection.py (NEW)
class BaseConnection(ConnectionLiveness, ABC):
    """Shared connection lifecycle + scheduler wiring."""
    
    def __init__(self, config, transport, token_manager, wire, ws_factory, rate_limit_profile):
        self.config = config
        self.wire = wire
        self._tokens = token_manager
        self._scheduler = TokenRefreshScheduler(broker_id, self._tokens, broadcast=self._tokens._broadcast)
        self._instrument_scheduler = InstrumentRefreshScheduler(broker_id, self)
        self._limiter = limiter_from_profile(broker_id, rate_limit_profile)
        self.transport = transport or self._build_transport()
        self._connected = False
        self._authenticated = False
        self._instruments_loaded = False
        self._instruments_lock = threading.Lock()
    
    def _build_transport(self) -> HttpTransport:
        return HttpTransport(
            base_url=self.config.base_url,
            limiter=self._limiter,
            token_provider=self._tokens.ensure_token,
            auth_header=self._auth_header,
            auth_prefix=self._auth_prefix,
            extra_headers=self._extra_headers,
            circuit_breaker_config=default_circuit_breaker_config(),
            retry_config=default_retry_config(),
            on_auth_failure=self._reauth_on_401,
        )
    
    @property
    @abstractmethod
    def _auth_header(self) -> str: ...
    
    @property
    @abstractmethod
    def _auth_prefix(self) -> str: ...
    
    @property
    @abstractmethod
    def _extra_headers(self) -> dict[str, str]: ...
    
    def _reauth_on_401(self) -> bool:
        try:
            self._tokens.ensure_token(force_refresh=True)
            return True
        except Exception:
            return False
    
    # Shared lifecycle
    def connect(self) -> None:
        self._connected = True
        self._scheduler.start()
        self._instrument_scheduler.start()
    
    def disconnect(self) -> None:
        self._scheduler.stop()
        self._instrument_scheduler.stop()
        self.streaming.close()
        self._connected = False
        self._authenticated = False
    
    @property
    def is_connected(self) -> bool:
        return self._connected
    
    # Shared single-flight instrument load
    def ensure_fresh(self, *, force_refresh: bool = False) -> None:
        if not force_refresh and self._instruments_loaded:
            return
        with self._instruments_lock:
            if not force_refresh and self._instruments_loaded:
                return
            self.instruments.load_instruments(force_refresh=force_refresh)
            self._instruments_loaded = True
    
    def load_instruments(self) -> None:
        self.instruments.load_instruments()
    
    # Abstract adapter factories (broker-specific)
    @abstractmethod
    def _create_orders_adapter(self) -> BaseOrdersAdapter: ...
    @abstractmethod
    def _create_market_data_adapter(self) -> BaseMarketDataAdapter: ...
    @abstractmethod
    def _create_portfolio_adapter(self) -> BasePortfolioAdapter: ...
    @abstractmethod
    def _create_instruments_adapter(self) -> "BaseInstrumentAdapter": ...
    @abstractmethod
    def _create_streaming_adapter(self) -> "BaseStreamingAdapter": ...
```

**Impact**: New broker = ~300 lines (config, wire, auth, 5 concrete adapters) vs ~2,300 lines today.

### 11.2 Priority 2: Fix Frozen Dataclass Mutation Bug (SMELL-22)

```python
# plugins/brokers/dhan/adapters/orders.py (line 76) — FIX
order = Order(...)
order = order.transition_to(OrderStatus.SUBMITTED)  # CAPTURE RETURN VALUE
self._cache[oid.value] = order

# plugins/brokers/upstox/adapters/orders.py (line 76) — SAME FIX
```

**Verification**: Add test asserting `order.status == OrderStatus.SUBMITTED` after `place_order`.

### 11.3 Priority 3: Eliminate Module-Level Mutable State in Wires (SMELL-11, SMELL-23)

```python
# plugins/brokers/dhan/wire.py — REPLACE module dict with instance dict
class DhanWire(BaseWireAdapter):
    def __init__(self, client_id: str | None = None) -> None:
        self.client_id = client_id
        self._security_ids: dict[InstrumentId, str] = {}  # INSTANCE, not module
    
    def register_security(self, iid: InstrumentId, security_id: str) -> None:
        self._security_ids[iid] = security_id
    
    def security_id(self, iid: InstrumentId) -> str:
        return self._security_ids[iid]  # or resolver fallback
```

Same for `UpstoxWire._instrument_keys`. **Breaks test isolation** currently.

### 11.4 Priority 4: Wire Token Broadcast to Streaming Adapters

```python
# In DhanConnection.__init__ / UpstoxConnection.__init__
self.streaming.register_token_receiver(self._tokens._broadcast.register)

# In DhanStreamingAdapter / UpstoxStreamingAdapter
def register_token_receiver(self, receiver_fn: Callable[[str], None]) -> None:
    self._token_receiver = receiver_fn
    # Called when token rotates — re-auth WS if needed
```

### 11.5 Priority 5: Fix Lifecycle Bugs (Known from Skill)

| Bug | Fix |
|-----|-----|
| `force_refresh` dropped in daily scheduler | Add `force_refresh: bool = False` to `DhanInstrumentAdapter.load_instruments()` and `UpstoxInstrumentAdapter.load_instruments()`; thread through `Connection.ensure_fresh()` |
| Malformed JWT trusted forever | In `jwt_expiry.parse_expiry_epoch`: if JWT structure (2 dots) but decode fails → raise/return invalid, don't return -1 |
| `connect()` blocks on 28 MB download | Already fixed: background thread in `Gateway.connect()`; verify it works |

### 11.6 Priority 6: Distributed Idempotency (Multi-Instance Ready)

Replace `IdempotencyCache` (in-memory dict+lock) with Redis-backed implementation:
```python
class RedisIdempotencyCache(IdempotencyCache[T]):
    def __init__(self, redis_client, ttl: float = 300.0, prefix: str = "idem:"):
        self._redis = redis_client
        self._ttl = int(ttl)
        self._prefix = prefix
    
    def reserve(self, cid: str) -> bool:
        return self._redis.set(f"{self._prefix}{cid}:reserved", "1", nx=True, ex=self._ttl)
    
    def commit(self, cid: str, value: T) -> None:
        pipe = self._redis.pipeline()
        pipe.delete(f"{self._prefix}{cid}:reserved")
        pipe.set(f"{self._prefix}{cid}", json.dumps(value), ex=self._ttl)
        pipe.execute()
    
    def get(self, cid: str) -> T | None:
        data = self._redis.get(f"{self._prefix}{cid}")
        return json.loads(data) if data else None
```

### 11.7 Priority 7: Centralize Shared Constants

Create `plugins/brokers/common/vocabulary.py`:
```python
# Segment maps
SEGMENT_MAP = {
    "NSE": "NSE_EQ", "NFO": "NSE_FNO", "BSE": "BSE_EQ", 
    "BFO": "BSE_FNO", "MCX": "MCX_COMM", "CDS": "NSE_CURRENCY",
    "BCD": "BSE_CURRENCY", "IDX": "IDX_I", "NSE_COMM": "NSE_COMM",
}

# Status maps (normalized keys)
ORDER_STATUS_MAP = {
    "PENDING": OrderStatus.PENDING,
    "SUBMITTED": OrderStatus.SUBMITTED,
    "PARTIAL": OrderStatus.PARTIALLY_FILLED,
    "FILLED": OrderStatus.FILLED,
    "CANCELLED": OrderStatus.CANCELLED,
    "REJECTED": OrderStatus.REJECTED,
}

# Currency
DEFAULT_CURRENCY = "INR"

# TimeInForce default
DEFAULT_TIF = TimeInForce.DAY

# Product type defaults per broker (overridable)
DEFAULT_PRODUCT_TYPE = {"dhan": "INTRADAY", "upstox": "I"}
```

Both `DhanWire` and `UpstoxWire` import from here — single source of truth.

### 11.8 Priority 8: Add Missing Protocol Implementations

| Port | Status | Needed For |
|------|--------|------------|
| `MessageBusPort` | Protocol only | Event-driven OMS, strategy engine |
| `MessageLog` | Protocol only + SQLite file | Audit trail, replay |
| `OrderStore` | Protocol only | Order persistence, reconciliation |
| `PositionStore` | Protocol only | Position persistence |
| `QuoteStore` | Protocol only | Market data persistence |
| `FillSource` | Protocol only | Execution engine (replay/backtest/paper/live) |
| `Clock` | Protocol only | Time control for backtest/replay |
| `RiskModel` | Protocol only | Pre-trade risk |
| `Strategy` | Protocol only | Strategy engine |

---

## 12. Recommended Architecture Evolution

### Phase A: Consolidate Broker Boilerplate (2-3 days)
1. Create `BaseGateway`, `BaseConnection` in `common/`
2. Migrate `DhanGateway`/`DhanConnection` to inherit (delete ~1500 lines)
3. Migrate `UpstoxGateway`/`UpstoxConnection` to inherit (delete ~1500 lines)
4. Verify all broker tests pass
5. **Result**: New broker = config + wire + auth + 5 thin adapters (~300 lines)

### Phase B: Fix Correctness Bugs (1 day)
1. Fix `transition_to()` return value capture in Dhan/Upstox orders adapters
2. Move wire module dicts to instance attributes
3. Plumb `force_refresh` through instrument adapters
4. Fix malformed JWT handling
5. Wire token broadcast to streaming adapters

### Phase C: Resilience Hardening (2-3 days)
1. Redis-backed idempotency cache (optional: feature flag)
2. Distributed rate limiter (Redis token bucket)
3. Persist circuit breaker state
4. Add structured logging correlation IDs throughout

### Phase D: Event Infrastructure (3-5 days)
1. Implement `MessageBusPort` (in-memory + Redis pub/sub)
2. Implement `MessageLog` (SQLite + optional Kafka)
3. Implement `OrderStore`/`PositionStore`/`QuoteStore` (SQLite)
4. Wire `ExecutionEngine` with `FillSource` Protocol (4 implementations)
5. Enable `tradex replay` / `tradex backtest` CLI commands

### Phase E: Strategy & Analytics (3-5 days)
1. Implement `StrategyEngine` (register → route → emit order)
2. Implement `FeaturePipeline` (bar → features → enriched bar)
3. Implement `ScannerSuite` (pattern/indicator scanners)
4. Implement `BacktestEngine` / `ReplayEngine` / `PaperEngine` / `LiveEngine`

---

## 13. Verification Checklist

| Area | Command | Expected |
|------|---------|----------|
| **Broker unit tests** | `cd v2 && PYTHONPATH=$(echo "$PYTHONPATH" | tr ':' '\n' | grep -v hermes-agent | paste -sd ':' -) uv run --extra dev python -m pytest tests/unit/plugins/brokers/ -q` | 246+ passed |
| **Gateway data probe** | `cd v2 && PYTHONPATH=... uv run --extra dev python -m pytest tests/unit/plugins/brokers/test_gateway_data_probe.py -q` | 11 passed (Dhan+Upstox) |
| **Token lifecycle** | `cd v2 && PYTHONPATH=... uv run --extra dev python -m pytest tests/unit/plugins/brokers/test_token_lifecycle.py -q` | 11 passed |
| **Instrument autoload** | `cd v2 && PYTHONPATH=... uv run --extra dev python -m pytest tests/unit/plugins/brokers/test_gateway_autoload.py -q` | 6 passed |
| **Idempotency** | `cd v2 && PYTHONPATH=... uv run --extra dev python -m pytest tests/unit/plugins/brokers/test_orders_idempotency.py -q` | 4 passed (Dhan+Upstox) |
| **Live connectivity** | `cd v2 && PYTHONPATH=src uv run --extra dev python -m tradex.check_connection --broker both` | Dhan: auth ✓, Upstox: auth ✓ |
| **Lint** | `cd v2 && uv run --extra dev ruff check src tests` | 0 errors (pre-existing F401 on ExchangeId import OK) |

---

## 14. Conclusion

Trade_XV2 v2 has **strong architectural foundations**:
- Clean domain isolation with Protocol contracts
- Well-designed resilience stack (rate limit, circuit breaker, retry, idempotency)
- Token & instrument lifecycle with background schedulers
- Extension mechanism avoiding Protocol bloat
- Entry-point plugin discovery

**Primary technical debt**: **Shotgun surgery across 3 broker implementations** (60 documented SMELLs, ~5000 lines of duplicated boilerplate). This is the single biggest barrier to adding new venues and maintaining consistency.

**Recommended next step**: Execute **Phase A** (extract `BaseGateway`/`BaseConnection`) — it eliminates ~3000 lines of duplication, fixes method drift (SMELL-29), and reduces new-broker effort from days to hours. The skill file `tradex-v2-broker-dev` contains the exact TDD workflow and verification commands for this work.

---

*Review based on source inspection of 40+ files across `domain/`, `plugins/brokers/`, `runtime/`, `config/`, and test suite. Cross-referenced with `ARCHITECTURAL-AUDIT.md` (798 lines, 60 SMELLs) and validated against live broker connectivity (Dhan/Upstox both authenticated and serving data as of 2026-07-25).*