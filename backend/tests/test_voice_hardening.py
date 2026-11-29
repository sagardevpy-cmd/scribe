# ruff: noqa: F811  (the `market` fixture is imported from test_voice_pipeline)
"""Lease renewal, idempotent draft creation, template-only clarifications and merged-party exclusion.
FAKE STT/model adapters (labelled synthetic) over real PostgreSQL."""

from __future__ import annotations

import asyncio
import time
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest

from app.voice.runtime import override_providers
from app.worker import Worker
from tests.conftest import ApiClient, superuser_sql
from tests.test_voice_pipeline import actor_for, drain, fakes, market, send_text, status  # noqa: F401
from tests.voice_fakes import GOLDEN_TEXT, FakeInterpreter, golden_script


@pytest.fixture(autouse=True)
def _manual_confirm(request: pytest.FixtureRequest) -> None:
    """These tests exercise draft cards; D41 auto-record has its own tests (test_voice_d41.py)."""
    if "app" in request.fixturenames:
        request.getfixturevalue("app").state.settings.voice_auto_record = False


async def poll(worker: Worker, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not await worker.run_once():
            await asyncio.sleep(0.1)


async def test_long_turn_keeps_its_lease_and_runs_once(owner: ApiClient, app: Any, market: dict) -> None:
    async def slow(turn: Any, tools: Any) -> str:
        await asyncio.sleep(2.5)
        return await golden_script(turn, tools)

    interp = FakeInterpreter(slow)
    receipt = await send_text(owner, GOLDEN_TEXT, "req-lease-long1")
    lease = timedelta(seconds=1)
    with override_providers(fakes(interpreter=interp)):
        w1 = Worker(app.state.engine, app.state.settings, worker_id="slow-w1", lease=lease)
        w2 = Worker(app.state.engine, app.state.settings, worker_id="slow-w2", lease=lease)
        await asyncio.gather(poll(w1, 4.5), poll(w2, 4.5))
    assert len(interp.turns) == 1
    st = await status(owner, receipt)
    assert st["stage"] == "drafted" and len(st["draft_ids"]) == 1
    assert superuser_sql("SELECT count(*) FROM draft WHERE kind = 'sale'") == [(1,)]
    assert superuser_sql("SELECT state FROM job WHERE id = %s", (receipt["job_id"],)) == [("done",)]


async def test_lost_lease_abandons_work(owner: ApiClient, app: Any, market: dict) -> None:
    receipt = await send_text(owner, GOLDEN_TEXT, "req-lease-lost1")

    async def slow(turn: Any, tools: Any) -> str:
        superuser_sql("UPDATE job SET leased_by = 'thief' WHERE id = %s", (receipt["job_id"],))
        await asyncio.sleep(2)
        return await golden_script(turn, tools)

    with override_providers(fakes(interpreter=FakeInterpreter(slow))):
        worker = Worker(app.state.engine, app.state.settings, worker_id="victim", lease=timedelta(seconds=0.6))
        await worker.drain()
    assert superuser_sql("SELECT state, leased_by FROM job WHERE id = %s", (receipt["job_id"],)) == [
        ("running", "thief")
    ]
    st = await status(owner, receipt)
    assert st["stage"] == "transcribed" and st["draft_ids"] == []
    assert superuser_sql("SELECT count(*) FROM draft WHERE kind = 'sale'") == [(0,)]
    assert superuser_sql("SELECT turn_lease_holder FROM conversation") == [(None,)]


async def test_crash_between_create_and_record_makes_no_second_draft(
    owner: ApiClient, app: Any, market: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.voice import pipeline

    original = pipeline._Turn._link_draft
    calls = {"n": 0}

    async def crash_once(self: Any, *args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("worker died after create_draft, before linking it to the note")
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(pipeline._Turn, "_link_draft", crash_once)
    receipt = await send_text(owner, GOLDEN_TEXT, "req-crash-draft1")
    await drain(app, fakes())
    assert superuser_sql("SELECT count(*) FROM draft WHERE kind = 'sale'") == [(1,)]
    assert (await status(owner, receipt))["draft_ids"] == []
    superuser_sql("UPDATE job SET next_attempt_at = now() WHERE id = %s", (receipt["job_id"],))
    await drain(app, fakes())
    st = await status(owner, receipt)
    assert st["stage"] == "drafted" and len(st["draft_ids"]) == 1
    assert superuser_sql("SELECT count(*) FROM draft WHERE kind = 'sale'") == [(1,)]
    assert superuser_sql("SELECT id::text FROM draft WHERE kind = 'sale'") == [(st["draft_ids"][0],)]


@pytest.mark.parametrize(
    "model_text",
    ["Entry kar di hai, rate batao?", "Likh li hai. Rate?", "Added the sale; rate?", "Noted. लिख ली, rate?"],
)
async def test_clarification_wording_is_server_template_only(
    owner: ApiClient, app: Any, market: dict, model_text: str
) -> None:
    async def script(turn: Any, tools: Any) -> str:
        await tools.ask_clarification(model_text, ["rate_rupees", model_text])
        return model_text

    receipt = await send_text(owner, "kuch", f"req-tmpl-{abs(hash(model_text)) % 10**8:08d}")
    await drain(app, fakes(interpreter=FakeInterpreter(script)))
    st = await status(owner, receipt)
    assert st["stage"] == "clarification"
    assert st["reply"] == st["clarification"]["question"] == "Please tell me the rate."
    assert st["clarification"]["missing_fields"] == ["rate_rupees"]
    events = (await owner.get(f"/api/conversations/{receipt['conversation_id']}/events")).json()["items"]
    shown = " ".join(str(e["body"]) for e in events if e["kind"] != "user_text")
    assert model_text not in shown and "kar di" not in shown.lower()


async def test_no_intent_reply_is_fixed_text(owner: ApiClient, app: Any) -> None:
    async def script(turn: Any, tools: Any) -> str:
        return "Stored and entered, ho chuki hai."

    receipt = await send_text(owner, "namaste", "req-tmpl-noint1")
    await drain(app, fakes(interpreter=FakeInterpreter(script)))
    st = await status(owner, receipt)
    assert st["reply"] == "I could not find an entry in this note. Please say it again."


async def test_model_supplied_name_with_claim_is_not_echoed(owner: ApiClient, app: Any, market: dict) -> None:
    async def script(turn: Any, tools: Any) -> str:
        await tools.propose_sale(
            farmer_query="Ramesh",
            crop="tamatar",
            buyer_query="sale entry kar di hai",
            quantity="1",
            unit="crate",
            rate_rupees="1",
            payment_mode="cash",
        )
        return "x"

    receipt = await send_text(owner, "kuch", "req-tmpl-echo01")
    await drain(app, fakes(interpreter=FakeInterpreter(script)))
    st = await status(owner, receipt)
    assert "kar di" not in st["reply"] and st["clarification"]["missing_fields"] == ["buyer"]


async def test_voice_party_search_excludes_merged_away_parties(owner: ApiClient, app: Any, market: dict) -> None:
    from app.voice.tools import ToolScope

    dup = await owner.create_party("Salim Bhai", ["buyer"], locality="Okhla")
    r = await owner.post(
        "/api/parties/merge-drafts", {"source_party_id": dup["id"], "target_party_id": market["buyer"]["id"]}
    )
    assert r.status_code == 201, r.text
    assert (await owner.confirm(r.json())).status_code == 200
    scope = ToolScope(app.state.engine, await actor_for(owner), UUID(owner.ws))
    found = await scope.find_parties("Salim", "buyer")
    assert [p["ref"] for p in found["parties"]] == [market["buyer"]["short_ref"]]
    result = await scope.propose_sale(
        farmer_query="Ramesh",
        crop="tamatar",
        buyer_query="Salim",
        quantity="1",
        unit="crate",
        rate_rupees="100",
        payment_mode="credit",
    )
    assert result["status"] == "ready" and scope.proposals[-1]["fields"]["buyer_id"] == market["buyer"]["id"]


async def test_turn_lease_is_renewed_during_a_long_turn(
    owner: ApiClient, app: Any, market: dict, monkeypatch: Any
) -> None:
    """A live turn keeps its short conversation lease alive by renewal, so no other job can take it over."""
    from app.voice import pipeline

    monkeypatch.setattr(pipeline, "TURN_LEASE_SECONDS", 0.6, raising=False)
    seen: list[bool] = []

    async def slow(turn: Any, tools: Any) -> str:
        for _ in range(3):
            await asyncio.sleep(0.5)
            live = superuser_sql(
                "SELECT turn_lease_holder IS NOT NULL AND turn_lease_until > now() "
                "AND turn_lease_until < now() + interval '2 seconds' FROM conversation WHERE id = %s",
                (turn.conversation_id,),
            )[0][0]
            seen.append(bool(live))
        return await golden_script(turn, tools)

    receipt = await send_text(owner, GOLDEN_TEXT, "req-turn-renew1")
    await drain(app, fakes(interpreter=FakeInterpreter(slow)))
    assert seen == [True, True, True], seen
    assert (await status(owner, receipt))["stage"] in ("drafted", "clarification", "answered")


async def test_stale_turn_lease_from_a_dead_worker_is_taken_over(owner: ApiClient, app: Any, market: dict) -> None:
    """A lease left by a worker that died mid-turn expires on its own; the next turn proceeds once it lapses."""
    receipt = await send_text(owner, GOLDEN_TEXT, "req-turn-stale1")
    conv = superuser_sql(
        "SELECT conversation_id FROM source_message WHERE workspace_id = %s ORDER BY received_at DESC LIMIT 1",
        (owner.ws,),
    )[0][0]
    superuser_sql(
        "UPDATE conversation SET turn_lease_holder = gen_random_uuid(), "
        "turn_lease_until = now() + interval '1 second' WHERE id = %s",
        (conv,),
    )
    started = time.monotonic()
    await drain(app, fakes())
    assert time.monotonic() - started < 15
    assert (await status(owner, receipt))["stage"] == "drafted"
