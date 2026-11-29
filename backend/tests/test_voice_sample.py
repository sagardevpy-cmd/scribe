"""Fictional sample inputs: sample workspaces only, labelled as sample, same intake/pipeline path."""

from __future__ import annotations

from typing import Any

import pytest

from app.voice.samples import SAMPLE_UTTERANCES
from tests.conftest import ApiClient, superuser_sql
from tests.voice_fakes import GOLDEN_TEXT


@pytest.fixture(autouse=True)
def _manual_confirm(request: pytest.FixtureRequest) -> None:
    """These tests exercise draft cards; D41 auto-record has its own tests (test_voice_d41.py)."""
    if "app" in request.fixturenames:
        request.getfixturevalue("app").state.settings.voice_auto_record = False


async def sample_client(client_factory: Any) -> ApiClient:
    c = client_factory()
    r = await c.post("/api/sample/session", {}, ws=False)
    assert r.status_code == 200, r.text
    c.ws = r.json()["memberships"][0]["workspace_id"]
    return c


async def test_samples_listed_and_golden_included(client_factory: Any) -> None:
    c = await sample_client(client_factory)
    items = (await c.get("/api/messages/samples", ws=False)).json()["items"]
    assert any(i["text"] == GOLDEN_TEXT for i in items)
    assert all("Fictional" in i["label"] for i in items)


async def test_sample_input_in_sample_workspace(client_factory: Any) -> None:
    c = await sample_client(client_factory)
    body = {"client_request_id": "sample-req-001", "sample_id": "golden_sale"}
    r = await c.post("/api/messages/sample", body)
    assert r.status_code == 202, r.text
    ack = r.json()
    assert set(ack) == {"source_id", "job_id", "conversation_id", "state"} and ack["state"] == "received"
    assert (await c.post("/api/messages/sample", body)).json() == ack
    clash = await c.post("/api/messages/sample", {**body, "sample_id": "cash_sale"})
    assert clash.status_code == 409
    row = superuser_sql(
        "SELECT channel, kind, text_body, actor_is_sample FROM source_message WHERE id = %s", (ack["source_id"],)
    )
    assert row == [("sample", "text", SAMPLE_UTTERANCES["golden_sale"]["text"], True)]
    events = (await c.get(f"/api/conversations/{ack['conversation_id']}/events")).json()["items"]
    assert events[0]["kind"] == "user_text" and events[0]["body"]["sample"] is True
    assert "not a real recording" in events[0]["body"]["label"]


async def test_sample_input_rejected_in_real_workspace(owner: ApiClient) -> None:
    r = await owner.post("/api/messages/sample", {"client_request_id": "sample-req-002", "sample_id": "golden_sale"})
    assert r.status_code == 404
    assert superuser_sql("SELECT count(*) FROM source_message")[0][0] == 0


async def test_sample_validation(client_factory: Any) -> None:
    c = await sample_client(client_factory)
    r = await c.post("/api/messages/sample", {"client_request_id": "sample-req-003", "sample_id": "nope"})
    assert r.status_code == 422 and "sample_id" in r.json()["error"]["details"]["fields"]
    r = await c.post(
        "/api/messages/sample", {"client_request_id": "sample-req-004", "sample_id": "golden_sale", "text": "free text"}
    )
    assert r.status_code == 422 and r.json()["error"]["details"]["fields"]["text"] == "Unknown field."


async def test_sample_rate_limit_setting(app_factory: Any, client_factory: Any) -> None:
    app = app_factory(sample_ip_hourly_limit=1)
    c = client_factory(app)
    assert (await c.post("/api/sample/session", {}, ws=False)).status_code == 200
    assert (await c.post("/api/sample/session", {}, ws=False)).status_code == 429
