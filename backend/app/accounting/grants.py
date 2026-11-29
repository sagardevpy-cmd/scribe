_IMMUTABLE = ("SELECT", "INSERT")

TABLE_GRANTS: dict[str, tuple[str, ...]] = {
    "sale": _IMMUTABLE,
    "receivable": _IMMUTABLE,
    "payment": _IMMUTABLE,
    "allocation": _IMMUTABLE,
    "settlement": _IMMUTABLE,
    "settlement_item": _IMMUTABLE,
    "advance_recovery": _IMMUTABLE,
    "stock_return": _IMMUTABLE,
    "money_reversal": _IMMUTABLE,
    "commission_adjustment": _IMMUTABLE,
    "unit_conversion": _IMMUTABLE,
}
