"""Typed v3 error model (FDS 05 §8, decisions D-8).

Every public service raises these stable domain exceptions instead of
broker-native or generic exceptions. ``CapabilityNotSupportedError`` is the
capability-loud failure used when a provider does not implement a feature —
never a silent ``[]`` return or bare ``NotImplementedError``.
"""

from __future__ import annotations


class SDKError(Exception):
    """Base class for all v3 SDK errors."""


class AuthenticationError(SDKError):
    """Authentication or token refresh failed."""


class RateLimitError(SDKError):
    """Provider rate limit exceeded (local or remote)."""


class BrokerUnavailableError(SDKError):
    """Broker/transport unavailable or unhealthy."""


class OrderRejectedError(SDKError):
    """Order rejected by the provider or risk layer."""


class OrderSubmissionUnknownError(SDKError):
    """The venue may have accepted an order, but its final submission outcome is unknown."""


class InstrumentNotFoundError(SDKError):
    """Instrument could not be resolved."""


class CapabilityNotSupportedError(SDKError):
    """The active provider does not support the requested feature."""


class SessionStateError(SDKError):
    """Operation not allowed in the current session lifecycle state."""


__all__ = [
    "AuthenticationError",
    "BrokerUnavailableError",
    "CapabilityNotSupportedError",
    "InstrumentNotFoundError",
    "OrderRejectedError",
    "OrderSubmissionUnknownError",
    "RateLimitError",
    "SDKError",
    "SessionStateError",
]
