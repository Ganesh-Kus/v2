"""Upstox extras — news, fundamentals, IPO, mutual funds, payouts, market
intelligence (PCR/max-pain/OI/FII/DII/smartlist).

Read-only across the board except ``place_mf_order`` (buys MF units) and
``initiate_payout``/``modify_payout``/``cancel_payout`` (moves real money) —
those three must be gated behind ``allow_live_orders`` at the gateway layer
and are never exercised by read-only live probes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from plugins.brokers.upstox.wire import UpstoxWire

if TYPE_CHECKING:
    from plugins.brokers.common.transport import BaseTransport


class UpstoxExtrasAdapter:
    def __init__(self, transport: BaseTransport, wire: UpstoxWire) -> None:
        self._transport = transport
        self._wire = wire

    # ── News ──────────────────────────────────────────────────────────────

    def get_news(
        self,
        *,
        category: str = "holdings",
        symbol: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        instrument_keys: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch news via ``GET /news``."""
        params: dict[str, Any] = {"category": category}
        if instrument_keys and category == "instrument_keys":
            params["instrument_keys"] = ",".join(instrument_keys)
        if symbol:
            params["symbol"] = symbol
        if from_date:
            params["from"] = from_date
        if to_date:
            params["to"] = to_date
        native = self._transport.get("/news", params=params)
        if isinstance(native, dict):
            data = native.get("data", {})
            if isinstance(data, dict):
                out: list[Any] = []
                for items in data.values():
                    if isinstance(items, list):
                        out.extend(items)
                return out
            if isinstance(data, list):
                return data
        if isinstance(native, list):
            return native
        return []

    # ── Fundamentals ──────────────────────────────────────────────────────

    def get_financials(self, isin: str, statement: str = "P&L") -> dict[str, Any]:
        """Fetch financial statements via ``GET /fundamentals/{isin}/{statement}``."""
        native = self._transport.get(f"/fundamentals/{isin}/{statement}")
        data = native.get("data", native) if isinstance(native, dict) else native
        return data if isinstance(data, dict) else {}

    def get_balance_sheet(self, isin: str) -> dict[str, Any]:
        return self.get_financials(isin, statement="balance_sheet")

    def get_pnl(self, isin: str) -> dict[str, Any]:
        return self.get_financials(isin, statement="P&L")

    def get_cash_flow(self, isin: str) -> dict[str, Any]:
        return self.get_financials(isin, statement="cash_flow")

    def get_ratios(self, isin: str) -> dict[str, Any]:
        return self.get_financials(isin, statement="ratios")

    # ── IPO ───────────────────────────────────────────────────────────────

    def get_ipo_data(self, status: str = "open") -> list[dict[str, Any]]:
        """Fetch IPO listings via ``GET /ipos``."""
        native = self._transport.get("/ipos", params={"status": status})
        if isinstance(native, list):
            return native
        if isinstance(native, dict):
            data = native.get("data")
            return data if isinstance(data, list) else []
        return []

    # ── Mutual funds ──────────────────────────────────────────────────────

    def get_mf_holdings(self) -> list[dict[str, Any]]:
        """Fetch mutual-fund holdings via ``GET /mutual-funds/holdings``."""
        native = self._transport.get("/mutual-funds/holdings")
        if isinstance(native, list):
            return native
        if isinstance(native, dict):
            data = native.get("data")
            return data if isinstance(data, list) else []
        return []

    def place_mf_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Buy mutual fund units via ``POST /mutual-funds/order``.

        Moves real money — the gateway must gate this behind
        ``allow_live_orders``; never exercised by a read-only live probe.
        """
        native = self._transport.post("/mutual-funds/order", json=payload)
        return native.get("data", native) if isinstance(native, dict) else native

    # ── Payouts ───────────────────────────────────────────────────────────

    def get_payouts(self) -> list[dict[str, Any]]:
        """Fetch payout history via ``GET /payments/payouts``."""
        native = self._transport.get("/payments/payouts")
        if isinstance(native, list):
            return native
        if isinstance(native, dict):
            data = native.get("data")
            return data if isinstance(data, list) else []
        return []

    def initiate_payout(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Withdraw funds via ``POST /payments/payouts``.

        Moves real money — the gateway must gate this behind
        ``allow_live_orders``; never exercised by a read-only live probe.
        """
        native = self._transport.post("/payments/payouts", json=payload)
        return native.get("data", native) if isinstance(native, dict) else native

    def modify_payout(self, payout_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Modify a pending payout via ``PUT /payments/payouts/{payout_id}``."""
        native = self._transport.put(f"/payments/payouts/{payout_id}", json=payload)
        return native.get("data", native) if isinstance(native, dict) else native

    def cancel_payout(self, payout_id: str) -> dict[str, Any]:
        """Cancel a pending payout via ``DELETE /payments/payouts/{payout_id}``."""
        native = self._transport.delete(f"/payments/payouts/{payout_id}")
        return native.get("data", native) if isinstance(native, dict) else native

    # ── Market intelligence ───────────────────────────────────────────────

    def get_pcr(
        self, instrument_key: str, expiry: str, date: str, *, bucket_interval: int = 1
    ) -> dict[str, Any]:
        """Put-call ratio via ``GET /market/pcr``."""
        native = self._transport.get(
            "/market/pcr",
            params={
                "instrument_key": instrument_key,
                "expiry": expiry,
                "date": date,
                "bucket_interval": bucket_interval,
            },
        )
        return native.get("data", native) if isinstance(native, dict) else native

    def get_max_pain(
        self, instrument_key: str, expiry: str, date: str, *, bucket_interval: int = 1
    ) -> dict[str, Any]:
        """Max-pain strike via ``GET /market/max-pain``."""
        native = self._transport.get(
            "/market/max-pain",
            params={
                "instrument_key": instrument_key,
                "expiry": expiry,
                "date": date,
                "bucket_interval": bucket_interval,
            },
        )
        return native.get("data", native) if isinstance(native, dict) else native

    def get_oi(self, instrument_key: str, expiry: str, date: str) -> dict[str, Any]:
        """Open interest via ``GET /market/oi``."""
        native = self._transport.get(
            "/market/oi",
            params={"instrument_key": instrument_key, "expiry": expiry, "date": date},
        )
        return native.get("data", native) if isinstance(native, dict) else native

    def get_fii_flow(
        self, *, data_type: str = "NSE_FO|INDEX_FUTURES", interval: str = "1D"
    ) -> dict[str, Any]:
        """FII flow via ``GET /market/fii``."""
        native = self._transport.get(
            "/market/fii", params={"data_type": data_type, "interval": interval}
        )
        return native.get("data", native) if isinstance(native, dict) else native

    def get_dii_flow(self, *, interval: str = "1D") -> dict[str, Any]:
        """DII flow via ``GET /market/dii``."""
        native = self._transport.get(
            "/market/dii", params={"data_type": "NSE_EQ|CASH", "interval": interval}
        )
        return native.get("data", native) if isinstance(native, dict) else native

    def get_smartlist_futures(
        self,
        *,
        asset_type: str = "INDEX",
        category: str = "TOP_TRADED",
        page_number: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """Smartlist futures via ``GET /market/smartlist/futures``."""
        native = self._transport.get(
            "/market/smartlist/futures",
            params={
                "asset_type": asset_type,
                "category": category,
                "page_number": page_number,
                "page_size": page_size,
            },
        )
        return native.get("data", native) if isinstance(native, dict) else native

    def get_smartlist_options(
        self,
        *,
        asset_type: str = "INDEX",
        category: str = "TOP_TRADED",
        page_number: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """Smartlist options via ``GET /market/smartlist/options``."""
        native = self._transport.get(
            "/market/smartlist/options",
            params={
                "asset_type": asset_type,
                "category": category,
                "page_number": page_number,
                "page_size": page_size,
            },
        )
        return native.get("data", native) if isinstance(native, dict) else native
