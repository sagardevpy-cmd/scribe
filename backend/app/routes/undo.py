"""D41 Undo: reverse one recorded entry through the shared voice helper `reverse_receipt` (a reversing amendment
confirmed at once). The original stays on record.

Same capability as a manual correction (amend_finalised). Refusals (already reversed, later dependents, closed lot,
unsupported kind) come from the amendment handler unchanged. The Idempotency-Key header makes a retry return the
same reversal receipt.
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Header

from app.context import workspace_transaction
from app.db import fetch_one
from app.deps import ActorDep, EngineDep, as_uuid
from app.domain import drafts
from app.errors import AppError, conflict, not_found, validation
from app.voice.autorecord import reverse_receipt

router = APIRouter(prefix="/api")

DEFAULT_REASON = "Undo from the recorded entries"


async def _replay(conn: Any, ws: UUID, key: str) -> dict[str, Any] | None:
    receipt = await fetch_one(
        conn,
        "SELECT * FROM confirmation_receipt WHERE workspace_id = :ws AND idempotency_key = :k",
        {"ws": ws, "k": key},
    )
    if receipt is None:
        return None
    draft = await fetch_one(conn, "SELECT * FROM draft WHERE id = :id", {"id": receipt["draft_id"]})
    assert draft is not None
    return {"receipt": drafts.receipt_out(receipt), "draft": drafts.draft_out(draft, receipt)}


def _undone(original: dict[str, Any]) -> dict[str, Any]:
    return {
        "draft_id": str(original["draft_id"]),
        "receipt_id": str(original["id"]),
        "receipt_ref": original["short_ref"],
        "kind": original["kind"],
        "business_event_id": str(original["business_event_id"]),
    }


@router.post("/workspaces/{workspace_id}/receipts/{draft_id}/undo")
async def undo_receipt(
    workspace_id: str,
    draft_id: str,
    engine: EngineDep,
    actor: ActorDep,
    idempotency_key: Annotated[str | None, Header()] = None,
    body: dict[str, Any] = Body(default={}),
) -> dict:
    ws = as_uuid(workspace_id, "Business")
    did = as_uuid(draft_id, "Receipt")
    errors: dict[str, str] = {}
    if not idempotency_key or not 8 <= len(idempotency_key) <= 150:
        errors["Idempotency-Key"] = "Required: 8 to 150 characters, unique per undo."
    reason = body.get("reason", DEFAULT_REASON)
    if not isinstance(reason, str) or not 3 <= len(reason.strip()) <= 500:
        errors["reason"] = "Say why this record is being undone (3 to 500 characters)."
    if errors:
        raise validation(errors)
    key = f"undo:{did}:{idempotency_key}"

    async with workspace_transaction(engine, actor, ws, capability="amend_finalised") as (conn, _):
        original = await fetch_one(
            conn, "SELECT * FROM confirmation_receipt WHERE workspace_id = :ws AND draft_id = :d", {"ws": ws, "d": did}
        )
        if original is None:
            raise not_found("Receipt")
        replay = await _replay(conn, ws, key)
    undone = _undone(original)
    if replay is not None:
        return {**replay, "undone": undone, "replayed": True}

    try:
        res = await reverse_receipt(
            engine, actor, ws, UUID(undone["business_event_id"]), reason=reason, idempotency_key=key
        )
    except AppError as exc:
        # A concurrent retry with the same key may have won the race: answer with its receipt.
        if exc.code in ("already_amended", "idempotency_key_reused"):
            async with workspace_transaction(engine, actor, ws, capability="amend_finalised") as (conn, _):
                replay = await _replay(conn, ws, key)
            if replay is not None:
                return {**replay, "undone": undone, "replayed": True}
        raise
    if not res.recorded or res.receipt is None:
        # The helper has already cancelled its correction draft, so nothing is left to block day close.
        code = res.reason or "reversal_blocked"
        if code in ("blocked", "missing_fields", "awaiting_confirmation"):
            code = "reversal_blocked"
        preview = res.draft.get("preview") or {}
        raise conflict(
            code,
            "This entry cannot be undone right now.",
            {"problems": preview.get("blockers") or preview.get("missing_fields") or []},
        )
    return {"receipt": res.receipt, "draft": res.draft, "undone": undone, "replayed": False}
