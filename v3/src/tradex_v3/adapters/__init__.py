"""WS-C: adapter contracts — capabilities, protocols, wire mapping."""

from tradex_v3.adapters.capabilities import (
    BrokerCapabilities,
    dhan_capabilities,
    paper_capabilities,
    require_capability,
    upstox_capabilities,
)
from tradex_v3.adapters.protocols import BrokerAdapter, ExtensionAdapter
from tradex_v3.adapters.wire import (
    InstrumentRegistry,
    WireAdapter,
    normalize_exchange,
    normalize_symbol,
)

__all__ = [
    "BrokerAdapter",
    "BrokerCapabilities",
    "ExtensionAdapter",
    "InstrumentRegistry",
    "WireAdapter",
    "dhan_capabilities",
    "normalize_exchange",
    "normalize_symbol",
    "paper_capabilities",
    "require_capability",
    "upstox_capabilities",
]
