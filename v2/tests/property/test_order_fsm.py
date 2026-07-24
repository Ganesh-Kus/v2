"""Property-based tests for Order FSM transitions."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from hypothesis import given, settings, strategies as st
import pytest

from domain.enums import OrderSide, OrderStatus, OrderType, TimeInForce
from domain.entities import Order, _LEGAL
from domain.value_objects import CorrelationId, InstrumentId, OrderId, Price, Quantity


# Strategies for generating valid domain objects
@st.composite
def instrument_id_strategy(draw: st.DrawFn) -> InstrumentId:
    return draw(
        st.one_of(
            st.just(InstrumentId.equity("NSE", "RELIANCE")),
            st.just(InstrumentId.index("NSE", "NIFTY")),
        )
    )


@st.composite
def order_strategy(draw: st.DrawFn) -> Order:
    """Generate an order with any valid status."""
    status = draw(st.sampled_from(ALL_STATUSES))
    return Order(
        order_id=OrderId(value=draw(st.text(min_size=1, max_size=20).filter(lambda x: x.isalnum()))),
        instrument_id=draw(instrument_id_strategy()),
        side=draw(st.sampled_from(list(OrderSide))),
        order_type=draw(st.sampled_from(list(OrderType))),
        quantity=Quantity(value=draw(st.decimals(min_value="1", max_value="10000", places=0))),
        price=draw(st.one_of(st.none(), st.decimals(min_value="1", max_value="100000", places=2).map(Price))),
        time_in_force=draw(st.sampled_from(list(TimeInForce))),
        status=status,
        correlation_id=CorrelationId(value=uuid4()),
    )


@st.composite
def order_with_status_strategy(draw: st.DrawFn, statuses: list[OrderStatus]) -> Order:
    """Generate an order with status sampled from given list."""
    status = draw(st.sampled_from(statuses))
    return Order(
        order_id=OrderId(value=draw(st.text(min_size=1, max_size=20).filter(lambda x: x.isalnum()))),
        instrument_id=draw(instrument_id_strategy()),
        side=draw(st.sampled_from(list(OrderSide))),
        order_type=draw(st.sampled_from(list(OrderType))),
        quantity=Quantity(value=draw(st.decimals(min_value="1", max_value="10000", places=0))),
        price=draw(st.one_of(st.none(), st.decimals(min_value="1", max_value="100000", places=2).map(Price))),
        time_in_force=draw(st.sampled_from(list(TimeInForce))),
        status=status,
        correlation_id=CorrelationId(value=uuid4()),
    )


# Status strategies - use concrete lists for sampling
VALID_STATUSES = [s for s in OrderStatus if s in _LEGAL]
ALL_STATUSES = list(OrderStatus)
TERMINAL_STATUSES = [OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED, OrderStatus.UNKNOWN]


class TestOrderFSMProperties:
    @given(order=order_with_status_strategy(statuses=VALID_STATUSES))
    def test_transition_to_legal_state_succeeds(self, order: Order) -> None:
        """Legal transitions never raise and return new instance."""
        legal_targets = _LEGAL.get(order.status, set())
        if not legal_targets:
            return  # terminal state, no legal transitions
        target = next(iter(legal_targets))
        new_order = order.transition_to(target)
        assert new_order.status == target
        assert new_order is not order  # returns new frozen instance

    @given(order=order_with_status_strategy(statuses=ALL_STATUSES))
    def test_transition_to_illegal_state_raises(self, order: Order) -> None:
        """Illegal transitions always raise ValueError."""
        legal_targets = _LEGAL.get(order.status, set())
        all_targets = set(OrderStatus)
        illegal_targets = all_targets - legal_targets - {order.status}
        for target in illegal_targets:
            with pytest.raises(ValueError, match="illegal transition"):
                order.transition_to(target)

    @given(order=order_strategy())
    def test_original_order_unchanged_after_transition(self, order: Order) -> None:
        """Frozen: transition returns new instance, original unchanged."""
        legal_targets = _LEGAL.get(order.status, set())
        if not legal_targets:
            return
        target = next(iter(legal_targets))
        original_status = order.status
        _ = order.transition_to(target)
        assert order.status == original_status  # original unchanged

    @given(order=order_strategy())
    def test_correlation_id_preserved_through_transitions(self, order: Order) -> None:
        """CorrelationId threads through entire order lifecycle."""
        legal_targets = _LEGAL.get(order.status, set())
        if not legal_targets:
            return
        target = next(iter(legal_targets))
        new_order = order.transition_to(target)
        assert new_order.correlation_id == order.correlation_id

    @given(order=order_with_status_strategy(statuses=TERMINAL_STATUSES))
    def test_terminal_states_have_no_outgoing_transitions(self, order: Order) -> None:
        """FILLED, CANCELLED, REJECTED, UNKNOWN are terminal."""
        for target in OrderStatus:
            if target != order.status:
                with pytest.raises(ValueError):
                    order.transition_to(target)

    @settings(max_examples=50)
    @given(st.data())
    def test_transition_chain_valid(self, data: st.DataObject) -> None:
        """Any valid chain of transitions is legal."""
        order = data.draw(order_with_status_strategy(statuses=[OrderStatus.PENDING]))
        # PENDING -> SUBMITTED
        order = order.transition_to(OrderStatus.SUBMITTED)
        # SUBMITTED -> PARTIALLY_FILLED or FILLED or CANCELLED or REJECTED or UNKNOWN
        next_status = data.draw(st.sampled_from(list(_LEGAL[OrderStatus.SUBMITTED])))
        order = order.transition_to(next_status)
        if next_status == OrderStatus.PARTIALLY_FILLED:
            # PARTIALLY_FILLED -> FILLED or CANCELLED or UNKNOWN
            next_status = data.draw(st.sampled_from(list(_LEGAL[OrderStatus.PARTIALLY_FILLED])))
            order = order.transition_to(next_status)
        # Final state should be terminal
        assert order.status in {OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED, OrderStatus.UNKNOWN}