"""D39: WHATSAPP_ENABLED=false switches the WhatsApp channel off even when every credential is present."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.channels import whatsapp as wa
from app.channels.outbox import send_outbound
from app.config import Settings
from app.documents import delivery
from tests.conftest import ApiClient, make_settings, superuser_sql
from tests.test_documents_patti import golden_lot, issue

SECRET = "test-app-secret"
PNID = "PN-TEST-1"
CREDS: dict[str, Any] = {
    "whatsapp_app_secret": SecretStr(SECRET),
    "whatsapp_access_token": SecretStr("tok"),
    "whatsapp_phone_number_id": PNID,
    "whatsapp_verify_token": SecretStr("verify-me"),
    "whatsapp_waba_id": "WABA-1",
}


@pytest.fixture
def off_app(app_factory: Any) -> Any:
    return app_factory(whatsapp_enabled=False, **CREDS)


@pytest.fixture
async def off_owner(off_app: Any, client_factory: Any) -> ApiClient:
    c = client_factory(off_app)
    await c.login("+919812345678")
    await c.create_workspace()
    return c


def test_flag_defaults_off_and_gates_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WHATSAPP_ENABLED", raising=False)
    s = Settings(**CREDS)
    assert s.whatsapp_enabled is False
    assert not s.whatsapp_inbound_configured and not s.whatsapp_outbound_configured
    on = s.model_copy(update={"whatsapp_enabled": True})
    assert on.whatsapp_inbound_configured and on.whatsapp_outbound_configured
    monkeypatch.setenv("WHATSAPP_ENABLED", "true")
    assert Settings(**CREDS).whatsapp_outbound_configured


async def test_config_reports_disabled(off_app: Any, app_factory: Any, client_factory: Any) -> None:
    cfg = (await client_factory(off_app).get("/api/config")).json()
    assert cfg["providers"]["whatsapp"] == {"enabled": False, "configured": False}
    on = (await client_factory(app_factory(**CREDS)).get("/api/config")).json()
    assert on["providers"]["whatsapp"] == {"enabled": True, "configured": True}


async def test_webhooks_404_when_disabled(off_app: Any, client_factory: Any) -> None:
    c = client_factory(off_app)
    q = {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "12345"}
    r = await c.http.get("/webhooks/whatsapp", params=q)
    assert r.status_code == 404 and "12345" not in r.text
    body = {
        "object": "whatsapp_business_account",
        "entry": [
            {"id": "WABA-1", "changes": [{"field": "messages", "value": {"metadata": {"phone_number_id": PNID}}}]}
        ],
    }
    raw = json.dumps(body).encode()
    r = await c.http.post(
        "/webhooks/whatsapp",
        content=raw,
        headers={"X-Hub-Signature-256": wa.sign(raw, SECRET), "Content-Type": "application/json"},
    )
    assert r.status_code == 404
    assert superuser_sql("SELECT count(*) FROM whatsapp_webhook_delivery") == [(0,)]
    assert superuser_sql("SELECT count(*) FROM job WHERE kind LIKE 'whatsapp%%'") == [(0,)]


async def test_link_and_identity_routes_404_when_disabled(off_owner: ApiClient) -> None:
    for method, url in (
        ("POST", "/api/link-challenges"),
        ("GET", "/api/channel-identities"),
        ("POST", "/api/channel-identities/whatsapp/unlink"),
    ):
        r = await off_owner.request(method, url, json={} if method == "POST" else None, ws=False)
        assert r.status_code == 404, (url, r.text)
        assert r.json()["error"]["code"] == "whatsapp_disabled"
    assert superuser_sql("SELECT count(*) FROM link_challenge") == [(0,)]


async def test_delivery_blocked_when_disabled(owner: ApiClient, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(delivery, "get_settings", lambda: make_settings(tmp_path, whatsapp_enabled=False, **CREDS))
    g = await golden_lot(owner)
    doc = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "en"})
    r = await owner.post(f"/api/documents/{doc['id']}/delivery-drafts", {"destination_phone": "+919812300001"})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "blocked" and d["can_confirm"] is False
    assert d["preview"]["eligibility"] == {"channel_configured": False, "blocked_reason": "whatsapp_disabled"}
    assert "whatsapp_disabled" in d["preview"]["missing_fields"]
    assert (await owner.confirm(d)).status_code == 409
    assert superuser_sql("SELECT count(*) FROM whatsapp_outbound") == [(0,)]


async def test_worker_never_sends_when_disabled(
    owner: ApiClient, app: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row queued while enabled is never sent once the flag is off, even with valid credentials."""
    monkeypatch.setattr(
        delivery, "get_settings", lambda: SimpleNamespace(whatsapp_enabled=True, whatsapp_outbound_configured=True)
    )
    g = await golden_lot(owner)
    doc = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "en"})
    d = (await owner.post(f"/api/documents/{doc['id']}/delivery-drafts", {"destination_phone": "+919812300001"})).json()
    assert (await owner.confirm(d)).status_code == 200
    out_id = superuser_sql("SELECT id FROM whatsapp_outbound")[0][0]
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.x"}]})

    off = make_settings(tmp_path, whatsapp_enabled=False, **CREDS)
    assert await send_outbound(app.state.engine, out_id, off, httpx.MockTransport(handler)) == "disabled"
    assert calls == []
    state, err, sent = superuser_sql("SELECT state, last_error, sent_at FROM whatsapp_outbound")[0]
    assert state == "disabled" and "WHATSAPP_ENABLED" in err and sent is None


async def test_preferences_hide_whatsapp_when_disabled(
    off_owner: ApiClient, app_factory: Any, client_factory: Any
) -> None:
    prefs = (await off_owner.get("/api/preferences", ws=False)).json()
    assert prefs["whatsapp_available"] is False and prefs["notify_whatsapp"] is False
    r = await off_owner.patch("/api/preferences", {"notify_whatsapp": True}, ws=False)
    assert r.status_code == 200, r.text
    assert r.json()["notify_whatsapp"] is False and r.json()["whatsapp_available"] is False
    assert superuser_sql("SELECT count(*) FROM user_preference WHERE notify_whatsapp") == [(0,)]

    on = client_factory(app_factory(**CREDS))
    await on.login("+919812300077")
    r = await on.patch("/api/preferences", {"notify_whatsapp": True}, ws=False)
    assert r.json()["whatsapp_available"] is True and r.json()["notify_whatsapp"] is True
    # A stored opt-in is kept but reported off while the channel is disabled.
    superuser_sql(
        "INSERT INTO user_preference (user_id, notify_in_app, notify_whatsapp) SELECT id, true, true FROM app_user "
        "ON CONFLICT (user_id) DO UPDATE SET notify_whatsapp = true"
    )
    assert (await off_owner.get("/api/preferences", ws=False)).json()["notify_whatsapp"] is False
