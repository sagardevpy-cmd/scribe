from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import execute, fetch_one

ACCOUNTS = frozenset(
    {
        "cash",
        "upi",
        "bank",
        "buyer_receivable",
        "farmer_payable",
        "farmer_advance_receivable",
        "commission_income",
        "labour_payable",
        "transport_payable",
        "fee_receivable",
        "party_credit",
        "opening_balance_control",
    }
)


@dataclass(frozen=True)
class Line:
    account: str
    debit_paise: int = 0
    credit_paise: int = 0
    party_id: UUID | None = None
    party_ref: str | None = None

    def __post_init__(self) -> None:
        if self.account not in ACCOUNTS:
            raise ValueError(f"unknown account {self.account}")
        if (self.debit_paise > 0) == (self.credit_paise > 0) or min(self.debit_paise, self.credit_paise) < 0:
            raise ValueError("a journal line has exactly one positive side")

    def wire(self) -> dict[str, Any]:
        return {
            "account": self.account,
            "party_ref": self.party_ref,
            "debit_paise": str(self.debit_paise),
            "credit_paise": str(self.credit_paise),
        }


def assert_balanced(lines: list[Line]) -> None:
    if not lines:
        return
    debit = sum(line.debit_paise for line in lines)
    credit = sum(line.credit_paise for line in lines)
    if len(lines) < 2 or debit != credit or debit <= 0:
        raise ValueError("journal must have at least two lines and balance")


async def post_journal(
    conn: AsyncConnection,
    workspace_id: UUID,
    business_event_id: UUID,
    lines: list[Line],
    *,
    effective_date: date,
    posting_date: date,
    memo: str,
) -> UUID | None:
    if not lines:
        return None
    assert_balanced(lines)
    journal_id = uuid.uuid4()
    await execute(
        conn,
        """
        INSERT INTO journal (workspace_id, id, business_event_id, status, effective_date, posting_date, memo)
        VALUES (:ws, :id, :ev, 'posted', :eff, :post, :memo)
        """,
        {
            "ws": workspace_id,
            "id": journal_id,
            "ev": business_event_id,
            "eff": effective_date,
            "post": posting_date,
            "memo": memo,
        },
    )
    for n, line in enumerate(lines, start=1):
        await execute(
            conn,
            """
            INSERT INTO journal_line (workspace_id, id, journal_id, line_no, account, party_id, debit_paise,
                                      credit_paise)
            VALUES (:ws, :id, :j, :n, :acct, :party, :dr, :cr)
            """,
            {
                "ws": workspace_id,
                "id": uuid.uuid4(),
                "j": journal_id,
                "n": n,
                "acct": line.account,
                "party": line.party_id,
                "dr": line.debit_paise,
                "cr": line.credit_paise,
            },
        )
    return journal_id


async def open_business_day(conn: AsyncConnection, workspace_id: UUID, local_date: date) -> dict[str, Any]:
    await execute(
        conn,
        "INSERT INTO business_day (workspace_id, id, local_date) VALUES (:ws, :id, :d) ON CONFLICT DO NOTHING",
        {"ws": workspace_id, "id": uuid.uuid4(), "d": local_date},
    )
    row = await fetch_one(
        conn,
        "SELECT id, status FROM business_day WHERE workspace_id = :ws AND local_date = :d FOR SHARE",
        {"ws": workspace_id, "d": local_date},
    )
    assert row is not None
    return row
