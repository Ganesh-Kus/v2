"""Domain ports — Protocols only; no I/O implementations.

NOTE: this package previously imported several port modules that were never
created (event_bus, fill_source, idempotency_guard, portfolio_model,
risk_model, data_adapter). Those imports were dead — nothing in src defines
or references them — so they have been dropped. Only the port modules that
actually exist on disk are re-exported here.
"""

from __future__ import annotations

from domain.ports.audit_sink import AuditSink
from domain.ports.broker_adapter import BrokerAdapter
from domain.ports.clock import Clock
from domain.ports.message_bus import MessageBusPort
from domain.ports.message_log import MessageLog
from domain.ports.order_store import OrderStore
from domain.ports.position_store import PositionStore
from domain.ports.quote_store import QuoteStore
from domain.ports.strategy import Strategy
from domain.ports.types import (
    BrokerSnapshot,
    CancelResult,
    IdempotencyResult,
    OrderResult,
    PortfolioContext,
    RiskContext,
    Signal,
    StartEvent,
    StopEvent,
    Subscription,
)
from domain.ports.wire_adapter import WireAdapter

# Backward-compatible aliases for existing codebase references.
BrokerAdapterPort = BrokerAdapter
WireAdapterPort = WireAdapter
MessageLogPort = MessageLog
OrderStorePort = OrderStore
PositionStorePort = PositionStore
QuoteStorePort = QuoteStore

__all__ = [
    # Spec names
    "AuditSink",
    "BrokerAdapter",
    "Clock",
    "MessageBusPort",
    "MessageLog",
    "OrderStore",
    "PositionStore",
    "QuoteStore",
    "Strategy",
    "WireAdapter",
    # Supporting types
    "BrokerSnapshot",
    "CancelResult",
    "IdempotencyResult",
    "OrderResult",
    "PortfolioContext",
    "RiskContext",
    "Signal",
    "StartEvent",
    "StopEvent",
    "Subscription",
    # Backward-compatible aliases
    "BrokerAdapterPort",
    "WireAdapterPort",
    "MessageLogPort",
    "OrderStorePort",
    "PositionStorePort",
    "QuoteStorePort",
]
