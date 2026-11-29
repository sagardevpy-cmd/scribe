"""D34 optional farmer document delivery and reversal-aware patti quantities."""

from __future__ import annotations

import csv
import io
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


async def test_delivery_blocked_without_whatsapp_credentials(owner: ApiClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        delivery, "get_settings", lambda: SimpleNamespace(whatsapp_enabled=True, whatsapp_outbound_configured=False)
    )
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
    monkeypatch.setattr(
        delivery, "get_settings", lambda: SimpleNamespace(whatsapp_enabled=True, whatsapp_outbound_configured=True)
    )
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
    rows = superuser_sql(
        "SELECT to_wa_id, message_type, body->>'text', state, body->>'artifact_id', body->>'filename' "
        "FROM whatsapp_outbound"
    )
    assert len(rows) == 1
    to, mtype, text, state, artifact_id, filename = rows[0]
    assert (to, mtype, state) == ("919812300001", "document", "pending")
    assert filename == f"{doc['serial']}-r1-hi.pdf"
    hi_artifact = superuser_sql(
        "SELECT artifact_id::text FROM document_rendering WHERE document_id = %s AND language = 'hi'", (doc["id"],)
    )
    assert artifact_id == hi_artifact[0][0]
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


async def test_commission_true_up_in_provisional_patti_and_reports(app: Any, client_factory: Any) -> None:
    from tests.test_accounting_fixtures import charges, fresh

    c = await fresh(client_factory, charges("both", "5", "5"))
    farmer = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    b1 = await c.create_party("Salim", ["buyer"], locality="Azadpur")
    b2 = await c.create_party("Pappu", ["buyer"], locality="Azadpur")
    lot = await c.create_lot(farmer["id"], transport_paise=None)
    s1 = await sale(c, lot["id"], b1["id"], "1", "10", "credit")
    await sale(c, lot["id"], b2["id"], "1", "10", "credit")
    await _reverse(app, c, s1["receipt"]["business_event_id"])
    # Live gross Rs 10 at 5% rounds to Rs 1 per side; the surviving sale posted 0, so the true-up adds Rs 1 each.
    assert sorted(superuser_sql("SELECT side, amount_paise FROM commission_adjustment")) == [
        ("buyer", 100),
        ("farmer", 100),
    ]
    patti = await issue(c, {"type": "lot_patti", "subject_id": lot["id"], "language": "en"})
    t = patti["totals"]
    assert patti["settlement_status"] == "provisional"
    assert (t["gross_paise"], t["farmer_commission_paise"], t["buyer_fee_paise"]) == ("1000", "100", "100")
    assert int(t["net_payable_paise"]) == 1000 - 100 - int(t["labour_paise"]) - int(t["transport_paise"])
    snap = (await c.get(f"/api/documents/{patti['id']}")).json()["snapshot"]
    assert {(a["side"], a["amount_paise"]) for a in snap["commission_adjustments"]} == {
        ("farmer", "100"),
        ("buyer", "100"),
    }

    daily = await issue(c, {"type": "farmer_daily_patti", "subject_id": farmer["id"], "language": "en"})
    assert daily["totals"]["farmer_commission_paise"] == "100"
    stmt = await issue(c, {"type": "buyer_statement", "subject_id": b2["id"], "language": "en"})
    assert stmt["totals"]["buyer_fee_paise"] == "100"

    comm = (await c.get("/api/reports/commission")).json()
    day = comm["days"][0]
    assert day["adjustments"] == {"farmer_paise": "100", "buyer_paise": "100"}
    assert (day["farmer_commission_paise"], day["buyer_commission_paise"]) == ("100", "100")
    assert comm["posted_commission_income_paise"] == "200"
    rows = list(csv.DictReader(io.StringIO((await c.get("/api/exports/commission.csv")).text)))
    adj = [r for r in rows if r["deal_mode"] == "commission_adjustment"]
    assert [(r["farmer_fee_paise"], r["buyer_fee_paise"]) for r in adj] == [("100", "100")]


async def test_delivery_sends_canonical_pdf_as_whatsapp_document(
    app_factory: Any, client_factory: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    import httpx
    from pydantic import SecretStr

    from app.channels.outbox import send_outbound
    from tests.conftest import make_settings

    monkeypatch.setattr(
        delivery, "get_settings", lambda: SimpleNamespace(whatsapp_enabled=True, whatsapp_outbound_configured=True)
    )
    creds = {"whatsapp_access_token": SecretStr("test-token"), "whatsapp_phone_number_id": "123456"}
    settings = make_settings(tmp_path, **creds)
    configured = app_factory(**creds)
    owner = client_factory(configured)
    await owner.login("+919812345678")
    await owner.create_workspace()
    g = await golden_lot(owner)
    doc = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "en"})
    pdf = await download(owner, doc)
    d = (await owner.post(f"/api/documents/{doc['id']}/delivery-drafts", {"destination_phone": "+919812300001"})).json()
    assert (await owner.confirm(d)).status_code == 200
    superuser_sql("INSERT INTO whatsapp_contact (wa_id, last_inbound_at) VALUES ('919812300001', now())")
    out_id = superuser_sql("SELECT id FROM whatsapp_outbound")[0][0]
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "media-1"})
        return httpx.Response(200, json={"messages": [{"id": "wamid.doc1"}]})

    state = await send_outbound(configured.state.engine, out_id, settings, transport=httpx.MockTransport(handler))
    assert state == "sent"
    media, message = seen
    assert media.url.path.endswith("/123456/media") and pdf in media.content
    body = json.loads(message.content)
    assert body["type"] == "document" and body["to"] == "919812300001"
    assert body["document"]["id"] == "media-1"
    assert body["document"]["filename"] == f"{doc['serial']}-r1-en.pdf"
    assert "₹10,227.00" in body["document"]["caption"]
    assert superuser_sql("SELECT state, provider_message_id FROM whatsapp_outbound") == [("sent", "wamid.doc1")]
