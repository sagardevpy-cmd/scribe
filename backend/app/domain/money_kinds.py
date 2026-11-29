"""Registers the money draft kinds (sale, payments, settlement, returns) with the shared draft controller."""

from __future__ import annotations

from app.dayclose.kinds import CHARGE_CHECKS
from app.domain.accounting import charge_issues
from app.domain.capabilities import DRAFT_CAPABILITY
from app.domain.draft_kinds import HANDLERS
from app.domain.payments import PAYMENT_HANDLERS
from app.domain.sales import SaleDraft

_CAPS = {
    "sale": "record_sales",
    "collection": "record_payments",
    "payout": "record_payments",
    "advance": "record_payments",
    "cost_payment": "record_payments",
    "settlement": "settle",
    "lot_return": "record_arrivals",
}

for _handler in (SaleDraft(), *PAYMENT_HANDLERS):
    HANDLERS.setdefault(_handler.kind, _handler)
    DRAFT_CAPABILITY.setdefault(_handler.kind, _CAPS[_handler.kind])

if charge_issues not in CHARGE_CHECKS:
    CHARGE_CHECKS.append(charge_issues)
