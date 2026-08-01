"""v3 broker plugins: concrete BrokerAdapter implementations (F18-F20).

Each adapter is a clean-room reimplementation of the legacy broker plugin
surface, satisfying the frozen ``BrokerAdapter`` protocol (WS-C) with a
truthful ``capabilities`` table.
"""

from tradex_v3.brokers.dhan import DhanBroker
from tradex_v3.brokers.paper import PaperBroker
from tradex_v3.brokers.upstox import UpstoxBroker

__all__ = ["DhanBroker", "PaperBroker", "UpstoxBroker"]
