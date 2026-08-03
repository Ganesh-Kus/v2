"""v3 canonical domain package.

Owns entities, value objects, enums, and errors. Never imports broker or
infrastructure code (clean-room, layering enforced by import-linter).
"""

from tradex_v3.domain.enums import (
    AssetClass,
    BrokerId,
    ExchangeId,
    InstrumentType,
    OrderSide,
    OrderStatus,
    OrderType,
    ProductType,
    Timeframe,
    TimeInForce,
)
from tradex_v3.domain.errors import (
    AuthenticationError,
    BrokerUnavailableError,
    CapabilityNotSupportedError,
    InstrumentNotFoundError,
    OrderRejectedError,
    OrderSubmissionUnknownError,
    RateLimitError,
    SDKError,
    SessionStateError,
)
from tradex_v3.domain.execution import (
    Account,
    AccountSnapshot,
    Fill,
    Order,
    OrderReceipt,
    OrderRequest,
    PortfolioSnapshot,
    Position,
)
from tradex_v3.domain.instruments import (
    Commodity,
    Currency,
    Equity,
    Future,
    Index,
    Instrument,
    InstrumentMeta,
    Option,
)
from tradex_v3.domain.market import OHLC, Candle, Depth, HistoricalSeries, Quote
from tradex_v3.domain.options import Expiry, OptionChain, OptionPair
from tradex_v3.domain.strategy import (
    Condition,
    ScannerDefinition,
    ScannerResult,
    Signal,
    StrategyContext,
)
from tradex_v3.domain.value_objects import (
    AccountId,
    CorrelationId,
    InstrumentId,
    Money,
    OrderId,
    Price,
    ProviderMetadata,
    Quantity,
)

__all__ = [
    # enums
    "AssetClass",
    "BrokerId",
    "ExchangeId",
    "InstrumentType",
    "OrderSide",
    "OrderStatus",
    "OrderType",
    "ProductType",
    "TimeInForce",
    "Timeframe",
    # errors
    "AuthenticationError",
    "BrokerUnavailableError",
    "CapabilityNotSupportedError",
    "InstrumentNotFoundError",
    "OrderRejectedError",
    "OrderSubmissionUnknownError",
    "RateLimitError",
    "SDKError",
    "SessionStateError",
    # instruments
    "Commodity",
    "Currency",
    "Equity",
    "Future",
    "Index",
    "Instrument",
    "InstrumentMeta",
    "Option",
    # market
    "Candle",
    "Depth",
    "HistoricalSeries",
    "OHLC",
    "Quote",
    # options
    "Expiry",
    "OptionChain",
    "OptionPair",
    # execution
    "Account",
    "AccountSnapshot",
    "Fill",
    "Order",
    "OrderReceipt",
    "OrderRequest",
    "PortfolioSnapshot",
    "Position",
    # strategy
    "Condition",
    "ScannerDefinition",
    "ScannerResult",
    "Signal",
    "StrategyContext",
    # value objects
    "AccountId",
    "CorrelationId",
    "InstrumentId",
    "Money",
    "OrderId",
    "Price",
    "ProviderMetadata",
    "Quantity",
]
