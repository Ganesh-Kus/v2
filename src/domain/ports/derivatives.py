"""Optional broker capability for derivative discovery."""

from __future__ import annotations

from datetime import date
from typing import Any, Protocol

from domain.derivatives import ExpirySelection, OptionChainRequest, StrikeSelectionRequest
from domain.value_objects import InstrumentId


class DerivativesProvider(Protocol):
    def select_expiry(self, request: ExpirySelection) -> date: ...

    def select_strike(self, request: StrikeSelectionRequest) -> InstrumentId: ...

    def get_option_chain(self, request: OptionChainRequest) -> Any: ...
