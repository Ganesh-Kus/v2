"""v3 broker plugins: concrete BrokerAdapter implementations (F18-F20).

Each adapter is a clean-room reimplementation of the legacy broker plugin
surface, satisfying the frozen ``BrokerAdapter`` protocol (WS-C) with a
truthful ``capabilities`` table.
"""

from tradex_v3.brokers.dhan import DhanBroker
from tradex_v3.brokers.dhan_client import DhanApiClient
from tradex_v3.brokers.paper import PaperBroker
from tradex_v3.brokers.upstox import UpstoxBroker
from tradex_v3.brokers.upstox_client import UpstoxApiClient

__all__ = [
    "DhanApiClient",
    "DhanBroker",
    "PaperBroker",
    "UpstoxApiClient",
    "UpstoxBroker",
]
