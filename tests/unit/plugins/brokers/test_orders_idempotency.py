"""Regression: order placement is idempotent by correlation_id (F2).

Mirrors legacy IdempotencyCache.reserve -> post -> commit semantics: a
repeated place_order with the same correlation_id must not send a second
HTTP POST (which would duplicate the broker order on retry/restart).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from domain.commands import PlaceOrderCommand
from domain.entities import Order
from domain.enums import OrderSide, OrderStatus, OrderType, TimeInForce
from domain.value_objects import CorrelationId, InstrumentId, OrderId, Quantity
from plugins.brokers.dhan.adapters.orders import DhanOrdersAdapter
from plugins.brokers.dhan.wire import DhanWire
from plugins.brokers.upstox.adapters.orders import UpstoxOrdersAdapter
from plugins.brokers.upstox.wire import UpstoxWire
from shared.errors import OrderStateUncertain, OrderSubmissionUncertain


class _FakeTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.last_get_params: dict[str, object] | None = None
        self.fail_get = False
        self.fail_post = False
        self.order_rows: list[dict[str, object]] = []

    def post(self, path: str, **kwargs: object) -> dict:
        self.calls.append(("POST", path))
        if self.fail_post:
            raise TimeoutError("broker response unavailable after submission")
        return {"orderId": "O123", "order_id": "O123"}

    def get(self, path: str, **kwargs: object) -> dict:
        self.calls.append(("GET", path))
        self.last_get_params = kwargs.get("params")  # type: ignore[assignment]
        if self.fail_get:
            raise TimeoutError("broker response unavailable")
        if path == "/order/retrieve-all":
            return self.order_rows
        return {}

    def put(self, path: str, **kwargs: object) -> dict:
        self.calls.append(("PUT", path))
        return {}

    def delete(self, path: str, **kwargs: object) -> dict:
        self.calls.append(("DELETE", path))
        return {}


def _cmd(cid: CorrelationId) -> PlaceOrderCommand:
    return PlaceOrderCommand(
        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=Quantity(value=Decimal(1)),
        price=None,
        time_in_force=TimeInForce.DAY,
        correlation_id=cid,
    )


def test_dhan_place_order_is_idempotent() -> None:
    t = _FakeTransport()
    w = DhanWire(client_id="x")
    w.register_security(InstrumentId.parse("NSE:RELIANCE"), "2885")
    adapter = DhanOrdersAdapter(t, w)
    cid = CorrelationId(value=uuid.uuid4())
    adapter.place_order(_cmd(cid))
    adapter.place_order(_cmd(cid))  # same correlation_id
    posts = [c for c in t.calls if c[0] == "POST"]
    assert len(posts) == 1  # only one POST for one unique cid


def test_upstox_place_order_is_idempotent() -> None:
    t = _FakeTransport()
    w = UpstoxWire()
    w.register_key(InstrumentId.parse("NSE:RELIANCE"), "NSE_EQ|INE002A01018")
    adapter = UpstoxOrdersAdapter(t, w)
    cid = CorrelationId(value=uuid.uuid4())
    adapter.place_order(_cmd(cid))
    adapter.place_order(_cmd(cid))
    posts = [c for c in t.calls if c[0] == "POST"]
    assert len(posts) == 1


def test_post_transport_failure_marks_correlation_unresolved() -> None:
    t = _FakeTransport()
    t.fail_post = True
    w = DhanWire(client_id="x")
    w.register_security(InstrumentId.parse("NSE:RELIANCE"), "2885")
    adapter = DhanOrdersAdapter(t, w)
    cid = CorrelationId(value=uuid.uuid4())

    try:
        adapter.place_order(_cmd(cid))
    except OrderSubmissionUncertain as exc:
        assert "reconciliation" in str(exc).lower()
    else:
        raise AssertionError("ambiguous transport failure must require reconciliation")

    assert adapter._idempotency.is_unresolved(str(cid.value)) is True
    assert [c for c in t.calls if c[0] == "POST"] == [("POST", "/orders")]


def test_post_ack_parse_failure_marks_correlation_unresolved() -> None:
    class _BadAckAdapter(DhanOrdersAdapter):
        def _parse_place_ack(self, ack: dict) -> OrderId:
            raise ValueError("malformed broker acknowledgement")

    t = _FakeTransport()
    w = DhanWire(client_id="x")
    w.register_security(InstrumentId.parse("NSE:RELIANCE"), "2885")
    adapter = _BadAckAdapter(t, w)
    cid = CorrelationId(value=uuid.uuid4())

    try:
        adapter.place_order(_cmd(cid))
    except OrderSubmissionUncertain as exc:
        assert str(cid.value) in str(exc)
    else:
        raise AssertionError("ambiguous placement must require reconciliation")

    assert adapter._idempotency.is_unresolved(str(cid.value)) is True
    try:
        adapter.place_order(_cmd(cid))
    except OrderSubmissionUncertain as exc:
        assert "reconciliation" in str(exc).lower()
    else:
        raise AssertionError("unresolved placement must not be retried")
    assert [c for c in t.calls if c[0] == "POST"] == [("POST", "/orders")]


def test_cached_order_fetch_failure_raises_uncertainty() -> None:
    t = _FakeTransport()
    w = DhanWire(client_id="x")
    w.register_security(InstrumentId.parse("NSE:RELIANCE"), "2885")
    adapter = DhanOrdersAdapter(t, w)
    cid = CorrelationId(value=uuid.uuid4())
    order_id = adapter.place_order(_cmd(cid))
    t.fail_get = True

    try:
        adapter.get_order(order_id)
    except OrderStateUncertain as exc:
        assert order_id.value in str(exc)
    else:
        raise AssertionError("stale cached order must not be returned as current truth")


def test_upstox_cached_order_fetch_failure_preserves_query_and_raises_uncertainty() -> None:
    t = _FakeTransport()
    w = UpstoxWire()
    w.register_key(InstrumentId.parse("NSE:RELIANCE"), "NSE_EQ|INE002A01018")
    adapter = UpstoxOrdersAdapter(t, w)
    cid = CorrelationId(value=uuid.uuid4())
    order_id = adapter.place_order(_cmd(cid))
    t.fail_get = True

    try:
        adapter.get_order(order_id)
    except OrderStateUncertain as exc:
        assert order_id.value in str(exc)
    else:
        raise AssertionError("stale cached order must not be returned as current truth")
    assert t.last_get_params == {"order_id": order_id.value}


def test_dhan_correlation_lookup_resolves_unresolved_submission() -> None:
    t = _FakeTransport()
    w = DhanWire(client_id="x")
    w.register_security(InstrumentId.parse("NSE:RELIANCE"), "2885")

    class _LookupAdapter(DhanOrdersAdapter):
        def _parse_fetch_order(self, native: dict) -> Order:
            return Order(
                order_id=OrderId(value="O123"),
                instrument_id=InstrumentId.parse("NSE:RELIANCE"),
                side=OrderSide.BUY,
                order_type=OrderType.MARKET,
                quantity=Quantity(value=Decimal(1)),
                price=None,
                time_in_force=TimeInForce.DAY,
                status=OrderStatus.SUBMITTED,
                correlation_id=CorrelationId(value=uuid.UUID(cid)),
            )

    adapter = _LookupAdapter(t, w)
    cid = str(uuid.uuid4())
    adapter._idempotency.mark_unresolved(cid)
    assert adapter._idempotency.is_unresolved(cid) is True

    adapter.get_order_by_correlation_id(cid)

    assert adapter._idempotency.is_unresolved(cid) is False
    assert t.calls == [("GET", f"/orders/external/{cid}")]
    assert adapter.place_order(_cmd(CorrelationId(value=uuid.UUID(cid)))) == OrderId(value="O123")
    assert t.calls == [("GET", f"/orders/external/{cid}")]


def test_dhan_correlation_lookup_keeps_mismatched_submission_unresolved() -> None:
    t = _FakeTransport()
    w = DhanWire(client_id="x")
    w.register_security(InstrumentId.parse("NSE:RELIANCE"), "2885")
    requested = str(uuid.uuid4())

    class _MismatchedAdapter(DhanOrdersAdapter):
        def _parse_fetch_order(self, native: dict) -> Order:
            return Order(
                order_id=OrderId(value="O123"),
                instrument_id=InstrumentId.parse("NSE:RELIANCE"),
                side=OrderSide.BUY,
                order_type=OrderType.MARKET,
                quantity=Quantity(value=Decimal(1)),
                price=None,
                time_in_force=TimeInForce.DAY,
                status=OrderStatus.SUBMITTED,
                correlation_id=CorrelationId(value=uuid.uuid4()),
            )

    adapter = _MismatchedAdapter(t, w)
    adapter._idempotency.mark_unresolved(requested)
    adapter.get_order_by_correlation_id(requested)

    assert adapter._idempotency.is_unresolved(requested) is True


def test_upstox_correlation_lookup_resolves_only_matching_unresolved_submission() -> None:
    t = _FakeTransport()
    w = UpstoxWire()
    adapter = UpstoxOrdersAdapter(t, w)
    cid = str(uuid.uuid4())
    adapter._idempotency.mark_unresolved(cid)
    t.order_rows = [{"order_id": "other", "tag": "different"}]

    result = adapter.get_order_by_correlation_id(cid)

    assert result is None
    assert adapter._idempotency.is_unresolved(cid) is True

    t.order_rows = [{"order_id": "matched", "tag": cid}]
    assert adapter.get_order_by_correlation_id(cid) == {"order_id": "matched", "tag": cid}
    assert adapter._idempotency.is_unresolved(cid) is False
    assert adapter.place_order(_cmd(CorrelationId(value=uuid.UUID(cid)))) == OrderId(value="matched")
    assert t.calls == [("GET", "/order/retrieve-all"), ("GET", "/order/retrieve-all")]


def test_distinct_correlation_ids_send_distinct_posts() -> None:
    t = _FakeTransport()
    w = DhanWire(client_id="x")
    w.register_security(InstrumentId.parse("NSE:RELIANCE"), "2885")
    adapter = DhanOrdersAdapter(t, w)
    adapter.place_order(_cmd(CorrelationId(value=uuid.uuid4())))
    adapter.place_order(_cmd(CorrelationId(value=uuid.uuid4())))
    posts = [c for c in t.calls if c[0] == "POST"]
    assert len(posts) == 2
