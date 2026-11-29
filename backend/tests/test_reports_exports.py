"""Scoped reports and CSV exports over posted data; exports are audited and post nothing."""

from __future__ import annotations

import csv
import io
from typing import Any

from tests.conftest import ApiClient, superuser_sql
from tests.test_documents_patti import economic_counts, golden_lot


async def test_reports_over_golden_lot(owner: ApiClient) -> None:
    g = await golden_lot(owner)
    before = economic_counts()

    stock = (await owner.get("/api/reports/lot-stock")).json()
    item = next(i for i in stock["items"] if i["lot_ref"] == g["lot"]["short_ref"])
    assert (item["received"], item["sold"], item["returned"], item["remaining"]) == ("40", "40", "0", "0")
    assert stock["excludes_drafts"] is True

    dues = (await owner.get("/api/reports/buyer-dues")).json()
    by_ref = {i["ref"]: i for i in dues["items"]}
    assert by_ref[g["salim"]["short_ref"]]["buyer_receivable_paise"] == "1058000"
    assert by_ref[g["gupta"]["short_ref"]]["buyer_receivable_paise"] == "320000"
    assert dues["total_due_paise"] == str(1058000 + 320000)

    pay = (await owner.get("/api/reports/farmer-payables")).json()
    ramesh = next(i for i in pay["items"] if i["ref"] == g["farmer"]["short_ref"])
    assert ramesh["farmer_payable_paise"] == "1022700" and ramesh["farmer_advance_paise"] == "0"
    assert ramesh["opening_status"] == "known"

    comm = (await owner.get("/api/reports/commission")).json()
    assert comm["posted_commission_income_paise"] == "79300"
    assert comm["days"][0]["full_settlement"]["farmer_fee_paise"] == "79300"

    cash = (await owner.get("/api/reports/cash-position")).json()
    assert cash["opening_incomplete"] is True and cash["warning"]
    assert cash["accounts"]["cash"]["opening_verified"] is False
    assert cash["accounts"]["cash"]["inflow_paise"] == "594000"
    assert cash["accounts"]["cash"]["position_paise"] == "594000"

    summary = (await owner.get("/api/reports/day-summary")).json()
    assert summary["sales"]["full_settlement"]["gross_paise"] == "1322000"

    assert (await owner.get("/api/reports/nope")).status_code == 404
    assert (await owner.get("/api/reports/lot-stock", params={"date": "29-11-2026"})).status_code == 422
    assert economic_counts() == before


async def test_csv_exports_are_scoped_and_audited(owner: ApiClient, client_factory: Any) -> None:
    g = await golden_lot(owner)
    before = economic_counts()
    r = await owner.get("/api/exports/sales.csv")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert sorted(int(x["gross_paise"]) for x in rows) == [320000, 408000, 594000]
    assert {x["lot_ref"] for x in rows} == {g["lot"]["short_ref"]}

    r = await owner.get("/api/exports/journal.csv")
    lines = list(csv.DictReader(io.StringIO(r.text)))
    assert sum(int(x["debit_paise"]) for x in lines) == sum(int(x["credit_paise"]) for x in lines) > 0

    for name in ("payments", "lot-stock", "buyer-dues", "farmer-payables", "commission", "cash-position"):
        r = await owner.get(f"/api/exports/{name}.csv")
        assert r.status_code == 200, (name, r.text)
    audits = superuser_sql(
        "SELECT after->>'export', (after->>'rows')::int FROM audit_event WHERE action = 'export.downloaded' "
        "ORDER BY created_at"
    )
    assert [a[0] for a in audits] == [
        "sales",
        "journal",
        "payments",
        "lot-stock",
        "buyer-dues",
        "farmer-payables",
        "commission",
        "cash-position",
    ]
    assert audits[0][1] == 3
    comm = list(csv.DictReader(io.StringIO((await owner.get("/api/exports/commission.csv")).text)))
    assert comm[-1]["farmer_fee_paise"] == "79300"
    cash = list(csv.DictReader(io.StringIO((await owner.get("/api/exports/cash-position.csv")).text)))
    assert {r["account"]: r["opening_verified"] for r in cash} == {"cash": "False", "upi": "False", "bank": "False"}
    assert economic_counts() == before

    other = client_factory()
    await other.login("+919800000003")
    await other.create_workspace("Other Traders")
    r = await other.get("/api/exports/sales.csv")
    assert r.status_code == 200
    assert list(csv.DictReader(io.StringIO(r.text))) == []
    r = await other.get("/api/exports/sales.csv", ws=owner.ws)
    assert r.status_code == 404
    assert (await owner.get("/api/exports/secrets.csv")).status_code == 404


async def test_csv_cells_cannot_inject_formulas(owner: ApiClient) -> None:
    farmer = await owner.create_party("=HYPERLINK(1)", ["farmer"], locality="Baldi")
    await owner.create_lot(farmer["id"])
    r = await owner.get("/api/exports/lot-stock.csv")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert rows[0]["farmer_name"] == "'=HYPERLINK(1)"
