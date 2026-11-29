"""Hypothesis properties for the pure commission, allocation and recovery rules."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from hypothesis import given
from hypothesis import strategies as st

from app.domain.accounting import (
    Debt,
    cumulative_fee_paise,
    fee_delta_paise,
    fifo_allocate,
    plan_recovery,
    recovery_cap,
)

percents = st.decimals(min_value=0, max_value=20, places=2)
grosses = st.lists(st.integers(min_value=1, max_value=10_000_000), min_size=1, max_size=30)


@given(grosses, percents)
def test_deltas_sum_to_cumulative_total(parcels: list[int], pct: Decimal) -> None:
    prev = 0
    total = 0
    for g in parcels:
        d = fee_delta_paise(prev, g, pct)
        assert d >= 0
        total += d
        prev += g
    assert total == cumulative_fee_paise(prev, pct)
    assert total % 100 == 0


@given(st.integers(min_value=0, max_value=10**12), percents)
def test_cumulative_fee_is_half_up_whole_rupee(gross: int, pct: Decimal) -> None:
    exact = Decimal(gross) * pct / Decimal(10000)
    expected = int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP)) * 100
    assert cumulative_fee_paise(gross, pct) == expected
    assert abs(Decimal(cumulative_fee_paise(gross, pct)) - exact * 100) <= 50


def test_half_up_boundaries() -> None:
    assert cumulative_fee_paise(1322000, Decimal("6")) == 79300
    assert cumulative_fee_paise(2500, Decimal("6")) == 200
    assert cumulative_fee_paise(7500, Decimal("6")) == 500


def _debt(i: int, outstanding: int) -> Debt:
    return Debt(str(i), "sale", "buyer_receivable", date(2026, 11, i + 1), None, outstanding, outstanding, "")


@given(st.lists(st.integers(min_value=1, max_value=10**8), max_size=10), st.integers(min_value=1, max_value=10**9))
def test_fifo_allocation_conserves_money(outstanding: list[int], amount: int) -> None:
    debts = [_debt(i, o) for i, o in enumerate(outstanding)]
    plan, excess = fifo_allocate(debts, amount)
    assert sum(a for _, a in plan) + excess == amount
    assert all(0 < a <= d.outstanding_paise for d, a in plan)
    assert excess == max(0, amount - sum(outstanding))
    for i, (d, a) in enumerate(plan[:-1]):
        assert a == d.outstanding_paise and d.debt_id == str(i)


@given(
    st.lists(st.integers(min_value=1, max_value=10**8), max_size=6),
    st.integers(min_value=-(10**8), max_value=10**8),
    st.integers(min_value=-(10**8), max_value=10**8),
)
def test_recovery_never_exceeds_cap_or_advance(advances: list[int], proceeds: int, payable: int) -> None:
    cap = recovery_cap(proceeds, payable)
    assert cap >= 0 and cap <= max(0, proceeds) and cap <= max(0, payable)
    plan = plan_recovery([(str(i), a) for i, a in enumerate(advances)], cap)
    assert sum(a for _, a in plan) == min(cap, sum(advances))
    assert all(a <= advances[int(i)] for i, a in plan)
