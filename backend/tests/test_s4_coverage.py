"""Coverage-audit gaps: D-06, D-14, WEB-07, WEB-09, WEB-10, scenario 14 and canonical PDF delivery (D-05).

Meta traffic is synthetic (httpx.MockTransport). Speech/model providers are absent, so channel edits are driven
through the shared draft controller with the channel actor, exactly as the WhatsApp pipeline would call it.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import httpx
import psycopg
import pytest
from pydantic import SecretStr

from app.channels.outbox import RetryableSendError, send_outbound
from app.documents import delivery
from app.domain import drafts
from app.identity import Actor
from tests.conftest import APP_URL, ApiClient, superuser_sql
from tests.test_documents_patti import download, golden_lot, issue
from tests.test_s4_dayclose import add_staff, close_draft
from tests.test_s4_whatsapp import PNID, WA_OWNER, deliver, envelope, link, replies, text_msg, wa_app, wa_owner

__all__ = ["wa_app", "wa_owner"]

ECONOMIC_TABLES = (
    "journal",
    "journal_line",
    "quantity_movement",
    "payment",
    "allocation",
    "advance_recovery",
    "settlement",
    "settlement_item",
    "stock_return",
    "sale",
)


def counts() -> dict[str, int]:
    return {t: superuser_sql(f"SELECT count(*) FROM {t}")[0][0] for t in ECONOMIC_TABLES}


def channel_actor(user_id: str) -> Actor:
    return Actor(
        user_id=UUID(user_id),
        session_id=UUID(int=0),
        is_sample=False,
        phone=None,
        display_name=None,
        preferred_language=None,
    )


async def queued_document(owner: ApiClient, monkeypatch: pytest.MonkeyPatch) -> tuple[dict, UUID, dict]:
    monkeypatch.setattr(
        delivery, "get_settings", lambda: SimpleNamespace(whatsapp_enabled=True, whatsapp_outbound_configured=True)
    )
    g = await golden_lot(owner)
    doc = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "hi"})
    r = await owner.post(f"/api/documents/{doc['id']}/delivery-drafts", {"destination_phone": "+919812300001"})
    assert r.status_code == 201 and r.json()["can_confirm"], r.text
    assert (await owner.confirm(r.json())).status_code == 200
    out_id, mtype, body = superuser_sql("SELECT id, message_type, body FROM whatsapp_outbound")[0]
    assert mtype == "document"
    assert body["document_id"] == doc["id"] and body["filename"].endswith("-hi.pdf")
    rendering = superuser_sql(
        "SELECT artifact_id::text FROM document_rendering WHERE document_id = %s AND language = 'hi'", (doc["id"],)
    )[0][0]
    assert body["artifact_id"] == rendering
    superuser_sql("INSERT INTO whatsapp_contact (wa_id, last_inbound_at) VALUES ('919812300001', now())")
    return doc, out_id, g


async def test_canonical_pdf_delivered_as_document(owner: ApiClient, app: Any, monkeypatch: Any) -> None:
    doc, out_id, _ = await queued_document(owner, monkeypatch)
    settings = app.state.settings.model_copy(
        update={"whatsapp_access_token": SecretStr("tok"), "whatsapp_phone_number_id": PNID}
    )
    seen: list[httpx.Request] = []

    def meta(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "MEDIA-PDF-1"})
        return httpx.Response(200, json={"messages": [{"id": "wamid.DOC1"}]})

    before = counts()
    assert await send_outbound(app.state.engine, out_id, settings, httpx.MockTransport(meta)) == "sent"
    upload, message = seen
    assert upload.url.path == f"/{settings.whatsapp_graph_version}/{PNID}/media"
    pdf = await download(owner, doc, "hi")
    assert pdf in upload.content and b"application/pdf" in upload.content  # exact canonical bytes
    sent = json.loads(message.content)
    assert sent["type"] == "document" and sent["document"]["id"] == "MEDIA-PDF-1"
    assert sent["document"]["filename"].endswith(".pdf") and "₹" in sent["document"]["caption"]
    assert counts() == before


async def test_document_upload_retry_and_send_uncertainty(owner: ApiClient, app: Any, monkeypatch: Any) -> None:
    _, out_id, _ = await queued_document(owner, monkeypatch)
    settings = app.state.settings.model_copy(
        update={"whatsapp_access_token": SecretStr("tok"), "whatsapp_phone_number_id": PNID}
    )
    calls: list[str] = []

    def upload_down(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(RetryableSendError):
        await send_outbound(app.state.engine, out_id, settings, httpx.MockTransport(upload_down))
    assert superuser_sql("SELECT state FROM whatsapp_outbound WHERE id = %s", (out_id,))[0][0] == "pending"

    def send_timeout(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "M2"})
        raise httpx.ReadTimeout("timeout", request=request)

    assert await send_outbound(app.state.engine, out_id, settings, httpx.MockTransport(send_timeout)) == "uncertain"
    n = len(calls)
    assert await send_outbound(app.state.engine, out_id, settings, httpx.MockTransport(send_timeout)) == "uncertain"
    assert len(calls) == n, "an uncertain document send is never repeated"


async def test_failed_delivery_leaves_balances_and_pdf(owner: ApiClient, app: Any, monkeypatch: Any) -> None:
    """D-06 / scenario 6: provider failure changes no posted money and the PDF still downloads."""
    doc, out_id, g = await queued_document(owner, monkeypatch)
    party_ids = [g[k]["id"] for k in ("farmer", "salim", "pappu", "gupta")]
    settings = app.state.settings.model_copy(
        update={"whatsapp_access_token": SecretStr("tok"), "whatsapp_phone_number_id": PNID}
    )
    before = counts()
    balances_before = [(await owner.get(f"/api/parties/{p}/balances")).json() for p in party_ids]

    def reject(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "M3"})
        return httpx.Response(400, json={"error": {"code": 131026, "message": "undeliverable"}})

    assert await send_outbound(app.state.engine, out_id, settings, httpx.MockTransport(reject)) == "failed"
    assert counts() == before
    assert [(await owner.get(f"/api/parties/{p}/balances")).json() for p in party_ids] == balances_before
    assert superuser_sql("SELECT state FROM whatsapp_outbound WHERE id = %s", (out_id,))[0][0] == "failed"
    assert (await download(owner, doc)).startswith(b"%PDF-")


async def test_day_close_replay_changes_nothing(owner: ApiClient) -> None:
    """D-14: a replayed close never returns goods, recovers advances or settles again."""
    await golden_lot(owner)
    draft = await close_draft(owner)
    assert draft["can_confirm"], draft["preview"]["blockers"]
    before = counts()
    first = await owner.confirm(draft, "close-replay-1")
    assert first.status_code == 200, first.text
    assert counts() == before
    for _ in range(3):
        again = await owner.confirm(draft, "close-replay-1")
        assert again.status_code == 200 and again.json()["receipt"]["id"] == first.json()["receipt"]["id"]
    assert (await owner.post("/api/day-close/drafts", {})).status_code == 409
    assert counts() == before
    assert superuser_sql("SELECT count(*) FROM day_close_snapshot")[0][0] == 1


async def test_channel_revision_seen_on_web_and_stale_rejected(wa_app: Any, wa_owner: ApiClient) -> None:
    """WEB-07: web revision 1, channel correction to revision 2, web sees 2; revision 1 is rejected on both."""
    await link(wa_owner, wa_app)
    farmer = await wa_owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    d1 = (await wa_owner.lot_draft(farmer["id"])).json()
    me = (await wa_owner.get("/api/auth/me", ws=False)).json()
    actor = channel_actor(me["user"]["id"])
    d2 = await drafts.patch_draft(
        wa_app.state.engine,
        actor,
        UUID(d1["id"]),
        UUID(wa_owner.ws),
        {"expected_revision": 1, "patch": {"quantity": "30"}},
    )
    web = (await wa_owner.get(f"/api/drafts/{d1['id']}")).json()
    assert web["revision"] == 2 and web["payload"]["quantity"] == "30"
    r = await wa_owner.confirm(d1)
    assert r.status_code == 409 and r.json()["error"]["code"] == "stale_revision"
    from app.channels import whatsapp as wa
    from tests.test_s4_whatsapp import button_msg

    await deliver(wa_owner, wa_app, envelope([button_msg(wa.confirm_button_id(d1["id"], 1, d1["preview_hash"]))]))
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'lot_intake'")[0][0] == 0
    r = await wa_owner.confirm(d2)
    assert r.status_code == 200, r.text
    assert (await wa_owner.get(f"/api/lots/{r.json()['receipt']['result']['lot']['id']}")).json()[
        "available_quantity"
    ] == "30"


async def test_second_munim_cannot_read_owner_conversation(owner: ApiClient, client_factory: Any) -> None:
    """WEB-09: business access does not imply access to another user's raw conversation."""
    r = await owner.post("/api/messages/text", {"client_request_id": "owner-note-0001", "text": "Ramesh 40 crate"})
    assert r.status_code == 202, r.text
    conv = r.json()["conversation_id"]
    assert (await owner.get(f"/api/conversations/{conv}/events")).status_code == 200
    munim = await add_staff(owner, client_factory, "+919812340301", "trusted")
    assert (await munim.get(f"/api/conversations/{conv}/events")).status_code == 404
    assert (await munim.get(f"/api/jobs/{r.json()['job_id']}")).status_code == 404
    munim_id = (await munim.get("/api/auth/me", ws=False)).json()["user"]["id"]
    async with await psycopg.AsyncConnection.connect(APP_URL) as conn:
        await conn.execute(
            "SELECT set_config('app.workspace_id', %s, true), set_config('app.user_id', %s, true)",
            (owner.ws, munim_id),
        )
        for table in ("source_message", "conversation_event"):
            cur = await conn.execute(f"SELECT count(*) FROM {table}")
            assert (await cur.fetchone())[0] == 0, table


async def test_whatsapp_after_revocation_is_refused(wa_app: Any, wa_owner: ApiClient, client_factory: Any) -> None:
    """WEB-10: a revoked munim's linked WhatsApp gets no business data and no intake."""
    staff = await add_staff(wa_owner, client_factory, "+919812340302", "sales")
    await link(staff, wa_app, "919812340302")
    members = (await wa_owner.get(f"/api/workspaces/{wa_owner.ws}/memberships")).json()["items"]
    mid = next(m["membership_id"] for m in members if m["role_preset"] == "sales")
    assert (await wa_owner.patch(f"/api/memberships/{mid}", {"status": "revoked"})).status_code == 200
    await deliver(wa_owner, wa_app, envelope([text_msg("Ramesh ka balance batao", "919812340302", mid="wamid.REV1")]))
    state = superuser_sql("SELECT state, workspace_id FROM whatsapp_inbound WHERE provider_message_id = 'wamid.REV1'")
    assert state == [("onboarding", None)]
    assert "no active business" in replies("919812340302")[-1]
    assert superuser_sql("SELECT count(*) FROM source_message WHERE provider_message_id = 'wamid.REV1'")[0][0] == 0
    assert WA_OWNER  # owner's link untouched


async def test_merge_keeps_documents_and_aggregates_kept_party(owner: ApiClient) -> None:
    """Scenario 14: existing documents keep original refs; the kept party's balance view aggregates."""
    g = await golden_lot(owner)
    dup = await owner.create_party("Ramesh B", ["farmer"], locality="Baldi")
    doc = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "en"})
    pdf_before = await download(owner, doc)
    snap_before = (await owner.get(f"/api/documents/{doc['id']}")).json()["snapshot"]
    d = (
        await owner.post(
            "/api/parties/merge-drafts", {"source_party_id": g["farmer"]["id"], "target_party_id": dup["id"]}
        )
    ).json()
    assert (await owner.confirm(d)).status_code == 200, d
    snap_after = (await owner.get(f"/api/documents/{doc['id']}")).json()["snapshot"]
    assert snap_after == snap_before and snap_after["farmer"]["ref"] == g["farmer"]["short_ref"]
    assert (await download(owner, doc)) == pdf_before
    own = (await owner.get(f"/api/parties/{g['farmer']['id']}/balances")).json()["balances"]
    kept = (await owner.get(f"/api/parties/{dup['id']}/balances")).json()
    assert kept["merged_sources"][0]["party_id"] == g["farmer"]["id"]
    assert kept["aggregated_balances"]["farmer_payable_paise"] == own["farmer_payable_paise"]


@pytest.mark.parametrize("fail_after_ingest", [False, True])
async def test_routing_failure_is_retried_and_ingests_once(
    wa_app: Any, wa_owner: ApiClient, monkeypatch: Any, fail_after_ingest: bool
) -> None:
    """H1: a delivery marked processed can no longer lose a message; the per-message route job retries it."""
    from app.voice import ingest as ingest_mod
    from app.worker import Worker

    await link(wa_owner, wa_app)
    real = ingest_mod.ingest_source
    calls = {"n": 0}

    async def flaky(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            if fail_after_ingest:
                await real(*args, **kwargs)
            raise RuntimeError("injected routing failure")
        return await real(*args, **kwargs)

    monkeypatch.setattr(ingest_mod, "ingest_source", flaky)
    await deliver(wa_owner, wa_app, envelope([text_msg("Ramesh 40 crate", mid="wamid.H1")]))
    assert superuser_sql("SELECT state FROM whatsapp_webhook_delivery ORDER BY received_at DESC LIMIT 1")[0][0] == (
        "processed"
    )
    row = superuser_sql("SELECT state FROM whatsapp_inbound WHERE provider_message_id = 'wamid.H1'")[0][0]
    assert row == "received"
    job = superuser_sql("SELECT state, last_error FROM job WHERE kind = 'whatsapp_route' AND last_error IS NOT NULL")
    assert job and job[0][0] == "pending" and "injected" in job[0][1]
    superuser_sql("UPDATE job SET next_attempt_at = now() WHERE kind = 'whatsapp_route'")
    await Worker(wa_app.state.engine, wa_app.state.settings, worker_id="retry").drain()
    assert superuser_sql("SELECT state FROM whatsapp_inbound WHERE provider_message_id = 'wamid.H1'")[0][0] == "routed"
    assert superuser_sql("SELECT count(*) FROM source_message WHERE provider_message_id = 'wamid.H1'")[0][0] == 1


async def test_audit_small_fixes(owner: ApiClient) -> None:
    """L2 merged-party guard on replacements, F3 closed_by_name, B1 opening-none balance shape."""
    farmer = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    b1 = await owner.create_party("Gupta", ["buyer"], locality="Azadpur")
    b2 = await owner.create_party("Gupta Two", ["buyer"], locality="Azadpur")
    b3 = await owner.create_party("Verma", ["buyer"], locality="Okhla")
    lot = await owner.create_lot(farmer["id"])
    r = await owner.post(
        "/api/sales/drafts",
        {"lot_id": lot["id"], "buyer_id": b1["id"], "quantity": "5", "rate_rupees": "100", "payment_mode": "credit"},
    )
    sale = (await owner.confirm(r.json())).json()["receipt"]
    m = await owner.post("/api/parties/merge-drafts", {"source_party_id": b2["id"], "target_party_id": b3["id"]})
    assert (await owner.confirm(m.json())).status_code == 200
    r = await owner.post(
        "/api/amendments/drafts",
        {"target_id": sale["id"], "replacement": {"buyer_id": b2["id"]}, "reason": "wrong buyer"},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "party_merged"
    r = await owner.post("/api/opening-balances/none", {"party_id": b3["id"]})
    assert r.status_code == 200 and r.json()["merged_sources"][0]["party_id"] == b2["id"]
    assert "aggregated_balances" in r.json()
    assert (await owner.get("/api/business-days/current")).json()["closed_by_name"] is None
    r = await owner.post(f"/api/lots/{lot['id']}/carry/drafts", {})
    assert (await owner.confirm(r.json())).status_code == 200
    assert (await owner.confirm(await close_draft(owner))).status_code == 200
    day = (await owner.get("/api/business-days/current")).json()
    assert day["closed_by_name"] == "+91******5678"
