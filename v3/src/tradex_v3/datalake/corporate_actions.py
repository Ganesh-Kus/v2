"""Corporate actions store (F28): split ratios and price adjustment."""

from __future__ import annotations


class CorporateActionStore:
    """In-memory corporate-action ledger with deterministic adjustment."""

    def __init__(self) -> None:
        self._splits: dict[str, float] = {}

    def record_split(self, symbol: str, ratio: float) -> None:
        if ratio <= 0:
            raise ValueError("split ratio must be positive")
        self._splits[symbol.strip().upper()] = float(ratio)

    def adjust_price(
        self,
        price: float,
        *,
        symbol: str | None = None,
        ratio: float | None = None,
    ) -> float:
        if ratio is not None:
            if ratio <= 0:
                raise ValueError("split ratio must be positive")
            return price / ratio
        if symbol is None:
            raise ValueError("either symbol or ratio is required")
        key = symbol.strip().upper()
        if key not in self._splits:
            raise KeyError(symbol)
        return price / self._splits[key]


__all__ = ["CorporateActionStore"]
