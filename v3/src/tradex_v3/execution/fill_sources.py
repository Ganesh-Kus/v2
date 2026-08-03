"""FillSource implementations — Simulated / Paper / Broker / Replay (F12, D-18).

Only the fill venue differs; the ExecutionEngine code path is identical across
modes. ``BrokerFillSource`` never invents FILLED from an ack id alone
(real-money safety) — it returns an ACK shell and waits for real fills.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any, Protocol, runtime_checkable
from uuid import uuid4

from tradex_v3.domain.enums import OrderStatus
from tradex_v3.domain.execution import Order, OrderRequest
from tradex_v3.domain.value_objects import CorrelationId, OrderId, Price


@runtime_checkable
class FillSource(Protocol):
    def submit(self, request: OrderRequest) -> Order: ...
    def cancel(self, order_id: OrderId) -> None: ...


def _fill_price(request: OrderRequest, fill_price: Price | None) -> Price:
    price = fill_price if fill_price is not None else request.price
    if price is None:
        raise ValueError("fill requires a price (LIMIT) or explicit fill_price")
    return price


def _filled_from_request(
    request: OrderRequest,
    *,
    order_id: OrderId | None = None,
    fill_price: Price | None = None,
) -> Order:
    """Build a FILLED order at the fill price (simulated venue)."""
    order = _pending_from_request(
        request, order_id=order_id, price=_fill_price(request, fill_price)
    )
    order = order.transition_to(OrderStatus.ACK)
    order = order.transition_to(OrderStatus.FILLED)
    return replace(order, filled_quantity=request.quantity)


def _ack_shell_from_request(
    request: OrderRequest,
    *,
    order_id: OrderId | None = None,
) -> Order:
    """Build an ACK shell — venue acknowledgement without a fill confirmation."""
    order = _pending_from_request(request, order_id=order_id, price=request.price)
    return order.transition_to(OrderStatus.ACK)


def _pending_from_request(
    request: OrderRequest,
    *,
    order_id: OrderId | None,
    price: Price | None,
) -> Order:
    return Order(
        order_id=order_id or OrderId(value=f"sim-{uuid4().hex[:12]}"),
        instrument=request.instrument,
        side=request.side,
        order_type=request.order_type,
        quantity=request.quantity,
        price=price,
        time_in_force=request.time_in_force,
        status=OrderStatus.PENDING,
        correlation_id=request.correlation_id,
        trigger_price=request.trigger_price,
        product_type=request.product_type,
        tag=request.tag,
        target_price=request.target_price,
        stop_loss_price=request.stop_loss_price,
        trailing_jump=request.trailing_jump,
    )


class SimulatedFillSource:
    """BACKTEST — immediate fill at the request price (or injected fill price)."""

    def __init__(self, fill_price: Price | None = None) -> None:
        self._fill_price = fill_price

    def submit(self, request: OrderRequest) -> Order:
        return _filled_from_request(request, fill_price=self._fill_price)

    def cancel(self, order_id: OrderId) -> None:
        return None


class PaperFillSource:
    """PAPER — delegates to a paper gateway when provided; else simulates."""

    def __init__(self, gateway: Any | None = None) -> None:
        self._gateway = gateway
        self._sim = SimulatedFillSource()

    def submit(self, request: OrderRequest) -> Order:
        if self._gateway is None:
            return self._sim.submit(request)
        result = self._place(self._gateway, request)
        if isinstance(result, Order):
            return result
        get = getattr(self._gateway, "get_order", None)
        if get is not None:
            return get(result)
        return _filled_from_request(request, order_id=result)

    def cancel(self, order_id: OrderId) -> None:
        if self._gateway is None:
            return
        cancel = getattr(self._gateway, "cancel_order", None)
        if cancel is not None:
            cancel(order_id)

    @staticmethod
    def _place(gateway: Any, request: OrderRequest) -> Order | OrderId:
        for name in ("submit_order", "place_order"):
            fn = getattr(gateway, name, None)
            if fn is not None:
                return fn(request)
        raise TypeError("paper gateway missing submit_order/place_order")


class BrokerFillSource:
    """LIVE — delegates to a BrokerAdapter; never invents FILLED from an ack id."""

    def __init__(self, adapter: Any | None = None) -> None:
        self._adapter = adapter
        self._submission_boundary_crossed = False

    @property
    def submission_boundary_crossed(self) -> bool:
        """Whether the current submit attempt crossed into the broker adapter."""
        return self._submission_boundary_crossed

    @property
    def position_projection_owned(self) -> bool:
        """Whether the adapter already applies fills to its own OMS projection."""
        return bool(getattr(self._adapter, "owns_position_projection", False))

    @property
    def position_projection_cache(self) -> Any | None:
        """Return the adapter's projection cache when it exposes one."""
        return getattr(self._adapter, "trading_cache", None)

    def submit(self, request: OrderRequest) -> Order:
        if self._adapter is None:
            raise ValueError("LIVE BrokerFillSource requires a broker adapter")
        self._submission_boundary_crossed = True
        result = self._adapter.submit_order(request)
        if isinstance(result, Order):
            return result
        order_id = result if isinstance(result, OrderId) else OrderId(value=str(result))
        # Deterministic simulators may expose a synchronous fill contract. Real
        # providers must not use a read-after-write lookup: eventual consistency
        # could turn an accepted order into a retryable error and permit a
        # duplicate submission. Reconciliation/order events own live updates.
        if bool(getattr(self._adapter, "synchronous_fill", False)):
            get = getattr(self._adapter, "get_order", None)
            if get is not None:
                return get(order_id)
        return _ack_shell_from_request(request, order_id=order_id)

    def cancel(self, order_id: OrderId) -> None:
        if self._adapter is None:
            raise ValueError("LIVE BrokerFillSource requires a broker adapter")
        self._adapter.cancel_order(order_id)


def _corr_key(key: CorrelationId | str) -> str:
    return str(key.value) if isinstance(key, CorrelationId) else str(key)


class ReplayFillSource:
    """REPLAY — returns recorded fills keyed by correlation_id."""

    def __init__(
        self,
        recorded_fills: Mapping[CorrelationId | str, Order] | None = None,
    ) -> None:
        self._fills: dict[str, Order] = {_corr_key(k): o for k, o in (recorded_fills or {}).items()}

    def submit(self, request: OrderRequest) -> Order:
        if request.correlation_id is None:
            raise KeyError("replay fill requires a correlation_id")
        key = _corr_key(request.correlation_id)
        order = self._fills.get(key)
        if order is None:
            raise KeyError(f"no recorded fill for correlation_id={key}")
        return order

    def cancel(self, order_id: OrderId) -> None:
        return None

    def record(self, correlation_id: CorrelationId, order: Order) -> None:
        self._fills[_corr_key(correlation_id)] = order


__all__ = [
    "BrokerFillSource",
    "FillSource",
    "PaperFillSource",
    "ReplayFillSource",
    "SimulatedFillSource",
]
