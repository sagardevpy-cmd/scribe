"""Exact arithmetic and normalisation, checked against independent integer oracles."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.normalize import normalize_text, phone_digits
from app.domain.values import (
    ValueProblem,
    dec_str,
    line_amount_paise,
    parse_paise,
    parse_quantity,
    parse_rupee_rate,
)


def _half_up_div(n: int, d: int) -> int:
    q, r = divmod(n, d)
    return q + (1 if 2 * r >= d else 0)


@given(crates=st.integers(min_value=1, max_value=100_000), rate_paise=st.integers(min_value=0, max_value=1_000_000))
def test_count_times_rate_is_exact(crates: int, rate_paise: int) -> None:
    rate = Decimal(rate_paise) / 100
    assert line_amount_paise(Decimal(crates), rate) == crates * rate_paise


@given(grams=st.integers(min_value=1, max_value=10**9), rate_paise=st.integers(min_value=0, max_value=1_000_000))
def test_weight_times_rate_rounds_half_up_once(grams: int, rate_paise: int) -> None:
    kg = Decimal(grams) / 1000
    rate = Decimal(rate_paise) / 100
    assert line_amount_paise(kg, rate) == _half_up_div(grams * rate_paise, 1000)


def test_half_paisa_rounds_up() -> None:
    assert line_amount_paise(Decimal("0.5"), Decimal("0.03")) == 2  # 1.5 paise -> 2
    assert line_amount_paise(Decimal("1.001"), Decimal("5.00")) == 501  # 500.5 paise -> 501
    assert line_amount_paise(Decimal("40"), Decimal("5.00")) == 20000


@given(n=st.integers(min_value=1, max_value=10**8))
def test_whole_count_round_trip(n: int) -> None:
    assert dec_str(parse_quantity(str(n), "crate")) == str(n)


@pytest.mark.parametrize("bad", ["1.5", "0", "-2", "1e2", " ", "", "NaN", "Infinity", "1,000"])
def test_bad_crate_quantities(bad: str) -> None:
    with pytest.raises(ValueProblem):
        parse_quantity(bad, "crate")


def test_weight_precision_and_units() -> None:
    assert dec_str(parse_quantity("12.500", "kg")) == "12.5"
    with pytest.raises(ValueProblem):
        parse_quantity("1.0001", "quintal")
    with pytest.raises(ValueProblem):
        parse_quantity("1", "litre")
    with pytest.raises(ValueProblem):
        parse_quantity(5, "kg")  # type: ignore[arg-type]


def test_money_parsing_rejects_floats_and_signs() -> None:
    assert parse_paise("20000") == 20000
    for bad in ("200.00", "-1", "1e5", 20000, None):
        with pytest.raises(ValueProblem):
            parse_paise(bad)  # type: ignore[arg-type]
    with pytest.raises(ValueProblem):
        parse_paise("0", allow_zero=False)
    assert str(parse_rupee_rate("5")) == "5.00"
    with pytest.raises(ValueProblem):
        parse_rupee_rate("5.005")


def test_normalisation_keeps_indic_signs_and_folds_latin() -> None:
    assert normalize_text("  Ramésh   KUMAR ") == "ramesh kumar"
    assert normalize_text("रमेश") == "रमेश"
    assert normalize_text("रमेश") != normalize_text("रमश")
    assert normalize_text("Salim-bhai") == "salim bhai"
    assert phone_digits("+91 98123-45678") == "9812345678"
