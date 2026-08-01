# Instrument Identity, Broker Mapping, and Symbol Standards

## 1. Goal

This document defines the canonical identity model for instruments and the mapping contract between canonical IDs and broker-native IDs such as `security_id`, `instrument_key`, and provider-specific symbol variants.

This is a critical part of the v3 framework contract because symbol identity bugs are among the most expensive correctness issues in trading systems.

## 2. Design rule

The framework must use one canonical identity model everywhere:

- canonical application identity: `InstrumentId`
- canonical symbol standard: uppercase, trimmed symbol
- canonical exchange standard: uppercase exchange code
- broker-native IDs stay inside broker adapters and wire layers only
- broker-to-canonical mapping is explicit and reversible

No strategy or app layer may depend on broker-native tokens such as `security_id`, `instrument_key`, or provider-specific trading symbol strings.

## 3. Canonical ID model

The canonical instrument identity is:

```python
InstrumentId(
    exchange="NSE",
    underlying="RELIANCE",
    expiry=20260731,
    strike=Decimal("2500"),
    right="CE",
    kind="OPTION",
)
```

Canonical serialization format:

```text
EXCHANGE:UNDERLYING[:EXPIRY(YYYYMMDD)[:STRIKE][:RIGHT]]
```

Examples:
- `NSE:RELIANCE`
- `NSE:NIFTY`
- `NFO:NIFTY:20260730:FUT`
- `NFO:NIFTY:20260730:25000:CE`

This format is already reflected in the codebase and must remain the single canonical identity across the runtime.

## 4. Standard symbol normalization

The framework must enforce the following rules:

- trim whitespace
- uppercase symbols
- normalize exchange names to uppercase
- strip common exchange/series suffixes when deriving a canonical symbol
- preserve the real underlying for broker mapping but keep one canonical object identity

Examples:
- `reliance` -> `RELIANCE`
- `nse` -> `NSE`
- `reliance-eq` -> `RELIANCE`
- `nifty 50` -> `NIFTY 50` only if accepted by the provider; otherwise normalize to the underlying canonical value used by the instrument master

The canonical symbol-normalization source of truth is:
- `src/domain/symbols.py`
- `normalize_symbol()`
- `normalize_exchange()`
- `make_position_key()`

## 5. Broker-native mapping boundary

Broker-specific IDs are treated as implementation details and are not part of the canonical framework contract.

Examples:
- Dhan: `security_id`, `segment`, `symbol`, `custom_symbol`, `trading_symbol`
- Upstox: `instrument_key`, `exchange_token`, `tradingsymbol`, `isin`, `segment`

These are translated at the adapter boundary:
- `src/plugins/brokers/common/instruments.py`
- `src/plugins/brokers/dhan/wire.py`
- `src/plugins/brokers/upstox/wire.py`

### Required mapping behavior

- canonical `InstrumentId` -> broker-native key
- broker-native key -> canonical `InstrumentId`
- reverse lookup should be O(1) or near-O(1) via indexed lookup tables
- alias variants must produce the same canonical `InstrumentId`
- collisions must be avoided by including exchange and option metadata in the canonical key structure

## 6. Canonical instrument registry

The system must maintain a shared in-memory instrument registry that stores:
- canonical `InstrumentId`
- broker alias keys
- symbol aliases
- exchange metadata
- instrument type metadata
- expiry / strike / right metadata when relevant

The registry must one-way map:

```text
canonical InstrumentId -> broker-native refs
broker-native refs -> canonical InstrumentId
```

This is the contract the framework should enforce for all provider adapters.

## 7. Exact rules for alias and symbol mapping

### 7.1 Equity and index naming
- `NSE:RELIANCE` and `NSE:RELIANCE-EQ` resolve to the same canonical instrument
- `NSE:NIFTY` and `NSE:NIFTY-INDEX` resolve to the same canonical instrument when provider conventions require it

### 7.2 Futures and options
- futures use `expiry` + `right="FUT"`
- options use `expiry` + `strike` + `right="CE" | "PE"`
- option alias keys must also resolve to the same canonical contract despite broker shorthand differences

### 7.3 Multi-broker identity safety
- the same symbol may exist across multiple exchanges or segments
- exchange is part of canonical identity
- same physical contract across two providers still resolves to the same canonical `InstrumentId` when the underlying contract is equivalent

## 8. Security ID handling policy

The framework must never assume that a broker `security_id` is globally unique across all brokers or all segments.

Therefore:
- `security_id` is not the canonical identity
- `security_id` is only resolver data inside the adapter layer
- the canonical ID must be built from exchange + underlying + expiry + strike + right
- provider registration must maintain a reversible mapping, not just one-way translation

## 9. Required adapter contract

Each adapter must implement:

```python
class WireAdapter(Protocol):
    def instrument_key(self, instrument_id: InstrumentId) -> str: ...
    def reverse_instrument_key(self, wire_key: str) -> InstrumentId | None: ...
    def register(self, instrument_id: InstrumentId, wire: dict[str, Any]) -> None: ...
```

This contract ensures the broker-specific translation surface remains explicit and testable.

## 10. Validation rules

The implementation should reject invalid mappings when:
- duplicated canonical IDs map to conflicting broker-native keys
- a provider returns a symbol with ambiguous exchange or contract semantics
- two different canonical contracts collapse to the same provider key
- a symbol alias resolves to more than one canonical instrument

## 11. Scope for v3 implementation

The v3 implementation must include:
- canonical `InstrumentId` model
- canonical symbol normalization helpers
- instrument resolver registry
- provider wire adapters for Dhan and Upstox
- alias resolution and reverse mapping tests
- integration tests proving canonical IDs survive provider translation

## 12. Acceptance criteria

The implementation is complete when:
- every instrument in the app is represented by a canonical `InstrumentId`
- no app code depends on Dhan/Upstox `security_id` or `instrument_key` values
- symbol normalization is centralized and consistent
- provider translations are reversible
- duplicate or ambiguous instrument mappings fail loudly
- the same contract resolves identically across live, paper, and replay modes
