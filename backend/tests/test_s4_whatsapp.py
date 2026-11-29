"""S4-02..S4-05, S4-13, C-06, R-01, R-02, R-06, I-01, I-09: WhatsApp webhook, linking, routing and outbound.

All Meta traffic here is synthetic (signed fixtures and httpx.MockTransport). Live Meta checks are in
test_s4_whatsapp_live.py and skip without credentials.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.channels import whatsapp as wa
from app.channels.outbox import send_outbound
from app.channels.service import process_delivery
from app.worker import Worker
from tests.conftest import ApiClient, superuser_sql
from tests.test_s4_dayclose import add_staff

SECRET = "test-app-secret"
PNID = "PN-TEST-1"
WA_OWNER = "919812345678"


@pytest.fixture
def wa_app(app_factory: Any) -> Any:
    return app_factory(
        whatsapp_app_secret=SecretStr(SECRET),
        whatsapp_phone_number_id=PNID,
        whatsapp_verify_token=SecretStr("verify-me"),
        whatsapp_waba_id="WABA-1",
    )


@pytest.fixture
async def wa_owner(wa_app: Any, client_factory: Any) -> ApiClient:
    c = client_factory(wa_app)
    await c.login("+919812345678")
    await c.create_workspace()
    return c


def envelope(messages: list[dict] | None = None, statuses: list[dict] | None = None, pnid: str = PNID) -> dict:
    value: dict[str, Any] = {"messaging_product": "whatsapp", "metadata": {"phone_number_id": pnid}}
    if messages:
        value["messages"] = messages
    if statuses:
        value["statuses"] = statuses
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "WABA-1", "changes": [{"field": "messages", "value": value}]}],
    }


def text_msg(body: str, wa_id: str = WA_OWNER, mid: str | None = None) -> dict:
    return {
        "from": wa_id,
        "id": mid or f"wamid.{uuid.uuid4().hex}",
        "timestamp": "1764400000",
        "type": "text",
        "text": {"body": body},
    }


def button_msg(button_id: str, wa_id: str = WA_OWNER, mid: str | None = None) -> dict:
    return {
        "from": wa_id,
        "id": mid or f"wamid.{uuid.uuid4().hex}",
        "timestamp": "1764400000",
        "type": "interactive",
        "interactive": {"type": "button_reply", "button_reply": {"id": button_id, "title": "Confirm"}},
    }


async def post_hook(client: ApiClient, body: dict | bytes, *, secret: str = SECRET, tamper: bool = False) -> Any:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    sig = wa.sign(raw, secret)
    sent = raw.replace(b"wamid", b"wamiX") if tamper else raw
    return await client.http.post(
        "/webhooks/whatsapp", content=sent, headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"}
    )


async def deliver(client: ApiClient, wa_app: Any, body: dict) -> None:
    r = await post_hook(client, body)
    assert r.status_code == 200, r.text
    await Worker(wa_app.state.engine, wa_app.state.settings, worker_id="wa").drain()


async def link(client: ApiClient, wa_app: Any, wa_id: str = WA_OWNER) -> None:
    r = await client.post("/api/link-challenges", {}, ws=False)
    assert r.status_code == 201, r.text
    await deliver(client, wa_app, envelope([text_msg(r.json()["code"], wa_id)]))
    assert (
        superuser_sql(
            "SELECT count(*) FROM channel_identity WHERE provider = 'whatsapp' AND provider_contact_id = %s", (wa_id,)
        )[0][0]
        == 1
    )


def replies(wa_id: str = WA_OWNER) -> list[str]:
    rows = superuser_sql("SELECT body FROM whatsapp_outbound WHERE to_wa_id = %s ORDER BY created_at", (wa_id,))
    return [r[0].get("text", "") for r in rows]


async def test_verify_challenge(wa_app: Any, client_factory: Any, client: ApiClient) -> None:
    c = client_factory(wa_app)
    q = {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "12345"}
    r = await c.http.get("/webhooks/whatsapp", params=q)
    assert r.status_code == 200 and r.text == "12345"
    r = await c.http.get("/webhooks/whatsapp", params={**q, "hub.verify_token": "nope"})
    assert r.status_code == 403
    r = await client.http.get("/webhooks/whatsapp", params=q)  # default app: channel not configured
    assert r.status_code == 404


async def test_signature_and_bounds(wa_app: Any, client_factory: Any, client: ApiClient) -> None:
    c = client_factory(wa_app)
    body = envelope([text_msg("hello")])
    assert (await post_hook(c, body, secret="wrong")).status_code == 401
    assert (await post_hook(c, body, tamper=True)).status_code == 401
    r = await c.http.post("/webhooks/whatsapp", content=json.dumps(body).encode())
    assert r.status_code == 401
    assert superuser_sql("SELECT count(*) FROM whatsapp_webhook_delivery")[0][0] == 0
    assert (await post_hook(c, envelope([text_msg("x")], pnid="OTHER"))).status_code == 400
    big = json.dumps({**body, "pad": "x" * 300_000}).encode()
    assert (await post_hook(c, big)).status_code == 413
    assert superuser_sql("SELECT count(*) FROM whatsapp_webhook_delivery")[0][0] == 0
    # Valid: durable delivery row and job exist before the 200.
    r = await post_hook(c, body)
    assert r.status_code == 200
    assert superuser_sql("SELECT count(*) FROM whatsapp_webhook_delivery")[0][0] == 1
    assert superuser_sql("SELECT count(*) FROM job WHERE kind = 'whatsapp_webhook'")[0][0] == 1
    # Duplicate delivery of the same body is acknowledged without a second job.
    assert (await post_hook(c, body)).status_code == 200
    assert superuser_sql("SELECT count(*) FROM job WHERE kind = 'whatsapp_webhook'")[0][0] == 1
    # Channel disabled cleanly without credentials.
    r = await client.http.post("/webhooks/whatsapp", content=b"{}", headers={"X-Hub-Signature-256": "sha256=00"})
    assert r.status_code == 503


async def test_unknown_sender_gets_onboarding_only(wa_app: Any, wa_owner: ApiClient, farmer_wa: Any = None) -> None:
    await deliver(wa_owner, wa_app, envelope([text_msg("Ramesh ka balance batao", "919800000009")]))
    state = superuser_sql("SELECT state, workspace_id, user_id FROM whatsapp_inbound")[0]
    assert state == ("onboarding", None, None)
    texts = replies("919800000009")
    assert len(texts) == 1 and "not linked" in texts[0]
    # Without credentials the reply is recorded as disabled, not failed or sent.
    assert superuser_sql("SELECT state FROM whatsapp_outbound")[0][0] == "disabled"


async def test_duplicate_message_one_processing_chain(wa_app: Any, wa_owner: ApiClient) -> None:
    msg = text_msg("hello", "919800000010", mid="wamid.DUP1")
    await deliver(wa_owner, wa_app, envelope([msg]))
    # Same message id in a different delivery body (Meta redelivery with extra status).
    await deliver(wa_owner, wa_app, envelope([msg], statuses=[{"id": "wamid.out", "status": "sent"}]))
    assert superuser_sql("SELECT count(*) FROM whatsapp_inbound")[0][0] == 1
    assert superuser_sql("SELECT count(*) FROM whatsapp_outbound")[0][0] == 1


async def test_link_challenge_single_use_and_expiry(wa_app: Any, wa_owner: ApiClient, client_factory: Any) -> None:
    r = await wa_owner.post("/api/link-challenges", {}, ws=False)
    code = r.json()["code"]
    assert code.startswith("LINK ") and r.json()["challenge_id"]
    await deliver(wa_owner, wa_app, envelope([text_msg(code, WA_OWNER)]))
    assert replies()[-1] == "WhatsApp linked to your TradeScribe account."
    # Reuse from another number fails and links nothing.
    await deliver(wa_owner, wa_app, envelope([text_msg(code, "919800000011")]))
    assert "not valid" in replies("919800000011")[-1]
    assert superuser_sql("SELECT count(*) FROM channel_identity WHERE provider = 'whatsapp'")[0][0] == 1
    # Expired code fails.
    r = await wa_owner.post("/api/link-challenges", {}, ws=False)
    superuser_sql(
        "UPDATE link_challenge SET expires_at = now() - interval '1 second' WHERE id = %s", (r.json()["challenge_id"],)
    )
    await deliver(wa_owner, wa_app, envelope([text_msg(r.json()["code"], "919800000012")]))
    assert "not valid" in replies("919800000012")[-1]
    plain = client_factory()
    await plain.login("+919812340777")
    r = await plain.post("/api/link-challenges", {}, ws=False)
    assert r.status_code == 503 and r.json()["error"]["code"] == "whatsapp_not_configured"
    ids = (await wa_owner.get("/api/channel-identities", ws=False)).json()["items"]
    assert {i["channel"] for i in ids} == {"phone", "whatsapp"}


async def test_linked_sender_routes_to_shared_intake(wa_app: Any, wa_owner: ApiClient) -> None:
    await link(wa_owner, wa_app)
    await deliver(wa_owner, wa_app, envelope([text_msg("Ramesh 40 crate tamatar", mid="wamid.TXT1")]))
    row = superuser_sql(
        "SELECT state, workspace_id::text, result FROM whatsapp_inbound WHERE provider_message_id = 'wamid.TXT1'"
    )[0]
    assert row[0] == "routed" and row[1] == wa_owner.ws, row
    src = superuser_sql("SELECT channel, provider_message_id, workspace_id::text FROM source_message")
    assert src == [("whatsapp", "wamid.TXT1", wa_owner.ws)]
    assert row[2]["source_id"] and row[2]["job_id"]
    assert superuser_sql("SELECT count(*) FROM job WHERE kind = 'whatsapp_followup'")[0][0] == 1
    # Without speech/model credentials the shared pipeline reports a failure; the sender is told, nothing posts.
    stage = superuser_sql("SELECT stage FROM source_message")[0][0]
    if stage in ("failed", "rejected", "clarification", "drafted"):
        assert superuser_sql("SELECT state FROM job WHERE kind = 'whatsapp_followup'")[0][0] == "done"
        assert len(replies()) >= 2
    assert superuser_sql("SELECT count(*) FROM journal")[0][0] == 0
    # The owner's day close sees the shared-intake source (via the slice-2 helper) and blocks until it is handled.
    src_id, stage = superuser_sql("SELECT id::text, stage FROM source_message")[0]
    r = await wa_owner.post("/api/day-close/drafts", {})
    p = r.json()["preview"]
    listed = {x["id"]: x for x in p["failed_sources"] + p["pending_sources"]}
    assert src_id in listed and listed[src_id]["source_type"] == "source_message"
    if stage in ("failed", "rejected"):
        assert "failed_sources" in p["missing_fields"]
        r = await wa_owner.patch(
            f"/api/drafts/{r.json()['id']}",
            {"expected_revision": 1, "patch": {"exclusions": [{"source_id": src_id, "reason": "model offline"}]}},
        )
        assert "failed_sources" not in r.json()["preview"]["missing_fields"]


async def test_audio_downloaded_and_ingested(wa_app: Any, wa_owner: ApiClient, monkeypatch: Any) -> None:
    from app.channels import media

    await link(wa_owner, wa_app)
    ogg = b"OggS" + b"\x00" * 2000
    calls: list[str] = []

    async def fake_download(settings: Any, media_id: str, transport: Any = None) -> bytes:
        calls.append(media_id)
        return ogg

    monkeypatch.setattr(media, "download_media", fake_download)
    audio = {
        "from": WA_OWNER,
        "id": "wamid.AUD1",
        "timestamp": "1764400000",
        "type": "audio",
        "audio": {"id": "MEDIA123", "mime_type": "audio/ogg; codecs=opus"},
    }
    await deliver(wa_owner, wa_app, envelope([audio]))
    assert calls == ["MEDIA123"]
    assert (
        superuser_sql("SELECT state FROM whatsapp_inbound WHERE provider_message_id = 'wamid.AUD1'")[0][0] == "routed"
    )
    assert superuser_sql("SELECT kind, channel FROM source_message")[0] == ("audio", "whatsapp")


async def test_media_download_bounded(wa_app: Any) -> None:
    from app.channels.media import MediaError, download_media

    settings = wa_app.state.settings.model_copy(update={"whatsapp_access_token": SecretStr("tok")})
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        assert request.headers["authorization"] == "Bearer tok"
        if request.url.path.endswith("/MEDIA1"):
            return httpx.Response(200, json={"url": "https://lookaside.example/m1", "file_size": 5})
        if request.url.path.endswith("/MEDIABIG"):
            return httpx.Response(200, json={"url": "https://lookaside.example/big", "file_size": 99_000_000})
        if request.url.host == "lookaside.example":
            return httpx.Response(200, content=b"hello")
        return httpx.Response(404)

    t = httpx.MockTransport(handler)
    assert await download_media(settings, "MEDIA1", t) == b"hello"
    assert seen[0].endswith(f"/{settings.whatsapp_graph_version}/MEDIA1")
    with pytest.raises(MediaError):
        await download_media(settings, "MEDIABIG", t)
    with pytest.raises(MediaError):
        await download_media(settings, "../etc", t)
    with pytest.raises(MediaError):
        await download_media(wa_app.state.settings, "MEDIA1", t)  # no token: disabled cleanly


async def test_multiple_memberships_require_explicit_selection(
    wa_app: Any, wa_owner: ApiClient, client_factory: Any
) -> None:
    first_ws = wa_owner.ws
    other = client_factory(wa_app)
    await other.login("+919812349999")
    await other.create_workspace("Verma Traders")
    r = await other.post("/api/invites", {"phone": "+919812345678", "role_preset": "sales"})
    assert (await wa_owner.post(f"/api/invites/{r.json()['token']}/accept", ws=False)).status_code == 200
    await link(wa_owner, wa_app)
    await deliver(wa_owner, wa_app, envelope([text_msg("aaj ka hisaab")]))
    row = superuser_sql("SELECT state FROM whatsapp_inbound ORDER BY created_at DESC LIMIT 1")[0]
    assert row[0] == "awaiting_selection"
    assert "Which business" in replies()[-1]
    names = sorted(["Sharma Traders", "Verma Traders"])
    choice = names.index("Verma Traders") + 1
    await deliver(wa_owner, wa_app, envelope([text_msg(str(choice))]))
    selected = superuser_sql("SELECT active_workspace_id::text FROM whatsapp_contact WHERE wa_id = %s", (WA_OWNER,))[0][
        0
    ]
    assert selected == other.ws and selected != first_ws


async def test_button_confirm_uses_same_fields_and_rejects_stale_revision(wa_app: Any, wa_owner: ApiClient) -> None:
    await link(wa_owner, wa_app)
    farmer = await wa_owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    d1 = (await wa_owner.lot_draft(farmer["id"])).json()
    r = await wa_owner.patch(f"/api/drafts/{d1['id']}", {"expected_revision": 1, "patch": {"quantity": "35"}})
    d2 = r.json()
    assert d2["revision"] == 2
    stale = wa.confirm_button_id(d1["id"], 1, d1["preview_hash"])
    await deliver(wa_owner, wa_app, envelope([button_msg(stale)]))
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'lot_intake'")[0][0] == 0
    assert "changed" in replies()[-1].lower()
    # Web observes revision 2 and WhatsApp confirms it; a duplicate webhook of the tap has one effect.
    assert (await wa_owner.get(f"/api/drafts/{d1['id']}")).json()["revision"] == 2
    tap = button_msg(wa.confirm_button_id(d2["id"], 2, d2["preview_hash"]), mid="wamid.TAP2")
    await deliver(wa_owner, wa_app, envelope([tap]))
    await deliver(wa_owner, wa_app, envelope([tap], statuses=[{"id": "x", "status": "sent"}]))
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'lot_intake'")[0][0] == 1
    assert replies()[-1].startswith("Saved R-")
    web = (await wa_owner.get(f"/api/drafts/{d1['id']}")).json()
    assert web["status"] == "committed" and web["receipt"]["short_ref"] in replies()[-1]


async def test_web_and_whatsapp_race_one_effect(wa_app: Any, wa_owner: ApiClient) -> None:
    await link(wa_owner, wa_app)
    farmer = await wa_owner.create_party("Suresh", ["farmer"], locality="Kheri")
    d = (await wa_owner.lot_draft(farmer["id"])).json()
    body = json.dumps(envelope([button_msg(wa.confirm_button_id(d["id"], 1, d["preview_hash"]))])).encode()
    r = await post_hook(wa_owner, body)
    assert r.status_code == 200
    delivery_id = superuser_sql("SELECT id FROM whatsapp_webhook_delivery")[0][0]
    web, _ = await asyncio.gather(
        wa_owner.confirm(d), process_delivery(wa_app.state.engine, delivery_id, wa_app.state.settings)
    )
    assert web.status_code == 200
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'lot_intake'")[0][0] == 1
    assert superuser_sql("SELECT count(*) FROM confirmation_receipt WHERE kind = 'lot_intake'")[0][0] == 1


async def test_revoked_member_button_rejected(wa_app: Any, wa_owner: ApiClient, client_factory: Any) -> None:
    staff = await add_staff(wa_owner, client_factory, "+919812340050", "sales")
    await link(staff, wa_app, "919812340050")
    farmer = await wa_owner.create_party("Mahesh", ["farmer"], locality="Rai")
    d = (await staff.lot_draft(farmer["id"])).json()
    members = (await wa_owner.get(f"/api/workspaces/{wa_owner.ws}/memberships")).json()["items"]
    mid = next(m["membership_id"] for m in members if m["role_preset"] == "sales")
    assert (await wa_owner.patch(f"/api/memberships/{mid}", {"status": "revoked"})).status_code == 200
    await deliver(
        wa_owner, wa_app, envelope([button_msg(wa.confirm_button_id(d["id"], 1, d["preview_hash"]), "919812340050")])
    )
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'lot_intake'")[0][0] == 0


# ---------- outbound ----------


async def _queue(wa_app: Any, wa_id: str = WA_OWNER, *, recent: bool = True) -> uuid.UUID:
    out_id = uuid.uuid4()
    superuser_sql(
        "INSERT INTO whatsapp_contact (wa_id, last_inbound_at) VALUES (%s, now() - %s) "
        "ON CONFLICT (wa_id) DO UPDATE SET last_inbound_at = excluded.last_inbound_at",
        (wa_id, timedelta(minutes=5) if recent else timedelta(days=2)),
    )
    superuser_sql(
        "INSERT INTO whatsapp_outbound (id, logical_key, to_wa_id, message_type, body) "
        "VALUES (%s, %s, %s, 'text', '{\"text\": \"hi\"}')",
        (out_id, f"t:{out_id}", wa_id),
    )
    return out_id


def _out(out_id: uuid.UUID) -> tuple:
    return superuser_sql("SELECT state, provider_message_id, attempts FROM whatsapp_outbound WHERE id = %s", (out_id,))[
        0
    ]


async def test_outbound_success_status_and_uncertainty(wa_app: Any, app_factory: Any, wa_owner: ApiClient) -> None:
    settings = wa_app.state.settings.model_copy(update={"whatsapp_access_token": SecretStr("tok")})
    calls: list[httpx.Request] = []

    def ok(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.OUT1"}]})

    out1 = await _queue(wa_app)
    assert await send_outbound(wa_app.state.engine, out1, settings, httpx.MockTransport(ok)) == "sent"
    assert _out(out1)[:2] == ("sent", "wamid.OUT1")
    assert calls[0].url.path == f"/{settings.whatsapp_graph_version}/{PNID}/messages"
    assert calls[0].headers["authorization"] == "Bearer tok"
    assert json.loads(calls[0].content)["text"]["body"] == "hi"
    # Status callbacks reconcile by provider id and never regress.
    await deliver(wa_owner, wa_app, envelope(statuses=[{"id": "wamid.OUT1", "status": "delivered"}]))
    await deliver(wa_owner, wa_app, envelope(statuses=[{"id": "wamid.OUT1", "status": "sent", "timestamp": "2"}]))
    assert _out(out1)[0] == "delivered"

    def timeout(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ReadTimeout("read timed out", request=request)

    out2 = await _queue(wa_app)
    n = len(calls)
    assert await send_outbound(wa_app.state.engine, out2, settings, httpx.MockTransport(timeout)) == "uncertain"
    assert await send_outbound(wa_app.state.engine, out2, settings, httpx.MockTransport(ok)) == "uncertain"
    assert len(calls) == n + 1, "uncertain sends are never blindly retried"
    # A crash after marking 'sending' is treated as uncertain, not resent.
    out3 = await _queue(wa_app)
    superuser_sql("UPDATE whatsapp_outbound SET state = 'sending' WHERE id = %s", (out3,))
    assert await send_outbound(wa_app.state.engine, out3, settings, httpx.MockTransport(ok)) == "uncertain"
    assert len(calls) == n + 1
    # Delivery state never touches accounting.
    assert superuser_sql("SELECT count(*) FROM journal")[0][0] == 0


async def test_outbound_window_disabled_and_failure(wa_app: Any) -> None:
    settings = wa_app.state.settings.model_copy(update={"whatsapp_access_token": SecretStr("tok")})
    out = await _queue(wa_app, "919800000020", recent=False)
    assert (
        await send_outbound(wa_app.state.engine, out, settings, httpx.MockTransport(lambda r: httpx.Response(200)))
        == "blocked_window"
    )
    out = await _queue(wa_app, "919800000021")
    assert await send_outbound(wa_app.state.engine, out, wa_app.state.settings) == "disabled"
    # With an approved template configured, an outside-window message goes out as that template.
    tmpl = settings.model_copy(update={"whatsapp_template_name": "ts_update", "whatsapp_template_language": "hi"})
    sent: list[dict] = []

    def ok(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"messages": [{"id": "wamid.T1"}]})

    out = await _queue(wa_app, "919800000023", recent=False)
    assert await send_outbound(wa_app.state.engine, out, tmpl, httpx.MockTransport(ok)) == "sent"
    assert sent[0]["type"] == "template" and sent[0]["template"]["name"] == "ts_update"
    assert sent[0]["template"]["components"][0]["parameters"][0]["text"] == "hi"
    out = await _queue(wa_app, "919800000022")
    bad = httpx.MockTransport(lambda r: httpx.Response(400, json={"error": {"code": 131026}}))
    assert await send_outbound(wa_app.state.engine, out, settings, bad) == "failed"


async def test_followup_answered_and_per_draft_cards(wa_app: Any, wa_owner: ApiClient, monkeypatch: Any) -> None:
    """Terminal 'answered' sends the server reply; drafted sends one card per still-open draft (synthetic status)."""
    from app.channels import service
    from app.voice import queries

    await link(wa_owner, wa_app)
    farmer = await wa_owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    open_draft = (await wa_owner.lot_draft(farmer["id"])).json()
    done_draft = (await wa_owner.lot_draft(farmer["id"], quantity="5")).json()
    assert (await wa_owner.confirm(done_draft)).status_code == 200
    me = (await wa_owner.get("/api/auth/me", ws=False)).json()
    statuses: list[dict] = []

    async def fake_status(engine: Any, actor: Any, ws: Any, job_id: Any) -> dict:
        return statuses[-1]

    monkeypatch.setattr(queries, "job_status", fake_status)
    payload = {
        "user_id": me["user"]["id"],
        "workspace_id": wa_owner.ws,
        "wa_id": WA_OWNER,
        "job_id": str(uuid.uuid4()),
        "provider_message_id": "wamid.FU1",
    }
    statuses.append({"stage": "interpreted"})
    with pytest.raises(service.FollowupPending):
        await service.followup(wa_app.state.engine, payload)
    statuses.append({"stage": "answered", "reply": "Ramesh (F-101) is owed ₹0.00.", "drafts": []})
    assert await service.followup(wa_app.state.engine, payload) == "answered"
    assert replies()[-1] == "Ramesh (F-101) is owed ₹0.00."
    statuses.append(
        {
            "stage": "drafted",
            "reply": "Draft ready (not saved yet).",
            "drafts": [{"id": open_draft["id"]}, {"id": done_draft["id"]}],
        }
    )
    payload["provider_message_id"] = "wamid.FU2"
    assert await service.followup(wa_app.state.engine, payload) == "drafted"
    cards = superuser_sql("SELECT logical_key FROM whatsapp_outbound WHERE logical_key LIKE 'preview:%%'")
    assert cards == [(f"preview:{open_draft['id']}:1",)]
    assert "Draft ready (not saved yet)." in replies()
