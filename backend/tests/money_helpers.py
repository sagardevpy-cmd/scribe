from __future__ import annotations

from typing import Any

from tests.conftest import ApiClient, superuser_sql


async def confirm_ok(c: ApiClient, draft: dict[str, Any], key: str | None = None) -> dict[str, Any]:
    r = await c.confirm(draft, key)
    assert r.status_code == 200, r.text
    return r.json()


async def draft_ok(c: ApiClient, url: str, body: dict[str, Any]) -> dict[str, Any]:
    r = await c.post(url, body)
    assert r.status_code == 201, r.text
    return r.json()


async def sale(c: ApiClient, lot_id: str, buyer_id: str, qty: str, rate: str, mode: str = "credit", **kw: Any) -> dict:
    d = await draft_ok(
        c,
        "/api/sales/drafts",
        {"lot_id": lot_id, "buyer_id": buyer_id, "quantity": qty, "rate_rupees": rate, "payment_mode": mode, **kw},
    )
    assert d["can_confirm"], d
    return await confirm_ok(c, d)


async def balances(c: ApiClient, party_id: str) -> dict[str, str]:
    r = await c.get(f"/api/parties/{party_id}/balances")
    assert r.status_code == 200, r.text
    return r.json()["balances"]


async def opening(c: ApiClient, party_id: str, kind: str, amount_paise: str) -> dict:
    d = await draft_ok(
        c,
        "/api/opening-balances/drafts",
        {
            "party_id": party_id,
            "kind": kind,
            "amount_paise": amount_paise,
            "effective_date": "2026-11-01",
            "source_note": "old khata book",
        },
    )
    return await confirm_ok(c, d)


def all_journals_balanced() -> None:
    rows = superuser_sql(
        "SELECT j.id, count(l.id), coalesce(sum(l.debit_paise),0), coalesce(sum(l.credit_paise),0) "
        "FROM journal j LEFT JOIN journal_line l ON l.journal_id = j.id GROUP BY j.id"
    )
    for _jid, n, d, c in rows:
        assert n >= 2 and d == c and d > 0


def ledger_totals() -> dict[str, int]:
    rows = superuser_sql("SELECT account, sum(debit_paise) - sum(credit_paise) FROM journal_line GROUP BY account")
    return {a: int(v) for a, v in rows}
