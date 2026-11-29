# ruff: noqa: F811  (the `market` fixture is imported from test_voice_pipeline)
"""D41 auto-record: complete voice drafts are confirmed server-side through the shared confirm controller.
FAKE model (labelled synthetic) over real PostgreSQL."""

from __future__ import annotations

from typing import Any

import pytest

from tests.conftest import CHARGES, ApiClient, superuser_sql
from tests.test_voice_d40 import USER_SENTENCE, script_of, three_farmers
from tests.test_voice_pipeline import drain, fakes, market, send_text, status  # noqa: F401
from tests.voice_fakes import GOLDEN_TEXT, FakeInterpreter, golden_script

NO_TRANSPORT = {**CHARGES, "transport": {"basis": "none"}}


@pytest.fixture(autouse=True)
def _auto(app: Any) -> None:
    app.state.settings.voice_auto_record = True


async def run(c: ApiClient, app: Any, text: str, crid: str, script: Any) -> dict[str, Any]:
    receipt = await send_text(c, text, crid)
    await drain(app, fakes(interpreter=FakeInterpreter(script)))
    return await status(c, receipt)


def receipts(kind: str | None = None) -> int:
    if kind:
        return superuser_sql("SELECT count(*) FROM confirmation_receipt WHERE kind = %s", (kind,))[0][0]
    return superuser_sql("SELECT count(*) FROM confirmation_receipt")[0][0]


async def test_three_farmers_sentence_records_six_entries_without_taps(client_factory: Any, app: Any) -> None:
    c = client_factory()
    await c.login("+919812340001")
    await c.create_workspace("No Transport Traders", charges=NO_TRANSPORT)
    receipt = await send_text(c, USER_SENTENCE, "req-d41-farmers")
    await drain(app, fakes(interpreter=FakeInterpreter(three_farmers)))
    st = await status(c, receipt)
    assert (receipts("party_create"), receipts("lot_intake")) == (3, 3), st
    assert st["drafts"] == [] and len(st["recorded"]) == 6
    lots = sorted((r["party"], r["quantity"], r["crop"]) for r in st["recorded"] if r["kind"] == "lot_intake")
    assert lots == [("Ganesh", "50", "Tomato"), ("Ramesh", "40", "Tomato"), ("Vighnesh", "20", "Tomato")]
    assert all(r["receipt_ref"].startswith("R-") for r in st["recorded"])
    assert st["reply"].startswith("Recorded: ") and "Draft ready" not in st["reply"]
    # D42: each new farmer is recorded inside its tool call, so the arrivals use the real farmer (nothing parked)
    assert superuser_sql("SELECT count(*) FROM voice_pending_sale WHERE state = 'waiting'") == [(0,)]


async def test_per_lot_transport_asks_once_then_records_all(owner: ApiClient, app: Any) -> None:
    st = await run(owner, app, USER_SENTENCE, "req-d41-trans-1", three_farmers)
    assert receipts("party_create") == 3 and receipts("lot_intake") == 0
    assert st["reply"].count("Transport charge for") == 1 and st["stage"] == "clarification"
    assert "Recorded: New farmer" in st["reply"]
    await run(owner, app, "sab ka 0", "req-d41-trans-2", script_of(("answer_transport", {"all_rupees": "0"})))
    assert receipts("lot_intake") == 3


async def test_ambiguous_buyer_asks_then_answer_records(owner: ApiClient, app: Any, market: dict) -> None:
    second = await owner.create_party("Salim", ["buyer"], locality="Okhla")
    st = await run(owner, app, GOLDEN_TEXT, "req-d41-amb-1", golden_script)
    assert st["stage"] == "clarification" and st["recorded"] == [] and receipts("sale") == 0
    answer = script_of(
        (
            "propose_sale",
            {
                "farmer_query": "Ramesh",
                "crop": "tamatar",
                "buyer_ref": second["short_ref"],
                "quantity": "12",
                "unit": "crate",
                "rate_rupees": "340",
                "payment_mode": "udhaar",
            },
        )
    )
    st = await run(owner, app, f"Okhla wale Salim, {second['short_ref']}", "req-d41-amb-2", answer)
    assert receipts("sale") == 1 and [r["kind"] for r in st["recorded"]] == ["sale"]
    assert st["recorded"][0]["party"] == "Salim" and st["recorded"][0]["rate"] == "340.00"


async def test_incomplete_note_asks_and_follow_up_records(owner: ApiClient, app: Any, market: dict) -> None:
    from tests.voice_fakes import NO_RATE_TEXT

    first = await send_text(owner, NO_RATE_TEXT, "req-d41-rate-1")
    interp = FakeInterpreter(golden_script)
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, first)
    assert st["stage"] == "clarification" and receipts("sale") == 0 and st["drafts"][0]["reason"] == "blocked"

    async def rate(turn: Any, tools: Any) -> str:
        await tools.patch_draft(rate_rupees="340")
        return "x"

    st = await run(owner, app, "rate teen sau chalees", "req-d41-rate-2", rate)
    assert receipts("sale") == 1 and st["recorded"][0]["rate"] == "340.00"


async def test_retried_job_records_once(
    owner: ApiClient, app: Any, market: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.voice import pipeline

    original = pipeline._Turn.advance
    calls = {"n": 0}

    async def crash_after_record(self: Any, src: Any, stage: str, state: str, **cols: Any) -> Any:
        if stage == "drafted" and calls["n"] == 0:
            calls["n"] += 1
            raise RuntimeError("worker died after auto-confirm")
        return await original(self, src, stage, state, **cols)

    monkeypatch.setattr(pipeline._Turn, "advance", crash_after_record)
    receipt = await send_text(owner, GOLDEN_TEXT, "req-d41-retry")
    await drain(app, fakes())
    assert receipts("sale") == 1
    superuser_sql("UPDATE job SET next_attempt_at = now() WHERE id = %s", (receipt["job_id"],))
    await drain(app, fakes())
    st = await status(owner, receipt)
    assert receipts("sale") == 1 and len(st["recorded"]) == 1
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'sale'") == [(1,)]


async def test_merge_is_never_auto_recorded(owner: ApiClient, app: Any, market: dict) -> None:
    await owner.create_party("Ramesh Kumar", ["farmer"], locality="Baldi")
    st = await run(
        owner,
        app,
        "Ramesh aur Ramesh Kumar ek hi hain",
        "req-d41-merge",
        script_of(
            ("propose_party_merge", {"keep_query": "Ramesh", "duplicate_query": "Ramesh Kumar", "role": "farmer"})
        ),
    )
    assert receipts("party_merge") == 0 and [d["kind"] for d in st["drafts"]] == ["party_merge"]
    assert st["drafts"][0]["reason"] == "needs_explicit_confirmation" and "tap Confirm" in st["reply"]


async def test_undo_reverses_last_recorded_entry(owner: ApiClient, app: Any, market: dict) -> None:
    from uuid import UUID

    from app.context import workspace_transaction
    from app.domain.accounting import day_summary
    from app.domain.values import today_kolkata
    from tests.test_voice_pipeline import actor_for

    st = await run(owner, app, GOLDEN_TEXT, "req-d41-undo-1", golden_script)
    assert receipts("sale") == 1
    st = await run(owner, app, "galat hai, hata do", "req-d41-undo-2", script_of(("undo_last", {})))
    assert receipts("amendment") == 1 and receipts("sale") == 1  # the original is kept
    assert "Undone: Sale 12 crate Tomato" in st["reply"]
    # the undo is surfaced on its own job like any other record
    assert st["stage"] == "drafted" and [r["kind"] for r in st["recorded"]] == ["amendment"], st
    assert len(st["draft_ids"]) == 1
    async with workspace_transaction(app.state.engine, await actor_for(owner), UUID(owner.ws)) as (conn, _):
        report = await day_summary(conn, today_kolkata())
    assert "'count': '0'" in str(report) and "408000" not in str(report.get("sales", report))
    # nothing left to undo in the conversation
    st = await run(owner, app, "undo", "req-d41-undo-3", script_of(("cancel_draft", {})))
    assert "There is no recorded entry to undo" in st["reply"] and receipts("amendment") == 1


async def test_flag_off_keeps_cards(owner: ApiClient, app: Any, market: dict) -> None:
    app.state.settings.voice_auto_record = False
    st = await run(owner, app, GOLDEN_TEXT, "req-d41-off", golden_script)
    assert receipts("sale") == 0 and st["drafts"][0]["status"] == "awaiting_confirmation"


async def test_reverse_receipt_idempotency_key_and_cancel_on_failure(owner: ApiClient, app: Any, market: dict) -> None:
    from uuid import UUID

    from app.voice.autorecord import reverse_receipt
    from tests.test_voice_pipeline import actor_for

    st = await run(owner, app, GOLDEN_TEXT, "req-d41-rev-1", golden_script)
    receipt_ref = st["recorded"][0]["receipt_ref"]
    rid = superuser_sql("SELECT id::text FROM confirmation_receipt WHERE short_ref = %s", (receipt_ref,))[0][0]
    actor = await actor_for(owner)
    first = await reverse_receipt(app.state.engine, actor, UUID(owner.ws), UUID(rid), idempotency_key="undo:test:k1")
    again = await reverse_receipt(app.state.engine, actor, UUID(owner.ws), UUID(rid), idempotency_key="undo:test:k1")
    assert first.recorded and again.recorded and first.receipt["id"] == again.receipt["id"]
    assert receipts("amendment") == 1
    # a reversal that cannot be confirmed leaves no open server-created draft behind
    other = await run(owner, app, GOLDEN_TEXT + " dusri", "req-d41-rev-2", golden_script)
    rid2 = superuser_sql(
        "SELECT id::text FROM confirmation_receipt WHERE short_ref = %s", (other["recorded"][0]["receipt_ref"],)
    )[0][0]
    superuser_sql("UPDATE business_day SET status = 'closed' WHERE workspace_id = %s", (owner.ws,))
    failed = await reverse_receipt(app.state.engine, actor, UUID(owner.ws), UUID(rid2), idempotency_key="undo:test:k2")
    assert not failed.recorded and failed.draft["status"] == "cancelled"
    assert superuser_sql(
        "SELECT count(*) FROM draft WHERE kind = 'amendment' AND status IN ('awaiting_confirmation', 'blocked')"
    ) == [(0,)]
