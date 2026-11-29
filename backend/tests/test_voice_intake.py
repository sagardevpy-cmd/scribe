"""Voice/text intake: validation, durable acceptance, idempotency and actor/workspace scoping (real PostgreSQL)."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

import pytest

from app.db import scoped_transaction
from tests.conftest import ApiClient, superuser_sql
from tests.voice_fakes import FIXTURES, tone_wav


@pytest.fixture(autouse=True)
def _manual_confirm(request: pytest.FixtureRequest) -> None:
    """These tests exercise draft cards; D41 auto-record has its own tests (test_voice_d41.py)."""
    if "app" in request.fixturenames:
        request.getfixturevalue("app").state.settings.voice_auto_record = False


async def post_audio(
    c: ApiClient,
    data: bytes,
    crid: str,
    *,
    filename: str = "note.webm",
    content_type: str = "audio/webm",
    ws: Any = True,
) -> Any:
    headers = {"X-CSRF-Token": await c.ensure_csrf()}
    workspace = c.ws if ws is True else ws
    if workspace:
        headers["X-Workspace-Id"] = workspace
    return await c.http.post(
        "/api/messages/audio",
        files={"file": (filename, data, content_type)},
        data={"client_request_id": crid},
        headers=headers,
    )


async def test_text_intake_is_durable_and_idempotent(owner: ApiClient) -> None:
    body = {"client_request_id": "req-text-0001", "text": "Ramesh ka tamatar"}
    r = await owner.post("/api/messages/text", body)
    assert r.status_code == 202, r.text
    first = r.json()
    assert first["state"] == "received" and set(first) == {"source_id", "job_id", "conversation_id", "state"}
    again = await owner.post("/api/messages/text", body)
    assert again.status_code == 202 and again.json() == first
    clash = await owner.post("/api/messages/text", {**body, "text": "something else"})
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "idempotency_conflict"
    rows = superuser_sql("SELECT count(*) FROM source_message")
    jobs = superuser_sql("SELECT kind, state, workspace_id::text FROM job WHERE id = %s", (first["job_id"],))
    assert rows[0][0] == 1 and jobs == [("voice_turn", "pending", owner.ws)]
    status = (await owner.get(f"/api/jobs/{first['job_id']}")).json()
    assert status["stage"] == "received" and status["draft_ids"] == [] and status["transcript"] is None
    events = (await owner.get(f"/api/conversations/{first['conversation_id']}/events")).json()
    assert [e["kind"] for e in events["items"]] == ["user_text"]
    assert events["items"][0]["body"]["text"] == "Ramesh ka tamatar"
    later = (
        await owner.get(
            f"/api/conversations/{first['conversation_id']}/events", params={"cursor": events["next_cursor"]}
        )
    ).json()
    assert later["items"] == []
    assert (await owner.get("/api/conversations/current")).json() == {"conversation_id": first["conversation_id"]}


async def test_text_validation(owner: ApiClient) -> None:
    r = await owner.post("/api/messages/text", {"client_request_id": "short", "text": "x"})
    assert r.status_code == 422 and "client_request_id" in r.json()["error"]["details"]["fields"]
    r = await owner.post("/api/messages/text", {"client_request_id": "req-text-0002", "text": "  "})
    assert r.status_code == 422
    r = await owner.post("/api/messages/text", {"client_request_id": "req-text-0003", "text": "x" * 2001})
    assert r.status_code == 422
    r = await owner.post("/api/messages/text", {"client_request_id": "req-text-0004", "text": "x", "workspace_id": "y"})
    assert r.status_code == 422 and r.json()["error"]["details"]["fields"]["workspace_id"] == "Unknown field."
    r = await owner.post(
        "/api/messages/text",
        {"client_request_id": "req-text-0005", "text": "x", "reply_to_draft_id": str(uuid.uuid4())},
    )
    assert r.status_code == 404


async def test_audio_upload_sniffs_bytes_and_stores_original(owner: ApiClient, app: Any) -> None:
    ogg = (FIXTURES / "golden_hi_tts.ogg").read_bytes()
    r = await post_audio(owner, ogg, "req-audio-0001", filename="evil;rm -rf.webm", content_type="audio/webm")
    assert r.status_code == 202, r.text
    first = r.json()
    row = superuser_sql(
        "SELECT a.sha256, a.size_bytes, a.content_type, a.id FROM source_message s "
        "JOIN artifact a ON a.id = s.artifact_id WHERE s.id = %s",
        (first["source_id"],),
    )[0]
    assert row[0] == hashlib.sha256(ogg).hexdigest() and row[1] == len(ogg) and row[2] == "audio/ogg"
    async with scoped_transaction(app.state.engine, workspace_id=uuid.UUID(owner.ws), user_id=None) as conn:
        _, stored = await app.state.artifacts.get(conn, row[3])
    assert stored == ogg
    again = await post_audio(owner, ogg, "req-audio-0001")
    assert again.status_code == 202 and again.json() == first
    assert superuser_sql("SELECT count(*) FROM artifact")[0][0] == 1
    clash = await post_audio(owner, (FIXTURES / "golden_hi_tts.webm").read_bytes(), "req-audio-0001")
    assert clash.status_code == 409


async def test_audio_rejects_oversize_and_unknown_formats(owner: ApiClient) -> None:
    big = b"OggS" + b"\0" * (2 * 1024 * 1024)
    r = await post_audio(owner, big, "req-audio-big1")
    assert r.status_code == 413 and r.json()["error"]["code"] == "audio_too_large"
    r = await post_audio(owner, b"<html>not audio</html>" * 20, "req-audio-html", content_type="audio/ogg")
    assert r.status_code == 415 and r.json()["error"]["code"] == "unsupported_audio"
    r = await post_audio(owner, b"", "req-audio-empty")
    assert r.status_code == 422
    assert superuser_sql("SELECT count(*) FROM source_message")[0][0] == 0
    assert superuser_sql("SELECT count(*) FROM artifact")[0][0] == 0


async def test_long_audio_is_accepted_for_preservation(owner: ApiClient) -> None:
    r = await post_audio(owner, tone_wav(31), "req-audio-long", content_type="audio/wav")
    assert r.status_code == 202


async def test_jobs_and_conversations_are_scoped_to_actor_and_workspace(owner: ApiClient, client_factory: Any) -> None:
    r = await owner.post("/api/messages/text", {"client_request_id": "req-scope-001", "text": "Ramesh"})
    receipt = r.json()
    other = client_factory()
    await other.login("+919800000123")
    await other.create_workspace("Other Traders")
    assert (await other.get(f"/api/jobs/{receipt['job_id']}")).status_code == 404
    assert (await other.get(f"/api/conversations/{receipt['conversation_id']}/events")).status_code == 404
    assert (await other.get(f"/api/jobs/{receipt['job_id']}", ws=owner.ws)).status_code == 404
    assert (await other.get("/api/conversations/current")).json() == {"conversation_id": None}
    # same request id in a different workspace/user is an independent message
    r2 = await other.post("/api/messages/text", {"client_request_id": "req-scope-001", "text": "Ramesh"})
    assert r2.status_code == 202 and r2.json()["source_id"] != receipt["source_id"]
    # the runtime role sees nothing without the actor scope
    from tests.conftest import app_connection

    conn = await app_connection(owner.ws, None)
    try:
        cur = await conn.execute("SELECT count(*) FROM source_message")
        assert (await cur.fetchone())[0] == 0
    finally:
        await conn.close()


async def test_unauthenticated_and_csrf(client: ApiClient) -> None:
    r = await client.post(
        "/api/messages/text", {"client_request_id": "req-anon-0001", "text": "x"}, ws=str(uuid.uuid4())
    )
    assert r.status_code == 401
    r = await client.http.post("/api/messages/text", json={"client_request_id": "req-anon-0002", "text": "x"})
    assert r.status_code == 403
