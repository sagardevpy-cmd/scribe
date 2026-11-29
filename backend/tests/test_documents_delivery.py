"""D34 optional farmer document delivery and reversal-aware patti quantities."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.documents import delivery
from tests.conftest import ApiClient, superuser_sql
from tests.money_helpers import sale
from tests.test_accounting_reversal import _reverse
from tests.test_documents_patti import download, golden_lot, issue, pdf_text

NON_EVENT_TABLES = (
    "journal",
    "journal_line",
    "payment",
    "allocation",
    "advance_recovery",
    "settlement",
    "quantity_movement",
    "advance",
)


def money_counts() -> dict[str, int]:
    return {t: superuser_sql(f"SELECT count(*) FROM {t}")[0][0] for t in NON_EVENT_TABLES}


async def test_delivery_blocked_without_whatsapp_credentials(owner: ApiClient) -> None:
    g = await golden_lot(owner)
    doc = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "en"})
    r = await owner.post(
        f"/api/documents/{doc['id']}/delivery-drafts", {"destination_phone": "+919812300001", "channel": "whatsapp"}
    )
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["kind"] == "document_delivery" and d["status"] == "blocked" and d["can_confirm"] is False
    assert d["preview"]["eligibility"] == {"channel_configured": False, "blocked_reason": "not_configured"}
    assert d["preview"]["destination"]["phone_masked"].endswith("0001")
    r = await owner.confirm(d)
    assert r.status_code == 409, r.text
    assert superuser_sql("SELECT count(*) FROM whatsapp_outbound") == [(0,)]


async def test_delivery_confirm_queues_outbox_only(owner: ApiClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(delivery, "get_settings", lambda: SimpleNamespace(whatsapp_outbound_configured=True))
    g = await golden_lot(owner)
    doc = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "hi"})
    before = money_counts()
    r = await owner.post(f"/api/documents/{doc['id']}/delivery-drafts", {"destination_phone": "+919812300001"})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "awaiting_confirmation", d
    assert d["preview"]["language"] == "hi" and "₹10,227.00" in d["preview"]["message_text"]
    out = await owner.confirm(d, key="deliver-once-1")
    assert out.status_code == 200, out.text
    dl = out.json()["receipt"]["result"]["delivery"]
    assert dl["serial"] == doc["serial"] and dl["revision"] == 1 and dl["state"] == "pending"
    again = await owner.confirm(d, key="deliver-once-1")
    assert again.json()["receipt"]["id"] == out.json()["receipt"]["id"]
    rows = superuser_sql("SELECT to_wa_id, message_type, body->>'text', state FROM whatsapp_outbound")
    assert len(rows) == 1
    to, mtype, text, state = rows[0]
    assert (to, mtype, state) == ("919812300001", "text", "pending")
    assert "₹13,220.00" in text and "₹10,227.00" in text and "http" not in text
    assert money_counts() == before
    assert superuser_sql("SELECT count(*) FROM job WHERE kind = 'whatsapp_send'") == [(1,)]


async def test_delivery_other_business_not_found(owner: ApiClient, client_factory: Any) -> None:
    g = await golden_lot(owner)
    doc = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "en"})
    other = client_factory()
    await other.login("+919800000005")
    await other.create_workspace("Other Traders")
    r = await other.post(f"/api/documents/{doc['id']}/delivery-drafts", {"destination_phone": "+919812300001"})
    assert r.status_code == 404
    r = await owner.post(f"/api/documents/{doc['id']}/delivery-drafts", {"destination_phone": "12"})
    assert r.status_code == 422


async def test_patti_quantities_exclude_reversed_sale(app: Any, owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    s = await sale(owner, lot["id"], buyer["id"], "12", "340", "credit")
    await sale(owner, lot["id"], buyer["id"], "8", "300", "credit")
    await _reverse(app, owner, s["receipt"]["business_event_id"])
    doc = await issue(owner, {"type": "lot_patti", "subject_id": lot["id"], "language": "en"})
    q = (await owner.get(f"/api/documents/{doc['id']}")).json()["snapshot"]["quantities"]
    assert (q["received"], q["sold"], q["remaining"], q["adjustment"]) == ("40", "8", "32", "0")
    assert doc["totals"]["gross_paise"] == "240000"
    text = pdf_text(await download(owner, doc))
    assert "₹4,080.00" not in text and "₹2,400.00" in text
    stock = (await owner.get("/api/reports/lot-stock")).json()["items"][0]
    assert (stock["received"], stock["sold"], stock["remaining"]) == ("40", "8", "32")


async def test_patti_received_after_intake_correction(app: Any, owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot = await owner.create_lot(farmer["id"])
    intake_event = superuser_sql("SELECT business_event_id::text FROM lot WHERE id = %s", (lot["id"],))[0][0]
    await _reverse(app, owner, intake_event)
    r = await owner.post(f"/api/lots/{lot['id']}/arrivals/drafts", {"quantity": "35", "transport_paise": "0"})
    assert r.status_code == 201, r.text
    assert (await owner.confirm(r.json())).status_code == 200
    doc = await issue(owner, {"type": "lot_patti", "subject_id": lot["id"], "language": "en"})
    q = (await owner.get(f"/api/documents/{doc['id']}")).json()["snapshot"]["quantities"]
    assert (q["received"], q["sold"], q["remaining"], q["adjustment"]) == ("35", "0", "35", "0")
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "35"
    stock = (await owner.get("/api/reports/lot-stock")).json()["items"][0]
    assert (stock["received"], stock["remaining"]) == ("35", "35")
