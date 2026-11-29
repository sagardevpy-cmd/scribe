"""D-02 carried lot label, D-08 document revisions across an amendment, scenario 5 fee-only brokerage contrast."""

from __future__ import annotations

from typing import Any

from tests.conftest import ApiClient, superuser_sql
from tests.money_helpers import sale
from tests.test_accounting_reversal import _reverse
from tests.test_documents_patti import download, issue, pdf_text


async def test_d02_carried_lot_patti_is_labelled_open(owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    await sale(owner, lot["id"], buyer["id"], "25", "340", "credit")
    carry = (await owner.post(f"/api/lots/{lot['id']}/carry/drafts", {})).json()
    assert carry["kind"] == "lot_carry", carry
    assert (await owner.confirm(carry)).status_code == 200
    doc = await issue(owner, {"type": "lot_patti", "subject_id": lot["id"], "language": "en"})
    assert doc["status"] == "open" and doc["settlement_status"] == "provisional"
    snap = (await owner.get(f"/api/documents/{doc['id']}")).json()["snapshot"]
    assert snap["lot"]["open"] is True and snap["lot"]["carried"] is True
    assert (snap["quantities"]["received"], snap["quantities"]["sold"], snap["quantities"]["remaining"]) == (
        "40",
        "25",
        "15",
    )
    text = pdf_text(await download(owner, doc))
    assert "Open / carried — not finally settled" in text and "Settled" not in text
    daily = await issue(owner, {"type": "farmer_daily_patti", "subject_id": farmer["id"], "language": "en"})
    assert daily["status"] == "open_lots"
    assert "Daily statement (open lots)" in pdf_text(await download(owner, daily))


async def test_d08_issued_document_survives_amendment(app: Any, owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    wrong = await sale(owner, lot["id"], buyer["id"], "12", "340", "credit")
    body = {"type": "lot_patti", "subject_id": lot["id"], "language": "en"}
    r1 = await issue(owner, body)
    assert r1["totals"]["gross_paise"] == "408000"
    pdf1 = await download(owner, r1)

    # Authorised correction: reverse the wrong sale (amendment) and post the replacement at the right rate.
    await _reverse(app, owner, wrong["receipt"]["business_event_id"])
    await sale(owner, lot["id"], buyer["id"], "12", "330", "credit")
    r2 = await issue(owner, body)
    assert r2["revision"] == 2 and r2["serial"] == r1["serial"] and r2["predecessor_id"] == r1["id"]
    assert r2["totals"]["gross_paise"] == "396000"
    snap2 = (await owner.get(f"/api/documents/{r2['id']}")).json()["snapshot"]
    assert [s["rate_rupees"] for s in snap2["sales"]] == ["330.00"]
    assert snap2["quantities"]["sold"] == "12" and snap2["quantities"]["remaining"] == "28"
    text2 = pdf_text(await download(owner, r2))
    assert "₹3,960.00" in text2 and "₹4,080.00" not in text2

    old = (await owner.get(f"/api/documents/{r1['id']}")).json()
    assert old["snapshot"]["totals"]["gross_paise"] == "408000"
    assert [s["rate_rupees"] for s in old["snapshot"]["sales"]] == ["340.00"]
    assert [x["revision"] for x in old["revisions"]] == [1, 2]
    assert await download(owner, r1) == pdf1
    assert "₹4,080.00" in pdf_text(pdf1)


async def test_scenario5_fee_only_brokerage_statement(client_factory: Any) -> None:
    from tests.test_accounting_fixtures import charges, fresh, people

    c = await fresh(client_factory, charges("both", "2", "1"), "independent_broker")
    _farmer, buyer, lot = await people(c)
    await sale(c, lot["id"], buyer["id"], "10", "100", "credit")
    before = superuser_sql("SELECT count(*) FROM journal_line")

    doc = await issue(c, {"type": "lot_patti", "subject_id": lot["id"], "language": "en"})
    t = doc["totals"]
    assert (t["gross_paise"], t["farmer_commission_paise"], t["net_payable_paise"]) == ("0", "0", "0")
    assert (t["fee_only_gross_paise"], t["fee_only_farmer_fee_paise"], t["buyer_fee_paise"]) == (
        "100000",
        "2000",
        "1000",
    )
    assert t["farmer_account_payable_paise"] == "0" and t["farmer_account_fee_due_paise"] == "2000"
    snap = (await c.get(f"/api/documents/{doc['id']}")).json()["snapshot"]
    assert snap["fee_only"] is True
    assert (snap["quantities"]["received"], snap["quantities"]["sold"], snap["quantities"]["remaining"]) == (
        "100",
        "10",
        "90",
    )
    text = pdf_text(await download(c, doc))
    assert "Brokerage statement" in text and "Lot patti" not in text
    assert "buyer pays the farmer directly" in text
    assert "Underlying trade value (paid directly)" in text and "₹1,000.00" in text
    assert "₹20.00" in text and "₹10.00" in text
    assert "Net payable" not in text and "Remaining payable" not in text

    stmt = await issue(c, {"type": "buyer_statement", "subject_id": buyer["id"], "language": "en"})
    assert stmt["totals"]["gross_paise"] == "0" and stmt["totals"]["buyer_fee_paise"] == "1000"
    snap = (await c.get(f"/api/documents/{stmt['id']}")).json()["snapshot"]
    assert snap["closing"]["buyer_receivable_paise"] == "0"
    assert snap["closing"]["fee_receivable_paise"] == "1000"
    text = pdf_text(await download(c, stmt))
    assert "Fees due" in text and "buyer pays the farmer directly" in text
    assert superuser_sql("SELECT count(*) FROM journal_line") == before


async def test_statement_for_kept_party_lists_merged_sources(owner: ApiClient) -> None:
    from tests.money_helpers import opening

    a = await owner.create_party("Ramesh", ["buyer"], locality="Baldi")
    b = await owner.create_party("Ramesh K", ["buyer"], locality="Baldi")
    await opening(owner, a["id"], "buyer_receivable", "100000")
    await opening(owner, b["id"], "buyer_receivable", "50000")
    d = (await owner.post("/api/parties/merge-drafts", {"source_party_id": a["id"], "target_party_id": b["id"]})).json()
    assert (await owner.confirm(d)).status_code == 200
    before = superuser_sql("SELECT count(*), sum(debit_paise) FROM journal_line WHERE party_id = %s", (a["id"],))

    stmt = await issue(owner, {"type": "buyer_statement", "subject_id": b["id"], "language": "en"})
    snap = (await owner.get(f"/api/documents/{stmt['id']}")).json()["snapshot"]
    assert snap["closing"]["buyer_receivable_paise"] == "50000"
    assert [(m["party_id"], m["closing"]["buyer_receivable_paise"]) for m in snap["merged_sources"]] == [
        (a["id"], "100000")
    ]
    assert snap["combined_closing"]["buyer_receivable_paise"] == "150000"
    text = pdf_text(await download(owner, stmt))
    assert "Merged accounts (history kept separately)" in text
    assert "₹500.00" in text and "₹1,000.00" in text and "₹1,500.00" in text
    # History is not moved: the source keeps its own journal lines and balance.
    assert (
        superuser_sql("SELECT count(*), sum(debit_paise) FROM journal_line WHERE party_id = %s", (a["id"],)) == before
    )
    plain = await owner.create_party("Pappu", ["buyer"], locality="Azadpur")
    other = await issue(owner, {"type": "buyer_statement", "subject_id": plain["id"], "language": "en"})
    osnap = (await owner.get(f"/api/documents/{other['id']}")).json()["snapshot"]
    assert osnap["merged_sources"] == []
