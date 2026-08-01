"""Datalake source selection (F16): datalake-first, broker fallback."""

from __future__ import annotations

from enum import StrEnum

from tradex_v3.datalake.catalog import DataCatalog
from tradex_v3.domain.enums import Timeframe
from tradex_v3.domain.value_objects import InstrumentId


class DataSourceKind(StrEnum):
    DATALAKE = "DATALAKE"
    BROKER_HISTORICAL = "BROKER_HISTORICAL"
    LIVE = "LIVE"
    REPLAY = "REPLAY"


class SourceSelectionPolicy:
    """Prefer the datalake when bars exist for the instrument, else broker history."""

    def __init__(self, catalog: DataCatalog) -> None:
        self._catalog = catalog

    def select(self, instrument_id: InstrumentId, timeframe: Timeframe) -> DataSourceKind:
        if self._catalog.has_bars(str(instrument_id)):
            return DataSourceKind.DATALAKE
        return DataSourceKind.BROKER_HISTORICAL


__all__ = ["DataSourceKind", "SourceSelectionPolicy"]
