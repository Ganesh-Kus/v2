# TDD Plan: Broker Gateway Gap Fill

> Target date: 2026-07-25
> Approach: Red-Green-Refactor cycle per feature. One failing test first, then minimal implementation, then refactor.

---

## Gap Summary (from comparison)

### Dhan Gaps (vs DhanHQ SDK)
| Method | Current Status | Priority |
|--------|---------------|----------|
| `modify_super_order` | ❌ Missing | P1 |
| `get_order_list` | ❌ Missing | P1 |
| `get_order_by_correlationID` | ❌ Missing | P1 |
| `get_trade_history` | ❌ Missing (has `trade_book`) | P2 |
| eDIS (`generate_tpin`, `open_browser_for_tpin`, `edis_inquiry`) | ❌ Missing | P3 |
| MarketFeed/OrderUpdate/FullDepth live feeds | ❌ (v2 has `stream`/`stream_order` only) | P3 |

### Upstox Gaps (vs SDK)
| Method | Current Status | Priority |
|--------|---------------|----------|
| `get_order_list` | ❌ Missing | P1 |
| `get_order_by_correlationID` | ❌ Missing | P1 |
| `get_trade_book` | ❌ Missing | P1 |
| `get_trade_history` | ❌ Missing | P2 |
| `ledger_report` | ❌ Missing | P2 |
| `convert_position` | ❌ Missing | P2 |
| `get_fund_limits` | ❌ Missing | P2 |
| `margin_calculator` | ❌ Missing | P2 |
| eDIS (`generate_tpin`, `open_browser_for_tpin`, `edis_inquiry`) | ❌ Missing | P3 |
| `expiry_list` | ❌ Missing | P2 |
| `option_chain` | ❌ Missing | P2 |
| `expired_options_data` | ❌ Missing | P2 |
| `place_slice_order` | ❌ Missing | P1 |
| `place_super_order` | ❌ Missing | P1 |
| `modify_super_order` | ❌ Missing | P1 |
| `cancel_super_order` | ❌ Missing | P1 |
| `place_forever` | ❌ Missing | P1 |
| `modify_forever` | ❌ Missing | P1 |
| `cancel_forever` | ❌ Missing | P1 |
| `get_forever` | ❌ Missing | P1 |
| `kill_switch` / `status_kill_switch` | ❌ Missing | P1 |
| MarketFeed/OrderUpdate/FullDepth live feeds | ❌ (v2 has `stream`/`stream_order` only) | P3 |

### Extensions Gap (both brokers)
- Neither has super-order, forever-order, or common extensions wired (only depth-feed extensions)

---

## Phase 1: Wire Adapters (foundation — no I/O, pure mapping)

### 1.1 DhanWire — `to_modify_super_order`, `to_cancel_super_order`, `to_get_order_list`

**Red step** (`test_dhan_wire_advanced.py`):
```python
def test_to_modify_super_order_builds_correct_payload():
    wire = DhanWire(client_id="C1")
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_security(iid, "2885", symbol="RELIANCE", exchange="NSE")
    result = wire.to_modify_super_order(order_id="SO123", body={...})
    assert result["dhanClientId"] == "C1"
    assert result["superOrderId"] == "SO123"

def test_to_cancel_super_order_builds_correct_payload():
    wire = DhanWire(client_id="C1")
    result = wire.to_cancel_super_order(order_id="SO123", leg_name="ENTRY")
    assert result["dhanClientId"] == "C1"
    assert result["superOrderId"] == "SO123"
    assert result["legName"] == "ENTRY"

def test_to_order_list_params():
    wire = DhanWire(client_id="C1")
    params = wire.to_order_list_params(status="ALL", from_date="2026-07-01", to_date="2026-07-25")
    assert params["status"] == "ALL"
    assert params["fromDate"] == "2026-07-01"
```

**Green step**: Add `to_modify_super_order`, `to_cancel_super_order`, `to_order_list_params` to `DhanWire`.

---

### 1.2 UpstoxWire — `to_super_order`, `to_forever`, `to_modify_super_order`, `to_cancel_super_order`, `to_order_list_params`, `to_ledger_params`

**Red step** (`test_upstox_wire_advanced.py`):
```python
def test_to_super_order_builds_correct_payload():
    wire = UpstoxWire()
    iid = InstrumentId.equity("NSE", "RELIANCE")
    wire.register_security(iid, "2885", symbol="RELIANCE", exchange="NSE")
    body = wire.to_super_order({...})
    assert "orderType" in body
    assert body["transactionType"] == "BUY"

def test_to_forever_builds_correct_payload():
    wire = UpstoxWire()
    body = wire.to_forever({...})
    assert "orderFlag" in body

# Also: to_order_list_params, to_ledger_params, to_margin_calculator, to_convert_position
```

**Green step**: Add corresponding methods to `UpstoxWire`.

---

## Phase 2: Adapter Layer (broker-specific HTTP endpoints)

### 2.1 DhanOrdersAdapter — `modify_super_order`, `get_order_list`, `get_trade_history`

**Red step** (`test_dhan_orders_advanced.py`):
```python
def test_modify_super_order_calls_correct_endpoint():
    transport = _FakeTransport()
    wire = DhanWire(client_id="C1")
    adapter = DhanOrdersAdapter(transport, wire)
    adapter.modify_super_order("SO123", command=PlaceOrderCommand(...))
    assert transport.last_path == "/super/orders/SO123"
    assert transport.last_method == "put"

def test_get_order_list_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = DhanOrdersAdapter(transport, wire)
    adapter.get_order_list(status="ALL", from_date="2026-07-01", to_date="2026-07-25")
    assert transport.last_path == "/orders"
    assert "status=ALL" in transport.last_params

def test_get_trade_history_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = DhanOrdersAdapter(transport, wire)
    adapter.get_trade_history(instrument_id=iid, from_date="2026-07-01", to_date="2026-07-25")
    assert "/trades" in transport.last_path
```

**Green step**: Add methods to `DhanOrdersAdapter`.

**Note**: Need to extend `_FakeTransport` to track `last_method` and `last_params` (currently only tracks `last_path` and `last_json`).

---

### 2.2 DhanPortfolioAdapter — `get_fund_limits`, `get_trade_history` (separate from orders trade_book)

**Red step**:
```python
def test_get_fund_limits_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = DhanPortfolioAdapter(transport, wire)
    adapter.get_fund_limits()
    assert transport.last_path == "/fundlimit"

def test_get_trade_history_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = DhanPortfolioAdapter(transport, wire)
    adapter.get_trade_history(instrument_id=iid, from_date="...", to_date="...")
    assert "/trades" in transport.last_path
```

**Green step**: Add `get_fund_limits` (already exists at gateway level via `fund_limits()` but needs adapter method too — check if it's already on the adapter or gateway-only) and `get_trade_history` to `DhanPortfolioAdapter`.

---

### 2.3 DhanOrdersAdapter — eDIS methods

**Red step**:
```python
def test_generate_tpin_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = DhanOrdersAdapter(transport, wire)
    result = adapter.generate_tpin(instrument_id=iid, txn_type="BUY")
    assert transport.last_path == "/tpin/generate"

def test_open_browser_for_tpin_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = DhanOrdersAdapter(transport, wire)
    result = adapter.open_browser_for_tpin(instrument_id=iid, txn_type="BUY")
    assert "/tpin/generate" in transport.last_path
    assert transport.last_json.get("mode") == "BROWSER"

def test_edis_inquiry_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = DhanOrdersAdapter(transport, wire)
    result = adapter.edis_inquiry(instrument_id=iid, txn_type="BUY")
    assert "/edis/inquiry" in transport.last_path
```

**Green step**: Add `generate_tpin`, `open_browser_for_tpin`, `edis_inquiry` to `DhanOrdersAdapter`.

---

### 2.4 UpstoxOrdersAdapter — Full advanced order suite + order list + trade history

**Red step** (`test_upstox_orders_advanced.py`):
```python
def test_place_slice_order_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOrdersAdapter(transport, wire)
    adapter.place_slice_order(command=PlaceOrderCommand(...))
    assert transport.last_path == "/order/slice"

def test_place_super_order_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOrdersAdapter(transport, wire)
    adapter.place_super_order(body={...})
    assert transport.last_path == "/order/super"

def test_cancel_super_order_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOrdersAdapter(transport, wire)
    adapter.cancel_super_order(order_id="SO123", leg_name="ENTRY")
    assert transport.last_path == "/order/super/SO123/ENTRY"
    assert transport.last_method == "delete"

def test_modify_super_order_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOrdersAdapter(transport, wire)
    adapter.modify_super_order(order_id="SO123", body={...})
    assert transport.last_path == "/order/super/SO123"
    assert transport.last_method == "put"

def test_place_forever_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOrdersAdapter(transport, wire)
    adapter.place_forever(body={...})
    assert transport.last_path == "/order/forever"

def test_get_forever_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOrdersAdapter(transport, wire)
    adapter.get_forever()
    assert transport.last_path == "/order/forever"

def test_modify_forever_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOrdersAdapter(transport, wire)
    adapter.modify_forever(order_id="FO123", body={...})
    assert transport.last_path == "/order/forever/FO123"

def test_cancel_forever_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOrdersAdapter(transport, wire)
    adapter.cancel_forever(order_id="FO123")
    assert transport.last_path == "/order/forever/FO123"

def test_kill_switch_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOrdersAdapter(transport, wire)
    adapter.kill_switch(enable=True)
    assert transport.last_path == "/order/kill-switch"
    assert transport.last_json == {"enable": True}

def test_status_kill_switch_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOrdersAdapter(transport, wire)
    adapter.status_kill_switch()
    assert transport.last_path == "/order/kill-switch"
```

**Green step**: Add all methods to `UpstoxOrdersAdapter`.

### 2.5 UpstoxOrdersAdapter — `get_order_list`, `get_order_by_correlationID`, `get_trade_history`

**Red step**:
```python
def test_get_order_list_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOrdersAdapter(transport, wire)
    adapter.get_order_list(status="ALL", from_date="2026-07-01", to_date="2026-07-25")
    assert "/order/retrieve-all" in transport.last_path  # or appropriate endpoint

def test_get_order_by_correlation_id():
    transport = _FakeTransport()
    adapter = UpstoxOrdersAdapter(transport, wire)
    adapter.get_order_by_correlation_id("cid-123")
    assert "correlationId" in transport.last_params
```

---

### 2.6 UpstoxPortfolioAdapter — `get_fund_limits`, `convert_position`, `get_margin_requirement` (margin_calculator), `get_trade_book`, `get_ledger`

**Red step** (`test_upstox_portfolio_advanced.py`):
```python
def test_get_fund_limits_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxPortfolioAdapter(transport, wire, config=config)
    adapter.get_fund_limits()
    assert transport.last_path == "/user/get-funds-and-margin"
    # ... checks for the right sub-endpoint or params

def test_convert_position_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxPortfolioAdapter(transport, wire, config=config)
    adapter.convert_position(instrument_id=iid, from_product="MIS", to_product="CNC", quantity=10)
    assert "/portfolio/convert" in transport.last_path

def test_get_margin_calculator_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxPortfolioAdapter(transport, wire, config=config)
    adapter.get_margin_requirement(body={...})
    assert "/margin/calculator" in transport.last_path

def test_get_trade_book_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxPortfolioAdapter(transport, wire, config=config)
    adapter.get_trade_book()
    assert "/order/retrieve-all" in transport.last_path  # or appropriate trades endpoint

def test_get_ledger_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxPortfolioAdapter(transport, wire, config=config)
    adapter.get_ledger(from_date="2026-07-01", to_date="2026-07-25")
    assert "/ledger" in transport.last_path
```

**Green step**: Add methods to `UpstoxPortfolioAdapter`.

---

### 2.7 Upstox Adapters — Options surface (Dhan already has this)

**Red step** (`test_upstox_options_adapter.py`):
```python
def test_expiry_list_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOptionsAdapter(transport, wire)
    adapter.get_expiries(instrument_id=iid)
    assert "/option/expiry" in transport.last_path  # or appropriate endpoint

def test_option_chain_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOptionsAdapter(transport, wire)
    chain = adapter.get_option_chain(instrument_id=iid, expiry="2026-07-30")
    assert "/option/chain" in transport.last_path

def test_expired_options_data_calls_correct_endpoint():
    transport = _FakeTransport()
    adapter = UpstoxOptionsAdapter(transport, wire)
    result = adapter.get_expired_options_data(instrument_id=iid, ...)
    assert "/charts/rollingoption" in transport.last_path
```

**Note**: Upstox options API is different from Dhan's — need to check the actual Upstox API surface for options endpoints.

**Green step**: Create `UpstoxOptionsAdapter` and `UpstoxAdapters.__init__.py` exports, wire into `UpstoxConnection`.

---

## Phase 3: Connection-Level Wiring

### 3.1 Wire new sub-adapters into DhanConnection

**Red step** (`test_dhan_connection_wiring.py`):
```python
def test_modify_super_order_delegates_to_orders_adapter():
    conn = DhanConnection(config=DhanConfig(allow_live_orders=True))
    # Verify the adapter has the method (duck-type check)
    assert hasattr(conn.orders, 'modify_super_order')

def test_get_order_list_delegates_to_orders_adapter():
    conn = DhanConnection(config=DhanConfig(allow_live_orders=True))
    assert hasattr(conn.orders, 'get_order_list')
```

**Green step**: The methods already exist on the adapter; this test confirms wiring is correct.

### 3.2 Wire new sub-adapters into UpstoxConnection

**Red step** (`test_upstox_connection_wiring.py`):
```python
def test_super_order_methods_exist_on_orders_adapter():
    conn = UpstoxConnection(config=UpstoxConfig(allow_live_orders=True))
    assert hasattr(conn.orders, 'place_super_order')
    assert hasattr(conn.orders, 'cancel_super_order')
    assert hasattr(conn.orders, 'modify_super_order')
    # ... etc
```

### 3.3 Wire options adapter into both connections

**Red step**:
```python
def test_dhan_connection_has_options_adapter():
    conn = DhanConnection(config=DhanConfig())
    assert hasattr(conn, 'options')
    assert isinstance(conn.options, DhanOptionsAdapter)

def test_upstox_connection_has_options_adapter():
    conn = UpstoxConnection(config=UpstoxConfig())
    assert hasattr(conn, 'options')
    assert isinstance(conn.options, UpstoxOptionsAdapter)
```

---

## Phase 4: Gateway Facade

### 4.1 DhanGateway — Expose new methods

**Red step** (`test_dhan_gateway_advanced.py`):
```python
def test_modify_super_order_delegates_to_connection():
    gateway = DhanGateway(config=DhanConfig(allow_live_orders=True))
    # Mock the connection's orders adapter
    result = gateway.modify_super_order("SO123, command)
    assert gateway.connection.orders.modify_super_order.called

def test_get_order_list_delegates_to_connection():
    gateway = DhanGateway(config=DhanConfig(allow_live_orders=True))
    result = gateway.get_order_list(status="ALL")
    assert gateway.connection.orders.get_order_list.called

def test_get_order_by_correlation_id():
    gateway = DhanGateway(config=DhanConfig(allow_live_orders=True))
    result = gateway.get_order_by_correlation_id("cid-123")
    assert gateway.connection.orders.get_order_by_correlation_id.called
```

**Green step**: Add methods to `DhanGateway` that delegate to `self.connection.orders` and `self.connection.portfolio`.

### 4.2 UpstoxGateway — Expose missing methods

**Red step** (`test_upstox_gateway_advanced.py`):
```python
def test_get_order_list_delegates_to_connection():
    gateway = UpstoxGateway(config=UpstoxConfig(allow_live_orders=True))
    result = gateway.get_order_list(status="ALL")
    assert gateway.connection.orders.get_order_list.called

def test_get_trade_book_delegates_to_connection():
    gateway = UpstoxGateway(config=UpstoxConfig(allow_live_orders=True))
    result = gateway.get_trade_book()
    assert gateway.connection.portfolio.get_trade_book.called

def test_margin_calculator_delegates_to_connection():
    gateway = UpstoxGateway(config=UpstoxConfig(allow_live_orders=True))
    result = gateway.margin_calculator(body={...})
    assert gateway.connection.portfolio.get_margin_requirement.called

# ... etc for all Upstox gaps
```

**Green step**: Add methods to `UpstoxGateway`.

---

## Phase 5: Extensions Gap

### 5.1 SuperOrderExtension (Dhan)

**Red step** (`test_dhan_super_order_extension.py`):
```python
def test_super_order_extension_is_registered():
    gateway = DhanGateway(config=DhanConfig(allow_live_orders=True))
    ext = gateway.extension(DhanSuperOrderExtension)
    assert ext is not None
    assert ext.name == "super_order"

def test_super_order_extension_delegates_to_gateway():
    gateway = DhanGateway(config=DhanConfig(allow_live_orders=True))
    ext = gateway.extension(DhanSuperOrderExtension)
    # The extension should call gateway.place_super_order internally
    # or provide a typed interface on top of it
```

**Green step**: Create `DhanSuperOrderExtension`, `DhanForeverOrderExtension`, `DhanCommonExtensions` in `extensions.py`.

### 5.2 SuperOrderExtension (Upstox)

**Red step** (`test_upstox_super_order_extension.py`):
```python
def test_super_order_extension_is_registered():
    gateway = UpstoxGateway(config=UpstoxConfig(allow_live_orders=True))
    ext = gateway.extension(UpstoxSuperOrderExtension)
    assert ext is not None
```

**Green step**: Create `UpstoxSuperOrderExtension`, `UpstoxForeverOrderExtension`, `UpstoxCommonExtensions`.

### 5.3 CommonExtensions (shared broker-agnostic extensions)

**Red step** (`test_common_extensions.py`):
```python
def test_common_extensions_registry():
    exts = BrokerExtensions(DhanDepth20Extension(), DhanSuperOrderExtension())
    assert exts.get(DhanDepth20Extension) is not None
    assert exts.get(DhanSuperOrderExtension) is not None
```

---

## Phase 6: Live Feed Gap (MarketFeed/OrderUpdate/FullDepth)

### 6.1 WebSocket Feed Protocol

**Red step**:
```python
def test_market_feed_publishes_quote_updates():
    bus = MessageBus()
    quotes_received = []
    bus.subscribe(Quote, lambda msg: quotes_received.append(msg))
    # Wire a feed that publishes Quote messages
    # Assert quotes_received is populated

def test_order_update_publishes_order_events():
    bus = MessageBus()
    orders_received = []
    bus.subscribe(OrderUpdated, lambda msg: orders_received.append(msg))
    # Wire a feed that publishes OrderUpdated messages
```

**Note**: This is the largest gap — v2 has `stream`/`stream_order` but not the full MarketFeed/OrderUpdate/FullDepth protocol. This is infrastructure-heavy and may require a separate design session. For now, scope it as a thin protocol adapter.

---

## Test Infrastructure Improvements

### Enhanced `_FakeTransport`

Current `_FakeTransport` (from `test_dhan_options_parity.py`) only tracks `last_path`, `last_json`, `last_method` (implicitly via post/get). Extend to track:

```python
class _FakeTransport:
    def __init__(self):
        self.last_path = None
        self.last_method = None  # "get", "post", "put", "delete"
        self.last_json = None
        self.last_params = None  # query params
        self.last_headers = None
        self.responses = {}  # path -> response
```

### Shared Test Fixtures

Create `tests/conftest.py` for broker test fixtures:
- `fake_transport()` — configurable via `responses` dict
- `dhan_wire()` — pre-registered common instruments
- `upstox_wire()` — pre-registered common instruments
- `dhan_orders_adapter(fake_transport, dhan_wire)`
- `upstox_orders_adapter(fake_transport, upstox_wire)`
- etc.

### Parameterized Cross-Broker Tests

```python
@pytest.mark.parametrize("broker,gateway_class,config_class", [
    ("dhan", DhanGateway, DhanConfig),
    ("upstox", UpstoxGateway, UpstoxConfig),
])
def test_capabilities_include_advanced_orders(broker, gateway_class, config_class):
    gateway = gateway_class(config=config_class(allow_live_orders=True))
    caps = gateway.capabilities()
    # Both should eventually support these
```

---

## File Manifest (tests to create)

```
v2/tests/unit/plugins/brokers/
  test_dhan_wire_advanced.py          — Phase 1.1
  test_upstox_wire_advanced.py        — Phase 1.2
  test_dhan_orders_advanced.py        — Phase 2.1
  test_dhan_portfolio_advanced.py     — Phase 2.2
  test_dhan_edis.py                   — Phase 2.3
  test_upstox_orders_advanced.py      — Phase 2.4, 2.5
  test_upstox_portfolio_advanced.py   — Phase 2.6
  test_upstox_options.py              — Phase 2.7
  test_dhan_connection_wiring.py      — Phase 3.1
  test_upstox_connection_wiring.py    — Phase 3.2-3.3
  test_dhan_gateway_advanced.py       — Phase 4.1
  test_upstox_gateway_advanced.py     — Phase 4.2
  test_dhan_extensions.py             — Phase 5.1
  test_upstox_extensions.py           — Phase 5.2
  test_common_extensions.py           — Phase 5.3
  test_market_feed_protocol.py        — Phase 6
  test_broker_parity_advanced.py      — Cross-broker parity for shared features
```

---

## Execution Order (TDD cycles)

1. **Week 1**: Phase 1 (Wire adapters) — 2 test files, ~15 tests
2. **Week 2**: Phase 2 (Adapter layer) — Dhan first, then Upstox — 6 test files, ~40 tests
3. **Week 3**: Phases 3-4 (Connection wiring + Gateway facade) — 4 test files, ~20 tests
4. **Week 4**: Phase 5 (Extensions) + Phase 6 (Live feeds protocol) — 4 test files, ~20 tests
5. **Week 5**: Cross-broker parity + refactor + run full suite

Each week: red tests first, green implementation, refactor.

---

## Conventions to Follow

1. **No `MagicMock` / `unittest.mock.patch`** on safety-critical paths (order-gate, risk, parity) — use `_FakeTransport` plain stubs
2. **Tests mirror existing patterns** — `test_dhan_options_parity.py` is the template
3. **File naming**: `test_<broker>_<feature>.py`
4. **Integration tests** use `@pytest.mark.live` and real credentials (opt-in)
5. **import-linter** contracts must keep passing — no new violations
6. **Coverage**: broker tests ≥85% (per `pyproject.toml`)
7. **`ponytail:` comments** for any deliberate shortcuts with named ceiling/upgrade path
8. **`graphify update src`** after modifying code files under `src/`
