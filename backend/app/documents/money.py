"""Exact display formatting from integer paise and decimal strings (no floats)."""

from __future__ import annotations

from decimal import Decimal


def indian_group(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups) + "," + tail


def format_inr(paise: int | str, *, symbol: bool = True) -> str:
    value = int(paise)
    sign = "-" if value < 0 else ""
    value = abs(value)
    rupees, rem = divmod(value, 100)
    body = indian_group(rupees) + f".{rem:02d}"
    return f"{sign}{'₹' if symbol else ''}{body}"


def format_qty(value: str | Decimal) -> str:
    d = Decimal(str(value))
    s = format(d.normalize(), "f")
    return "0" if s in ("-0", "") else s
