"""Deterministic, scoped business reports and CSV exports over posted rows only (drafts are excluded)."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import fetch_all, fetch_one
from app.domain.values import dec_str

REPORTS = ("day-summary", "lot-stock", "buyer-dues", "farmer-payables", "commission", "cash-position")
EXPORTS = (
    "journal",
    "sales",
    "payments",
    "lot-stock",
    "buyer-dues",
    "farmer-payables",
    "commission",
    "cash-position",
)
MONEY_ACCOUNTS = ("cash", "upi", "bank")


def _not_reversed(alias: str) -> str:
    """SQL guard excluding rows whose business event was reversed (shared predicate from accounting)."""
    from app.domain.accounting import live

    return " AND " + live(alias)


def _p(n: Any) -> str:
    return str(int(n or 0))


def _q(d: Any) -> str:
    return dec_str(Decimal(str(d or 0)))


async def _commission_posted(conn: AsyncConnection, start: date, end: date) -> int:
    v = await fetch_one(
        conn,
        """
        SELECT coalesce(sum(l.credit_paise - l.debit_paise), 0) AS c
        FROM journal_line l JOIN journal j ON j.id = l.journal_id
        WHERE l.account = 'commission_income' AND j.effective_date BETWEEN :s AND :e
        """,
        {"s": start, "e": end},
    )
    return int(v["c"]) if v else 0


async def lot_stock_rows(conn: AsyncConnection, status: str | None = None) -> list[dict[str, Any]]:
    from app.domain.accounting import live as live_predicate

    live = live_predicate("m")
    rows = await fetch_all(
        conn,
        f"""
        SELECT l.id, l.short_ref, l.crop, l.unit, l.status, p.short_ref AS farmer_ref, p.display_name AS farmer_name,
          coalesce(sum(CASE WHEN m.movement_type = 'received' THEN m.quantity
                            WHEN m.movement_type = 'amend_out' AND m.arrival_id IS NOT NULL THEN -m.quantity
                       END), 0) AS received,
          coalesce(sum(m.quantity) FILTER (WHERE m.movement_type = 'sold' AND {live}), 0) AS sold,
          coalesce(sum(m.quantity) FILTER (WHERE m.movement_type = 'returned' AND {live}), 0) AS returned,
          coalesce(sum(m.quantity) FILTER (WHERE m.movement_type = 'damaged' AND {live}), 0) AS damaged,
          coalesce(sum(CASE WHEN m.movement_type IN ('received', 'amend_in') THEN m.quantity
                            ELSE -m.quantity END), 0) AS stock
        FROM lot l JOIN party p ON p.id = l.farmer_id
        LEFT JOIN quantity_movement m ON m.lot_id = l.id
        {"WHERE l.status = :status" if status else ""}
        GROUP BY l.id, p.short_ref, p.display_name
        ORDER BY l.short_ref
        """,
        {"status": status} if status else {},
    )
    out = []
    for r in rows:
        remaining = r["stock"]
        adjustment = remaining - (r["received"] - r["sold"] - r["returned"] - r["damaged"])
        out.append(
            {
                "lot_id": str(r["id"]),
                "lot_ref": r["short_ref"],
                "farmer_ref": r["farmer_ref"],
                "farmer_name": r["farmer_name"],
                "crop": r["crop"],
                "unit": r["unit"],
                "status": r["status"],
                "received": _q(r["received"]),
                "sold": _q(r["sold"]),
                "returned": _q(r["returned"]),
                "damaged": _q(r["damaged"]),
                "adjustment": _q(adjustment),
                "remaining": _q(remaining),
                "open": r["status"] != "closed",
            }
        )
    return out


async def party_balance_rows(conn: AsyncConnection, role: str, d: date) -> list[dict[str, Any]]:
    rows = await fetch_all(
        conn,
        """
        SELECT p.id, p.short_ref, p.display_name, p.locality,
          coalesce(sum(l.debit_paise - l.credit_paise) FILTER (WHERE l.account = 'buyer_receivable'), 0) AS br,
          coalesce(sum(l.credit_paise - l.debit_paise) FILTER (WHERE l.account = 'farmer_payable'), 0) AS fp,
          coalesce(sum(l.debit_paise - l.credit_paise)
                   FILTER (WHERE l.account = 'farmer_advance_receivable'), 0) AS fa,
          coalesce(sum(l.credit_paise - l.debit_paise) FILTER (WHERE l.account = 'party_credit'), 0) AS pc,
          (EXISTS (SELECT 1 FROM party_opening_status s WHERE s.party_id = p.id)
           OR EXISTS (SELECT 1 FROM opening_entry o WHERE o.party_id = p.id)) AS opening_known
        FROM party p
        JOIN party_role r ON r.party_id = p.id AND r.role = :role
        LEFT JOIN (journal_line l JOIN journal j ON j.id = l.journal_id AND j.effective_date <= :d)
          ON l.party_id = p.id
        GROUP BY p.id ORDER BY p.short_ref
        """,
        {"role": role, "d": d},
    )
    return [
        {
            "party_id": str(r["id"]),
            "ref": r["short_ref"],
            "name": r["display_name"],
            "locality": r["locality"],
            "buyer_receivable_paise": _p(r["br"]),
            "farmer_payable_paise": _p(r["fp"]),
            "farmer_advance_paise": _p(r["fa"]),
            "party_credit_paise": _p(r["pc"]),
            "opening_status": "known" if r["opening_known"] else "unknown",
        }
        for r in rows
    ]


async def day_summary(conn: AsyncConnection, d: date) -> dict[str, Any]:
    """Delegates the numbers to the accounting module's day summary (single source), adding prior-period
    adjustment labels and the excluded-draft count."""
    from app.domain.accounting import day_summary as accounting_day_summary

    out = await accounting_day_summary(conn, d)
    prior = await fetch_all(
        conn,
        """
        SELECT j.id, j.effective_date, e.kind FROM journal j JOIN business_event e ON e.id = j.business_event_id
        WHERE j.posting_date = :d AND j.effective_date < :d AND e.kind <> 'opening_balance' ORDER BY j.posted_at
        """,
        {"d": d},
    )
    pending = await fetch_one(
        conn,
        "SELECT count(*) AS n FROM draft WHERE status IN ('awaiting_confirmation', 'blocked') AND "
        "workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid",
    )
    out["report"] = "day-summary"
    out["prior_period_adjustments"] = [
        {"journal_id": str(r["id"]), "effective_date": r["effective_date"].isoformat(), "kind": r["kind"]}
        for r in prior
    ]
    out["excluded"] = {"pending_drafts": int(pending["n"]) if pending else 0}
    return out


async def commission_report(conn: AsyncConnection, start: date, end: date) -> dict[str, Any]:
    live = _not_reversed("sale")
    rows = await fetch_all(
        conn,
        f"""
        SELECT effective_date, deal_mode, sum(farmer_fee_paise) AS ff, sum(buyer_fee_paise) AS bf,
               sum(gross_paise) AS g, count(*) AS n
        FROM sale WHERE effective_date BETWEEN :s AND :e {live}
        GROUP BY effective_date, deal_mode ORDER BY effective_date
        """,
        {"s": start, "e": end},
    )
    days: dict[str, dict[str, Any]] = {}
    for r in rows:
        day = days.setdefault(
            r["effective_date"].isoformat(),
            {"date": r["effective_date"].isoformat(), "full_settlement": None, "fee_only": None},
        )
        day[r["deal_mode"]] = {
            "sales": r["n"],
            "gross_paise": _p(r["g"]),
            "farmer_fee_paise": _p(r["ff"]),
            "buyer_fee_paise": _p(r["bf"]),
        }
    adj = await fetch_all(
        conn,
        f"""
        SELECT e.effective_date, c.side, sum(c.amount_paise) AS amt
        FROM commission_adjustment c JOIN business_event e ON e.id = c.business_event_id
        WHERE e.effective_date BETWEEN :s AND :e{_not_reversed("c")}
        GROUP BY e.effective_date, c.side
        """,
        {"s": start, "e": end},
    )
    for r in adj:
        day = days.setdefault(
            r["effective_date"].isoformat(),
            {"date": r["effective_date"].isoformat(), "full_settlement": None, "fee_only": None},
        )
        a = day.setdefault("adjustments", {"farmer_paise": "0", "buyer_paise": "0"})
        a[f"{r['side']}_paise"] = _p(int(a[f"{r['side']}_paise"]) + int(r["amt"]))
    for day in days.values():
        day.setdefault("adjustments", {"farmer_paise": "0", "buyer_paise": "0"})
        ff = sum(int(day[m]["farmer_fee_paise"]) for m in ("full_settlement", "fee_only") if day[m])
        bf = sum(int(day[m]["buyer_fee_paise"]) for m in ("full_settlement", "fee_only") if day[m])
        day["farmer_commission_paise"] = _p(ff + int(day["adjustments"]["farmer_paise"]))
        day["buyer_commission_paise"] = _p(bf + int(day["adjustments"]["buyer_paise"]))
    return {
        "report": "commission",
        "from": start.isoformat(),
        "to": end.isoformat(),
        "posted_commission_income_paise": _p(await _commission_posted(conn, start, end)),
        "days": sorted(days.values(), key=lambda d: d["date"]),
    }


async def cash_position(conn: AsyncConnection, d: date) -> dict[str, Any]:
    opening = await fetch_all(
        conn,
        """
        SELECT l.account, sum(l.debit_paise - l.credit_paise) AS amt
        FROM journal_line l JOIN journal j ON j.id = l.journal_id
        WHERE l.account IN ('cash', 'upi', 'bank') AND j.effective_date <= :d
          AND EXISTS (SELECT 1 FROM journal_line o WHERE o.journal_id = j.id AND o.account = 'opening_balance_control')
        GROUP BY l.account
        """,
        {"d": d},
    )
    movement = await fetch_all(
        conn,
        """
        SELECT l.account,
          coalesce(sum(l.debit_paise) FILTER (WHERE j.effective_date = :d), 0) AS inflow,
          coalesce(sum(l.credit_paise) FILTER (WHERE j.effective_date = :d), 0) AS outflow,
          coalesce(sum(l.debit_paise - l.credit_paise) FILTER (WHERE j.effective_date < :d), 0) AS before,
          coalesce(sum(l.debit_paise - l.credit_paise), 0) AS closing
        FROM journal_line l JOIN journal j ON j.id = l.journal_id
        WHERE l.account IN ('cash', 'upi', 'bank') AND j.effective_date <= :d
          AND NOT EXISTS (SELECT 1 FROM journal_line o WHERE o.journal_id = j.id
                          AND o.account = 'opening_balance_control')
        GROUP BY l.account
        """,
        {"d": d},
    )
    open_map = {r["account"]: int(r["amt"]) for r in opening}
    mov_map = {r["account"]: r for r in movement}
    accounts = {}
    for acct in MONEY_ACCOUNTS:
        m = mov_map.get(acct)
        verified = acct in open_map
        accounts[acct] = {
            "opening_verified": verified,
            "verified_opening_paise": _p(open_map.get(acct, 0)) if verified else None,
            "recorded_before_day_paise": _p(m["before"] if m else 0),
            "inflow_paise": _p(m["inflow"] if m else 0),
            "outflow_paise": _p(m["outflow"] if m else 0),
            "position_paise": _p(open_map.get(acct, 0) + (int(m["closing"]) if m else 0)),
        }
    incomplete = not accounts["cash"]["opening_verified"]
    return {
        "report": "cash-position",
        "date": d.isoformat(),
        "accounts": accounts,
        "opening_incomplete": incomplete,
        "warning": (
            "Opening cash has not been verified; the position covers recorded movements only." if incomplete else None
        ),
    }


async def build_report(
    conn: AsyncConnection, report: str, d: date, start: date | None, status: str | None
) -> dict[str, Any]:
    if report == "day-summary":
        return await day_summary(conn, d)
    if report == "lot-stock":
        rows = await lot_stock_rows(conn, status)
        groups: dict[tuple[str, str], Decimal] = {}
        for r in rows:
            if r["open"] and Decimal(r["remaining"]) > 0:
                k = (f"{r['farmer_ref']} · {r['farmer_name']}", f"{r['crop']} ({r['unit']})")
                groups[k] = groups.get(k, Decimal(0)) + Decimal(r["remaining"])
        return {
            "report": "lot-stock",
            "items": rows,
            "open_by_farmer_crop": [
                {"farmer": f, "crop": c, "remaining": _q(q)} for (f, c), q in sorted(groups.items())
            ],
        }
    if report == "buyer-dues":
        rows = [
            r
            for r in await party_balance_rows(conn, "buyer", d)
            if int(r["buyer_receivable_paise"]) or int(r["party_credit_paise"]) or r["opening_status"] == "unknown"
        ]
        return {
            "report": "buyer-dues",
            "date": d.isoformat(),
            "items": [
                {
                    k: r[k]
                    for k in (
                        "party_id",
                        "ref",
                        "name",
                        "buyer_receivable_paise",
                        "party_credit_paise",
                        "opening_status",
                    )
                }
                for r in rows
            ],
            "total_due_paise": _p(sum(int(r["buyer_receivable_paise"]) for r in rows)),
        }
    if report == "farmer-payables":
        rows = [
            r
            for r in await party_balance_rows(conn, "farmer", d)
            if int(r["farmer_payable_paise"]) or int(r["farmer_advance_paise"]) or r["opening_status"] == "unknown"
        ]
        return {
            "report": "farmer-payables",
            "date": d.isoformat(),
            "items": [
                {
                    k: r[k]
                    for k in (
                        "party_id",
                        "ref",
                        "name",
                        "locality",
                        "farmer_payable_paise",
                        "farmer_advance_paise",
                        "opening_status",
                    )
                }
                for r in rows
            ],
            "total_payable_paise": _p(sum(int(r["farmer_payable_paise"]) for r in rows)),
            "total_advances_outstanding_paise": _p(sum(int(r["farmer_advance_paise"]) for r in rows)),
        }
    if report == "commission":
        return await commission_report(conn, start or d - timedelta(days=0), d)
    if report == "cash-position":
        return await cash_position(conn, d)
    raise KeyError(report)


_FORMULA = re.compile(r"^[=+\-@\t\r]")
_NUMERIC = re.compile(r"^-?\d+(\.\d+)?$")


def _cell(v: Any) -> str:
    s = "" if v is None else str(v)
    if _FORMULA.match(s) and not _NUMERIC.match(s):
        return "'" + s
    return s


def to_csv(header: list[str], rows: list[list[Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(header)
    for r in rows:
        w.writerow([_cell(c) for c in r])
    return buf.getvalue()


async def build_export(conn: AsyncConnection, export: str, start: date, end: date) -> tuple[list[str], list[list]]:
    if export == "journal":
        rows = await fetch_all(
            conn,
            """
            SELECT j.effective_date, j.posting_date, e.kind, j.id AS journal_id, l.line_no, l.account,
                   p.short_ref, l.debit_paise, l.credit_paise, j.memo
            FROM journal_line l JOIN journal j ON j.id = l.journal_id
            JOIN business_event e ON e.id = j.business_event_id
            LEFT JOIN party p ON p.id = l.party_id
            WHERE j.effective_date BETWEEN :s AND :e ORDER BY j.effective_date, j.posted_at, j.id, l.line_no
            """,
            {"s": start, "e": end},
        )
        return (
            [
                "effective_date",
                "posting_date",
                "event_kind",
                "journal_id",
                "line_no",
                "account",
                "party_ref",
                "debit_paise",
                "credit_paise",
                "memo",
            ],
            [
                [
                    r["effective_date"],
                    r["posting_date"],
                    r["kind"],
                    r["journal_id"],
                    r["line_no"],
                    r["account"],
                    r["short_ref"],
                    r["debit_paise"],
                    r["credit_paise"],
                    r["memo"],
                ]
                for r in rows
            ],
        )
    if export == "sales":
        live = _not_reversed("s")
        rows = await fetch_all(
            conn,
            f"""
            SELECT s.effective_date, l.short_ref AS lot_ref, l.crop, f.short_ref AS farmer_ref,
                   b.short_ref AS buyer_ref,
                   b.display_name AS buyer_name, s.deal_mode, s.quantity, s.unit, s.rate_rupees, s.gross_paise,
                   s.farmer_fee_paise, s.buyer_fee_paise, s.buyer_labour_paise, s.buyer_transport_paise,
                   s.payment_mode, s.id
            FROM sale s JOIN lot l ON l.id = s.lot_id JOIN party f ON f.id = s.farmer_id
            JOIN party b ON b.id = s.buyer_id
            WHERE s.effective_date BETWEEN :s AND :e {live} ORDER BY s.effective_date, s.created_at, s.id
            """,
            {"s": start, "e": end},
        )
        return (
            [
                "date",
                "lot_ref",
                "crop",
                "farmer_ref",
                "buyer_ref",
                "buyer_name",
                "deal_mode",
                "quantity",
                "unit",
                "rate_rupees",
                "gross_paise",
                "farmer_fee_paise",
                "buyer_fee_paise",
                "buyer_labour_paise",
                "buyer_transport_paise",
                "payment_mode",
                "sale_id",
            ],
            [
                [
                    r["effective_date"],
                    r["lot_ref"],
                    r["crop"],
                    r["farmer_ref"],
                    r["buyer_ref"],
                    r["buyer_name"],
                    r["deal_mode"],
                    _q(r["quantity"]),
                    r["unit"],
                    r["rate_rupees"],
                    r["gross_paise"],
                    r["farmer_fee_paise"],
                    r["buyer_fee_paise"],
                    r["buyer_labour_paise"],
                    r["buyer_transport_paise"],
                    r["payment_mode"],
                    r["id"],
                ]
                for r in rows
            ],
        )
    if export == "payments":
        live = _not_reversed("y")
        rows = await fetch_all(
            conn,
            f"""
            SELECT y.effective_date, y.kind, p.short_ref, y.category, y.money_account, y.amount_paise,
                   y.payable_paise, y.advance_paise, y.unapplied_paise, y.id
            FROM payment y LEFT JOIN party p ON p.id = y.party_id
            WHERE y.effective_date BETWEEN :s AND :e {live} ORDER BY y.effective_date, y.created_at, y.id
            """,
            {"s": start, "e": end},
        )
        return (
            [
                "date",
                "kind",
                "party_ref",
                "category",
                "mode",
                "amount_paise",
                "payable_paise",
                "advance_paise",
                "unapplied_paise",
                "payment_id",
            ],
            [
                [
                    r["effective_date"],
                    r["kind"],
                    r["short_ref"],
                    r["category"],
                    r["money_account"],
                    r["amount_paise"],
                    r["payable_paise"],
                    r["advance_paise"],
                    r["unapplied_paise"],
                    r["id"],
                ]
                for r in rows
            ],
        )
    if export == "commission":
        rep = await commission_report(conn, start, end)
        cols = ["date", "deal_mode", "sales", "gross_paise", "farmer_fee_paise", "buyer_fee_paise"]
        out = []
        for day in rep["days"]:
            for mode in ("full_settlement", "fee_only"):
                if day[mode]:
                    b = day[mode]
                    out.append(
                        [day["date"], mode, b["sales"], b["gross_paise"], b["farmer_fee_paise"], b["buyer_fee_paise"]]
                    )
            adj = day["adjustments"]
            if adj["farmer_paise"] != "0" or adj["buyer_paise"] != "0":
                out.append([day["date"], "commission_adjustment", "", "", adj["farmer_paise"], adj["buyer_paise"]])
        out.append(["", "posted_commission_income", "", "", rep["posted_commission_income_paise"], ""])
        return cols, out
    if export == "cash-position":
        rep = await cash_position(conn, end)
        cols = [
            "date",
            "account",
            "opening_verified",
            "verified_opening_paise",
            "recorded_before_day_paise",
            "inflow_paise",
            "outflow_paise",
            "position_paise",
        ]
        return cols, [
            [
                rep["date"],
                acct,
                a["opening_verified"],
                a["verified_opening_paise"],
                a["recorded_before_day_paise"],
                a["inflow_paise"],
                a["outflow_paise"],
                a["position_paise"],
            ]
            for acct, a in rep["accounts"].items()
        ]
    if export == "lot-stock":
        items = await lot_stock_rows(conn)
        cols = [
            "lot_ref",
            "farmer_ref",
            "farmer_name",
            "crop",
            "unit",
            "status",
            "received",
            "sold",
            "returned",
            "damaged",
            "remaining",
        ]
        return cols, [[r[c] for c in cols] for r in items]
    role = "buyer" if export == "buyer-dues" else "farmer"
    items = await party_balance_rows(conn, role, end)
    cols = (
        ["ref", "name", "buyer_receivable_paise", "party_credit_paise", "opening_status"]
        if role == "buyer"
        else ["ref", "name", "locality", "farmer_payable_paise", "farmer_advance_paise", "opening_status"]
    )
    return cols, [[r[c] for c in cols] for r in items]
