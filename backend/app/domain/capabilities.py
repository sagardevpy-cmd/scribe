from __future__ import annotations

ALL_CAPABILITIES = (
    "record_arrivals",
    "record_sales",
    "record_payments",
    "settle",
    "manage_parties",
    "merge_parties",
    "amend_finalised",
    "close_day",
    "manage_settings",
    "manage_staff",
    "view_reports",
)

_SALES = ("record_arrivals", "record_sales", "manage_parties")
_PAYMENTS = (*_SALES, "record_payments", "settle")
_TRUSTED = (*_PAYMENTS, "amend_finalised")

PRESETS: dict[str, tuple[str, ...]] = {
    "owner": ALL_CAPABILITIES,
    "sales": _SALES,
    "payments": _PAYMENTS,
    "trusted": _TRUSTED,
}

ROLE_PRESETS = tuple(PRESETS)

DRAFT_CAPABILITY = {
    "party_create": "manage_parties",
    "lot_intake": "record_arrivals",
    "lot_arrival": "record_arrivals",
    "opening_balance": "record_payments",
}


def capabilities_for(preset: str) -> list[str]:
    return list(PRESETS[preset])
