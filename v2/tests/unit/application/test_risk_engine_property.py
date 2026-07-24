"""Property-based tests for RiskRulesEngine — engine-level invariants."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from hypothesis import given, assume, settings, strategies as st
from hypothesis.strategies import integers, decimals, booleans, lists

from application.risk.context import RiskContext
from application.risk.rules import (
    DailyLossRule,
    NotionalRule,
    OrderRateRule,
    OrderSizeRule,
    PositionLimitRule,
    RiskRulesEngine,
)
from domain.commands import PlaceOrderCommand
from domain.entities import Position
from domain.enums import OrderSide, OrderType, ProductType, TimeInForce
from domain.value_objects import CorrelationId, InstrumentId, Money, Price, Quantity


# ── Strategies ────────────────────────────────────────────────────────────

def instrument_ids():
    return st.just(InstrumentId.parse("NSE:RELIANCE"))


def order_sides():
    return st.sampled_from([OrderSide.BUY, OrderSide.SELL])


def order_types():
    return st.sampled_from([OrderType.LIMIT, OrderType.MARKET, OrderType.STOP, OrderType.STOP_LIMIT])


def product_types():
    return st.sampled_from([ProductType.INTRADAY, ProductType.DELIVERY, ProductType.MARGIN])


def time_in_forces():
    return st.sampled_from([TimeInForce.DAY, TimeInForce.IOC, TimeInForce.GTC])


positive_decimal = decimals(
    min_value=Decimal("0"),
    max_value=Decimal("1000000000"),
    allow_nan=False,
    allow_infinity=False,
    places=8,
)

non_negative_decimal = decimals(
    min_value=Decimal("0"),
    max_value=Decimal("1000000000"),
    allow_nan=False,
    allow_infinity=False,
    places=8,
)

any_decimal = decimals(
    min_value=Decimal("-1000000000"),
    max_value=Decimal("1000000000"),
    allow_nan=False,
    allow_infinity=False,
    places=2,
)

positive_int = integers(min_value=1, max_value=1000000)
non_negative_int = integers(min_value=0, max_value=1000000)


def place_order_commands(
    *,
    qty: st.SearchStrategy[Decimal] | None = None,
    side: st.SearchStrategy[OrderSide] | None = None,
    price: st.SearchStrategy[Decimal] | None = None,
    order_type: st.SearchStrategy[OrderType] | None = None,
    product_type: st.SearchStrategy[ProductType] | None = None,
    time_in_force: st.SearchStrategy[TimeInForce] | None = None,
) -> st.SearchStrategy[PlaceOrderCommand]:
    return st.builds(
        PlaceOrderCommand,
        instrument_id=instrument_ids(),
        side=side or order_sides(),
        order_type=order_type or order_types(),
        quantity=st.builds(Quantity, value=qty or positive_decimal),
        price=st.builds(Price, value=price or non_negative_decimal),
        time_in_force=time_in_force or time_in_forces(),
        correlation_id=st.builds(CorrelationId, value=st.uuids()),
        product_type=product_types() if product_type is not None else st.none() | product_types(),
        trigger_price=st.none() | st.builds(Price, value=non_negative_decimal),
        disclosed_quantity=st.none() | st.builds(Quantity, value=non_negative_decimal),
        market_protection=st.none() | integers(min_value=0, max_value=100),
    )


def risk_contexts(
    *,
    position_qty: st.SearchStrategy[Decimal] | None = None,
    daily_pnl: st.SearchStrategy[Decimal] | None = None,
    order_count: st.SearchStrategy[int] | None = None,
    available_margin: st.SearchStrategy[Decimal] | None = None,
) -> st.SearchStrategy[RiskContext]:
    return st.builds(
        RiskContext,
        positions=st.dictionaries(
            instrument_ids(),
            st.builds(
                Position,
                instrument_id=instrument_ids(),
                quantity=st.builds(Quantity, value=position_qty or any_decimal),
                avg_price=st.builds(Price, value=non_negative_decimal),
                realized_pnl=st.builds(Money, amount=non_negative_decimal, currency=st.just("INR")),
                unrealized_pnl=st.builds(Money, amount=non_negative_decimal, currency=st.just("INR")),
            ),
            min_size=1,
            max_size=1,
        ),
        daily_pnl=daily_pnl or any_decimal,
        order_count=order_count or non_negative_int,
        available_margin=available_margin or positive_decimal,
    )


def risk_rules_engines(
    rules: list | None = None,
) -> st.SearchStrategy[RiskRulesEngine]:
    """Generate RiskRulesEngine with various rule combinations."""
    if rules is not None:
        return st.just(RiskRulesEngine(rules))

    all_rules = [
        OrderSizeRule(max_qty=Decimal("100")),
        PositionLimitRule(max_qty=Decimal("500")),
        DailyLossRule(max_loss=Decimal("50000")),
        OrderRateRule(max_orders=100),
        NotionalRule(max_notional=Decimal("1000000")),
    ]

    return st.builds(
        RiskRulesEngine,
        rules=lists(st.sampled_from(all_rules), min_size=0, max_size=len(all_rules)),
    )


# ── Fixtures ──────────────────────────────────────────────────────────────

def _make_command(
    *,
    qty: Decimal = Decimal("10"),
    side: OrderSide = OrderSide.BUY,
    price: Decimal = Decimal("2500"),
    order_type: OrderType = OrderType.LIMIT,
    product_type: ProductType | None = None,
) -> PlaceOrderCommand:
    return PlaceOrderCommand(
        instrument_id=InstrumentId.parse("NSE:RELIANCE"),
        side=side,
        order_type=order_type,
        quantity=Quantity(value=qty),
        price=Price(value=price),
        time_in_force=TimeInForce.DAY,
        correlation_id=CorrelationId(value=uuid4()),
        product_type=product_type,
    )


def _make_context(
    *,
    position_qty: Decimal = Decimal("0"),
    daily_pnl: Decimal = Decimal("0"),
    order_count: int = 0,
    available_margin: Decimal = Decimal("1000000"),
) -> RiskContext:
    zero = Money(amount=Decimal("0"), currency="INR")
    iid = InstrumentId.parse("NSE:RELIANCE")
    positions = {
        iid: Position(
            instrument_id=iid,
            quantity=Quantity(value=position_qty),
            avg_price=Price(value=Decimal("2500")),
            realized_pnl=zero,
            unrealized_pnl=zero,
        )
    }
    return RiskContext(
        positions=positions,
        daily_pnl=daily_pnl,
        order_count=order_count,
        available_margin=available_margin,
    )


# ── Engine-level property tests ───────────────────────────────────────────


def test_empty_rules_approves_all() -> None:
    """Engine with no rules approves every order."""
    engine = RiskRulesEngine([])
    cmd = _make_command()
    ctx = _make_context()
    result = engine.check(cmd, ctx)
    assert result.approved
    assert result.reason is None or result.reason == ""


@given(
    st.lists(
        st.sampled_from([
            OrderSizeRule(max_qty=Decimal("100")),
            PositionLimitRule(max_qty=Decimal("500")),
            DailyLossRule(max_loss=Decimal("50000")),
            OrderRateRule(max_orders=100),
            NotionalRule(max_notional=Decimal("1000000")),
        ]),
        min_size=1,
        max_size=5,
        unique=True,
    )
)
def test_engine_idempotent(rules: list) -> None:
    """Same input to same engine yields same result (idempotent)."""
    engine = RiskRulesEngine(rules)
    cmd = _make_command(qty=Decimal("10"))
    ctx = _make_context()

    result1 = engine.check(cmd, ctx)
    result2 = engine.check(cmd, ctx)

    assert result1.approved == result2.approved
    assert result1.reason == result2.reason
    assert result1.max_quantity == result2.max_quantity
    assert result1.max_notional == result2.max_notional


@given(
    st.lists(
        st.sampled_from([
            OrderSizeRule(max_qty=Decimal("100")),
            PositionLimitRule(max_qty=Decimal("500")),
            DailyLossRule(max_loss=Decimal("50000")),
            OrderRateRule(max_orders=100),
            NotionalRule(max_notional=Decimal("1000000")),
        ]),
        min_size=2,
        max_size=5,
        unique=True,
    )
)
def test_engine_deterministic_order(rules: list) -> None:
    """Engine result depends only on rule order, not iteration."""
    engine = RiskRulesEngine(rules)
    cmd = _make_command(qty=Decimal("10"))
    ctx = _make_context()

    # Run multiple times
    results = [engine.check(cmd, ctx) for _ in range(5)]

    # All results identical
    first = results[0]
    for r in results[1:]:
        assert r.approved == first.approved
        assert r.reason == first.reason
        assert r.max_quantity == first.max_quantity
        assert r.max_notional == first.max_notional


@given(
    order_qty=positive_decimal,
    max_qty=positive_decimal,
    max_loss=positive_decimal,
    daily_pnl=any_decimal,
)
def test_engine_first_failure_wins(
    order_qty: Decimal,
    max_qty: Decimal,
    max_loss: Decimal,
    daily_pnl: Decimal,
) -> None:
    """Engine stops at first failing rule; later rules never consulted."""
    assume(max_qty > Decimal("0"))
    assume(max_loss > Decimal("0"))

    # Rule 1: OrderSizeRule (fails if qty > max_qty)
    # Rule 2: DailyLossRule (fails if daily_pnl < -max_loss)
    engine = RiskRulesEngine([
        OrderSizeRule(max_qty=max_qty),
        DailyLossRule(max_loss=max_loss),
    ])

    cmd = _make_command(qty=order_qty)
    ctx = _make_context(daily_pnl=daily_pnl)
    result = engine.check(cmd, ctx)

    size_fails = order_qty > max_qty
    loss_fails = daily_pnl < -max_loss

    if size_fails or loss_fails:
        assert not result.approved
        if size_fails:
            # OrderSizeRule is first, so its reason wins
            assert "order size" in result.reason.lower()
        else:
            # Only daily loss fails
            assert "daily loss" in result.reason.lower()
    else:
        assert result.approved


@given(
    st.lists(
        st.tuples(
            st.sampled_from([OrderSizeRule, PositionLimitRule, DailyLossRule, OrderRateRule, NotionalRule]),
            positive_decimal,
        ),
        min_size=1,
        max_size=10,
    ),
    positive_decimal,
    any_decimal,
    non_negative_int,
)
def test_engine_many_rules(
    rule_specs: list[tuple[type, Decimal]],
    order_qty: Decimal,
    daily_pnl: Decimal,
    order_count: int,
) -> None:
    """Engine with many rules still produces deterministic result."""
    assume(all(max_val > Decimal("0") for _, max_val in rule_specs))

    rules = []
    for rule_cls, max_val in rule_specs:
        if rule_cls == OrderSizeRule:
            rules.append(OrderSizeRule(max_qty=max_val))
        elif rule_cls == PositionLimitRule:
            rules.append(PositionLimitRule(max_qty=max_val))
        elif rule_cls == DailyLossRule:
            rules.append(DailyLossRule(max_loss=max_val))
        elif rule_cls == OrderRateRule:
            rules.append(OrderRateRule(max_orders=int(max_val)))
        elif rule_cls == NotionalRule:
            rules.append(NotionalRule(max_notional=max_val))

    engine = RiskRulesEngine(rules)
    cmd = _make_command(qty=order_qty)
    ctx = _make_context(daily_pnl=daily_pnl, order_count=order_count)

    result = engine.check(cmd, ctx)

    # Result must be consistent
    assert isinstance(result.approved, bool)
    if not result.approved:
        assert isinstance(result.reason, str)
        assert len(result.reason) > 0


@given(
    order_qty=positive_decimal,
    max_qty=positive_decimal,
)
def test_engine_max_quantity_propagates(order_qty: Decimal, max_qty: Decimal) -> None:
    """When OrderSizeRule rejects, max_quantity reflects the limit."""
    assume(max_qty > Decimal("0"))

    engine = RiskRulesEngine([OrderSizeRule(max_qty=max_qty)])
    cmd = _make_command(qty=order_qty)
    ctx = _make_context()

    result = engine.check(cmd, ctx)

    if order_qty > max_qty:
        assert not result.approved
        assert result.max_quantity == Quantity(value=max_qty)
    else:
        assert result.approved
        assert result.max_quantity is None or result.max_quantity.value >= order_qty


@given(
    price=positive_decimal,
    qty=positive_decimal,
    max_notional=positive_decimal,
)
def test_engine_max_notional_propagates(price: Decimal, qty: Decimal, max_notional: Decimal) -> None:
    """When NotionalRule rejects, max_notional reflects the limit."""
    assume(max_notional > Decimal("0"))

    engine = RiskRulesEngine([NotionalRule(max_notional=max_notional)])
    cmd = _make_command(qty=qty, price=price)
    ctx = _make_context()

    result = engine.check(cmd, ctx)

    notional = price * qty
    if notional > max_notional:
        assert not result.approved
        assert result.max_notional == Price(value=max_notional)
    else:
        assert result.approved
        assert result.max_notional is None or result.max_notional.value >= notional


# ── Engine with different order types ─────────────────────────────────────


@given(
    order_type=order_types(),
    order_qty=positive_decimal,
    max_qty=positive_decimal,
)
def test_engine_order_type_agnostic(
    order_type: OrderType,
    order_qty: Decimal,
    max_qty: Decimal,
) -> None:
    """OrderSizeRule applies regardless of order type."""
    assume(max_qty > Decimal("0"))

    engine = RiskRulesEngine([OrderSizeRule(max_qty=max_qty)])
    cmd = _make_command(qty=order_qty, order_type=order_type)
    ctx = _make_context()

    result = engine.check(cmd, ctx)

    if order_qty > max_qty:
        assert not result.approved
        assert "order size" in result.reason.lower()
    else:
        assert result.approved


@given(
    side=order_sides(),
    order_qty=positive_decimal,
    position_qty=any_decimal,
    max_qty=positive_decimal,
)
def test_engine_position_limit_both_sides(
    side: OrderSide,
    order_qty: Decimal,
    position_qty: Decimal,
    max_qty: Decimal,
) -> None:
    """PositionLimitRule works for both BUY and SELL."""
    assume(max_qty > Decimal("0"))

    engine = RiskRulesEngine([PositionLimitRule(max_qty=max_qty)])
    cmd = _make_command(qty=order_qty, side=side)
    ctx = _make_context(position_qty=position_qty)

    result = engine.check(cmd, ctx)

    if side == OrderSide.BUY:
        projected = abs(position_qty + order_qty)
    else:
        projected = abs(position_qty - order_qty)

    if projected > max_qty:
        assert not result.approved
        assert "position" in result.reason.lower()
    else:
        assert result.approved


@given(
    product_type=product_types(),
    order_qty=positive_decimal,
    max_qty=positive_decimal,
)
def test_engine_product_type_agnostic(
    product_type: ProductType,
    order_qty: Decimal,
    max_qty: Decimal,
) -> None:
    """OrderSizeRule applies regardless of product type."""
    assume(max_qty > Decimal("0"))

    engine = RiskRulesEngine([OrderSizeRule(max_qty=max_qty)])
    cmd = _make_command(qty=order_qty, product_type=product_type)
    ctx = _make_context()

    result = engine.check(cmd, ctx)

    if order_qty > max_qty:
        assert not result.approved
    else:
        assert result.approved


# ── Engine edge cases ─────────────────────────────────────────────────────


@given(
    order_qty=non_negative_decimal,
    max_qty=non_negative_decimal,
)
def test_engine_zero_values(order_qty: Decimal, max_qty: Decimal) -> None:
    """Engine handles zero quantities and limits correctly."""
    engine = RiskRulesEngine([OrderSizeRule(max_qty=max_qty)])
    cmd = _make_command(qty=order_qty)
    ctx = _make_context()

    result = engine.check(cmd, ctx)

    if max_qty == Decimal("0"):
        # Zero limit rejects any positive qty, accepts zero qty
        if order_qty == Decimal("0"):
            assert result.approved
        else:
            assert not result.approved
    else:
        # Normal case
        if order_qty > max_qty:
            assert not result.approved
        else:
            assert result.approved


@given(
    order_qty=positive_decimal,
    max_qty=positive_decimal,
    price=non_negative_decimal,
)
def test_engine_zero_price(order_qty: Decimal, max_qty: Decimal, price: Decimal) -> None:
    """Engine handles zero price (market orders) correctly."""
    assume(max_qty > Decimal("0"))

    engine = RiskRulesEngine([
        OrderSizeRule(max_qty=max_qty),
        NotionalRule(max_notional=Decimal("1000000")),
    ])
    cmd = _make_command(qty=order_qty, price=price)
    ctx = _make_context()

    result = engine.check(cmd, ctx)

    # Notional should be zero when price is zero
    notional = order_qty * price
    size_fails = order_qty > max_qty
    notional_fails = notional > Decimal("1000000")

    if size_fails or notional_fails:
        assert not result.approved
    else:
        assert result.approved


@given(
    daily_pnl=any_decimal,
    max_loss=positive_decimal,
)
def test_engine_daily_loss_boundary(daily_pnl: Decimal, max_loss: Decimal) -> None:
    """DailyLossRule boundary: exactly -max_loss is allowed, -max_loss - epsilon is rejected."""
    assume(max_loss > Decimal("0"))

    engine = RiskRulesEngine([DailyLossRule(max_loss=max_loss)])

    # Exactly at boundary
    ctx_at_boundary = _make_context(daily_pnl=-max_loss)
    result_at = engine.check(_make_command(), ctx_at_boundary)
    assert result_at.approved  # -max_loss >= -max_loss is True

    # Just past boundary
    ctx_past = _make_context(daily_pnl=-max_loss - Decimal("0.01"))
    result_past = engine.check(_make_command(), ctx_past)
    assert not result_past.approved


@given(
    order_count=non_negative_int,
    max_orders=positive_int,
)
def test_engine_order_rate_boundary(order_count: int, max_orders: int) -> None:
    """OrderRateRule boundary: order_count == max_orders is rejected, max_orders - 1 is allowed."""
    engine = RiskRulesEngine([OrderRateRule(max_orders=max_orders)])

    # At limit (rejected)
    ctx_at = _make_context(order_count=max_orders)
    result_at = engine.check(_make_command(), ctx_at)
    assert not result_at.approved

    # Below limit (allowed)
    if max_orders > 0:
        ctx_below = _make_context(order_count=max_orders - 1)
        result_below = engine.check(_make_command(), ctx_below)
        assert result_below.approved


# ── Engine composition properties ─────────────────────────────────────────


@given(
    st.lists(
        st.tuples(
            st.sampled_from([OrderSizeRule, PositionLimitRule, DailyLossRule, OrderRateRule, NotionalRule]),
            positive_decimal,
        ),
        min_size=1,
        max_size=5,
    )
)
def test_engine_rule_order_matters(rule_specs: list[tuple[type, Decimal]]) -> None:
    """Changing rule order can change which reason is returned (first failure wins)."""
    rules1 = []
    rules2 = list(reversed(rule_specs))

    for rule_cls, max_val in rule_specs:
        if rule_cls == OrderSizeRule:
            rules1.append(OrderSizeRule(max_qty=max_val))
        elif rule_cls == PositionLimitRule:
            rules1.append(PositionLimitRule(max_qty=max_val))
        elif rule_cls == DailyLossRule:
            rules1.append(DailyLossRule(max_loss=max_val))
        elif rule_cls == OrderRateRule:
            rules1.append(OrderRateRule(max_orders=int(max_val)))
        elif rule_cls == NotionalRule:
            rules1.append(NotionalRule(max_notional=max_val))

    # Same rules, different order
    engine1 = RiskRulesEngine(rules1)
    engine2 = RiskRulesEngine(list(reversed(rules1)))

    cmd = _make_command(qty=Decimal("1000"))  # Large qty to trigger limits
    ctx = _make_context(position_qty=Decimal("1000"), daily_pnl=Decimal("-100000"), order_count=1000)

    result1 = engine1.check(cmd, ctx)
    result2 = engine2.check(cmd, ctx)

    # Both should reject (or both approve)
    assert result1.approved == result2.approved

    # If both reject, reasons may differ due to order
    if not result1.approved:
        assert isinstance(result1.reason, str)
        assert len(result1.reason) > 0


@given(
    rule_count=integers(min_value=1, max_value=5),
    all_pass=booleans(),
)
def test_engine_all_pass_or_first_fails(rule_count: int, all_pass: bool) -> None:
    """Engine approves iff all rules pass; first failure's reason is returned."""
    rules = []
    for i in range(rule_count):
        max_qty = Decimal(str(10 * (i + 1)))
        if all_pass:
            rules.append(OrderSizeRule(max_qty=Decimal("1000000")))
        else:
            if i == 0:
                rules.append(OrderSizeRule(max_qty=Decimal("1")))  # Fails
            else:
                rules.append(OrderSizeRule(max_qty=Decimal("1000000")))

    engine = RiskRulesEngine(rules)
    cmd = _make_command(qty=Decimal("5"))
    ctx = _make_context()

    result = engine.check(cmd, ctx)

    if all_pass:
        assert result.approved
    else:
        assert not result.approved
        assert "order size" in result.reason.lower()


# ── Engine with empty/edge case contexts ──────────────────────────────────


@given(
    order_qty=positive_decimal,
    max_qty=positive_decimal,
)
def test_engine_empty_positions_dict(order_qty: Decimal, max_qty: Decimal) -> None:
    """Engine handles empty positions dict (PositionLimitRule uses default 0)."""
    assume(max_qty > Decimal("0"))

    engine = RiskRulesEngine([
        OrderSizeRule(max_qty=max_qty),
        PositionLimitRule(max_qty=max_qty),
    ])

    cmd = _make_command(qty=order_qty)
    # Empty positions dict
    ctx = RiskContext(
        positions={},
        daily_pnl=Decimal("0"),
        order_count=0,
        available_margin=Decimal("1000000"),
    )

    result = engine.check(cmd, ctx)

    # PositionLimitRule sees 0 position, so projected = order_qty
    size_fails = order_qty > max_qty
    position_fails = order_qty > max_qty  # Same condition

    if size_fails or position_fails:
        assert not result.approved
    else:
        assert result.approved


@given(
    order_qty=positive_decimal,
    max_qty=positive_decimal,
    daily_pnl=any_decimal,
    max_loss=positive_decimal,
)
def test_engine_all_rules_independent(
    order_qty: Decimal,
    max_qty: Decimal,
    daily_pnl: Decimal,
    max_loss: Decimal,
) -> None:
    """Each rule evaluates independently; engine combines with AND logic."""
    assume(max_qty > Decimal("0"))
    assume(max_loss > Decimal("0"))

    engine = RiskRulesEngine([
        OrderSizeRule(max_qty=max_qty),
        DailyLossRule(max_loss=max_loss),
    ])

    cmd = _make_command(qty=order_qty)
    ctx = _make_context(daily_pnl=daily_pnl)

    result = engine.check(cmd, ctx)

    size_pass = order_qty <= max_qty
    loss_pass = daily_pnl >= -max_loss

    if size_pass and loss_pass:
        assert result.approved
    else:
        assert not result.approved


# ── Engine result structure properties ────────────────────────────────────


@given(
    st.lists(
        st.sampled_from([
            OrderSizeRule(max_qty=Decimal("100")),
            PositionLimitRule(max_qty=Decimal("500")),
            DailyLossRule(max_loss=Decimal("50000")),
            OrderRateRule(max_orders=100),
            NotionalRule(max_notional=Decimal("1000000")),
        ]),
        min_size=0,
        max_size=5,
        unique=True,
    ),
    place_order_commands(),
    risk_contexts(),
)
def test_engine_result_structure(
    rules: list,
    cmd: PlaceOrderCommand,
    ctx: RiskContext,
) -> None:
    """Engine always returns RiskCheckResult with correct structure."""
    engine = RiskRulesEngine(rules)
    result = engine.check(cmd, ctx)

    # Result type
    from application.risk.context import RiskCheckResult
    assert isinstance(result, RiskCheckResult)

    # Fields
    assert isinstance(result.approved, bool)
    assert result.reason is None or isinstance(result.reason, str)
    assert result.max_quantity is None or isinstance(result.max_quantity, Quantity)
    assert result.max_notional is None or isinstance(result.max_notional, Price)

    # Invariants
    if result.approved:
        assert result.reason is None or result.reason == ""
        assert result.max_quantity is None
        assert result.max_notional is None
    else:
        assert isinstance(result.reason, str)
        assert len(result.reason) > 0


# ── Engine stress / random testing ────────────────────────────────────────


@given(
    rules=lists(
        st.tuples(
            st.sampled_from([OrderSizeRule, PositionLimitRule, DailyLossRule, OrderRateRule, NotionalRule]),
            positive_decimal,
        ),
        min_size=1,
        max_size=10,
    ),
    commands=lists(place_order_commands(), min_size=1, max_size=10),
    contexts=lists(risk_contexts(), min_size=1, max_size=10),
)
@settings(max_examples=50, deadline=None)
def test_engine_random_combinations(
    rules: list[tuple[type, Decimal]],
    commands: list[PlaceOrderCommand],
    contexts: list[RiskContext],
) -> None:
    """Random rule/command/context combinations produce valid results."""
    rule_objects = []
    for rule_cls, max_val in rules:
        if rule_cls == OrderSizeRule:
            rule_objects.append(OrderSizeRule(max_qty=max_val))
        elif rule_cls == PositionLimitRule:
            rule_objects.append(PositionLimitRule(max_qty=max_val))
        elif rule_cls == DailyLossRule:
            rule_objects.append(DailyLossRule(max_loss=max_val))
        elif rule_cls == OrderRateRule:
            rule_objects.append(OrderRateRule(max_orders=int(max_val)))
        elif rule_cls == NotionalRule:
            rule_objects.append(NotionalRule(max_notional=max_val))

    engine = RiskRulesEngine(rule_objects)

    for cmd in commands:
        for ctx in contexts:
            result = engine.check(cmd, ctx)
            assert isinstance(result.approved, bool)
            if not result.approved:
                assert isinstance(result.reason, str)
                assert len(result.reason) > 0