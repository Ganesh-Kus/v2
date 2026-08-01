# Broker Capability Model

## 1. Purpose

This document defines the capability model for broker adapters in v3.

Each provider declares what it supports so the runtime can handle advanced features safely.

The capability model must reflect the actual broker surfaces already implemented in the repository, not just a generic idealized feature list.

## 2. Actual broker capability baseline

The current codebase already exposes the following real capability baselines:

### Dhan
- market, limit, stop order support
- modify and cancel support
- slice-order support
- super-order support
- forever-order support
- eDIS support
- batch market data support
- future chain support
- kill switch support
- no portfolio stream
- max_batch_size: 1000

### Upstox
- market, limit, stop order support
- modify and cancel support
- forever-order support
- slice-order support
- kill-switch support
- portfolio stream support
- batch market data support
- future chain support
- news and fundamentals support
- no super-order support
- max_batch_size: 500

### Paper / local simulation
- conservative defaults for non-network execution
- supports order placement and local cancel/modify flows
- no claim of advanced broker-only surfaces unless implemented/tested

The v3 capability model should encode these exact behaviors rather than assume all brokers support a single universal feature set.

## 3. Capability schema

```python
class BrokerCapabilities:
    supports_market_order: bool
    supports_limit_order: bool
    supports_stop_order: bool
    supports_modify: bool
    supports_cancel: bool
    supports_option_chain: bool
    supports_future_chain: bool
    supports_super_order: bool
    supports_forever_order: bool
    supports_slice_order: bool
    supports_edis: bool
    supports_portfolio_stream: bool
    supports_batch_market_data: bool
    supports_kill_switch: bool
    max_batch_size: int
    supported_asset_classes: set[AssetClass]
```

## 4. Provider capability matrix

### Dhan
- market order: yes
- limit order: yes
- stop order: yes
- modify: yes
- cancel: yes
- super order: yes
- forever order: yes
- eDIS: yes
- batch market data: yes
- portfolio stream: no

### Upstox
- market order: yes
- limit order: yes
- stop order: yes
- modify: yes
- cancel: yes
- super order: no
- forever order: yes
- eDIS: no
- batch market data: yes
- portfolio stream: yes

### Paper
- market order: yes
- limit order: yes
- modify: yes
- cancel: yes
- option chain: depends on market data simulation
- kill switch: yes

## 5. Capability rules

- advanced features are never used without capability checks
- capability checks are enforced at runtime
- feature access should fail with CapabilityNotSupportedError when unavailable
- feature support must be documented for each provider

## 6. Runtime use

```python
if not broker.capabilities.supports_super_order:
    raise CapabilityNotSupportedError("super_order")
```

## 7. Why this matters

This prevents:
- feature leaks into generic strategy code
- provider-specific assumptions in the app layer
- runtime crashes from unsupported broker actions

## 8. Acceptance criteria

- every provider declares a capability profile
- runtime checks capabilities before advanced broker operations
- strategy code depends only on the capability contract, not raw provider quirks
