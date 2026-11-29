from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

KOLKATA = ZoneInfo("Asia/Kolkata")

COUNT_UNITS = frozenset({"crate", "peti", "bag"})
WEIGHT_UNITS = frozenset({"kg", "quintal"})
UNITS = COUNT_UNITS | WEIGHT_UNITS
LANGUAGES = ("hi", "en", "te", "ta", "mr", "pa", "bn")
MAX_QUANTITY = Decimal("100000000")
MAX_PAISE = 10**14

_DECIMAL_RE = re.compile(r"^\d{1,12}(\.\d{1,6})?$")
_PAISE_RE = re.compile(r"^\d{1,15}$")

LINE_ROUNDING_POLICY = "line_amount_round_half_up_to_paise"
COMMISSION_ROUNDING_POLICY = "cumulative_lot_commission_round_half_up_to_whole_inr"


class ValueProblem(ValueError):
    pass


def _decimal(value: Any, label: str) -> Decimal:
    if not isinstance(value, str) or not _DECIMAL_RE.match(value.strip()):
        raise ValueProblem(f'{label} must be a plain decimal number written as text, for example "40".')
    try:
        return Decimal(value.strip())
    except InvalidOperation as exc:
        raise ValueProblem(f"{label} is not a valid number.") from exc


def decimal_places(d: Decimal) -> int:
    exp = d.normalize().as_tuple().exponent
    return max(0, -exp) if isinstance(exp, int) else 0


def parse_quantity(value: Any, unit: str) -> Decimal:
    if unit not in UNITS:
        raise ValueProblem("Unit must be one of crate, peti, bag, kg or quintal.")
    q = _decimal(value, "Quantity")
    if q <= 0:
        raise ValueProblem("Quantity must be greater than zero.")
    if q > MAX_QUANTITY:
        raise ValueProblem("Quantity is too large.")
    places = decimal_places(q)
    if unit in COUNT_UNITS and places > 0:
        raise ValueProblem(f"{unit.capitalize()} counts must be whole numbers.")
    if unit in WEIGHT_UNITS and places > 3:
        raise ValueProblem("Weights allow at most 3 decimal places.")
    return q


def parse_paise(value: Any, label: str = "Amount", *, allow_zero: bool = True) -> int:
    if not isinstance(value, str) or not _PAISE_RE.match(value):
        raise ValueProblem(f'{label} must be a whole number of paise written as text, for example "20000".')
    n = int(value)
    if n > MAX_PAISE:
        raise ValueProblem(f"{label} is too large.")
    if not allow_zero and n == 0:
        raise ValueProblem(f"{label} must be greater than zero.")
    return n


def parse_rupee_rate(value: Any, label: str = "Rate") -> Decimal:
    r = _decimal(value, label)
    if decimal_places(r) > 2:
        raise ValueProblem(f"{label} allows at most 2 decimal places (paise).")
    if r > Decimal("10000000"):
        raise ValueProblem(f"{label} is too large.")
    return r.quantize(Decimal("0.01"))


def parse_percent(value: Any, label: str = "Percent") -> Decimal:
    p = _decimal(value, label)
    if decimal_places(p) > 4:
        raise ValueProblem(f"{label} allows at most 4 decimal places.")
    if p > 100:
        raise ValueProblem(f"{label} cannot exceed 100.")
    return p


def dec_str(d: Decimal) -> str:
    s = format(d.normalize(), "f")
    return s if s != "-0" else "0"


def rate_str(d: Decimal) -> str:
    return format(d.quantize(Decimal("0.01")), "f")


def line_amount_paise(quantity: Decimal, rate_rupees: Decimal) -> int:
    """quantity x rate in rupees, rounded once to paise with ROUND_HALF_UP."""
    return int((quantity * rate_rupees * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def paise_str(n: int) -> str:
    return str(int(n))


def today_kolkata(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(KOLKATA).date()


def iso_z(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def utcnow() -> datetime:
    return datetime.now(UTC)
