"""D41 auto-record: complete, unambiguous voice drafts are confirmed server-side through the shared confirm
controller (current revision + preview hash + deterministic idempotency key, all rechecks in one transaction).

Shared helpers (also used by the HTTP Undo endpoint):
- `auto_confirm(engine, actor, workspace_id, draft_id) -> AutoResult`
- `reverse_receipt(engine, actor, workspace_id, receipt_id, reason=...) -> AutoResult`
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from app.domain import drafts
from app.errors import AppError
from app.identity import Actor

NEVER_AUTO = frozenset({"party_merge"})


@dataclass
class AutoResult:
    recorded: bool
    draft: dict[str, Any]
    receipt: dict[str, Any] | None = None
    reason: str | None = None


def open_reason(draft: dict[str, Any]) -> str | None:
    """Why a draft cannot be recorded automatically (None means it is complete and unambiguous)."""
    preview = draft.get("preview") or {}
    if draft["kind"] in NEVER_AUTO:
        return "needs_explicit_confirmation"
    if draft["status"] == "committed":
        return None
    if draft["status"] != "awaiting_confirmation":
        return draft["status"]
    if preview.get("missing_fields"):
        return "missing_fields"
    if draft["kind"] == "party_create" and preview.get("candidates"):
        return "possible_existing_party"
    return None


async def auto_confirm(
    engine: AsyncEngine, actor: Actor, workspace_id: UUID, draft_id: UUID, idempotency_key: str | None = None
) -> AutoResult:
    """Confirm a complete draft as its own actor. Replays are idempotent (`auto:<draft>:<revision>`); a changed
    preview is re-read and retried once; anything else leaves the draft open with a reason."""
    draft = await drafts.get_draft(engine, actor, draft_id, workspace_id)
    for _ in range(2):
        if draft["status"] == "committed" and draft.get("receipt"):
            return AutoResult(True, draft, draft["receipt"])
        reason = open_reason(draft)
        if reason:
            return AutoResult(False, draft, reason=reason)
        body = {
            "revision": draft["revision"],
            "preview_hash": draft["preview_hash"],
            "idempotency_key": idempotency_key or f"auto:{draft['id']}:{draft['revision']}",
        }
        try:
            out = await drafts.confirm_draft(engine, actor, draft_id, workspace_id, body)
            return AutoResult(True, out["draft"], out["receipt"])
        except AppError as exc:
            if exc.code in ("preview_changed", "stale_revision"):
                draft = await drafts.get_draft(engine, actor, draft_id, workspace_id)
                continue
            if exc.status == 404:
                raise
            return AutoResult(False, await drafts.get_draft(engine, actor, draft_id, workspace_id), reason=exc.code)
    return AutoResult(False, draft, reason="preview_changed")


async def reverse_receipt(
    engine: AsyncEngine,
    actor: Actor,
    workspace_id: UUID,
    receipt_id: UUID,
    reason: str = "Undo requested",
    idempotency_key: str | None = None,
) -> AutoResult:
    """Undo a recorded entry: an `amendment` (reverse) draft, auto-confirmed; the original is kept.

    With `idempotency_key`, a replay whose key already produced a receipt returns that receipt without creating
    a new draft. If the confirm fails (e.g. day_closed), the server-created amendment draft is cancelled so it can
    never block a later day close.
    """
    import importlib

    from app.context import workspace_transaction
    from app.db import fetch_one

    importlib.import_module("app.dayclose.amendments")
    if idempotency_key:
        async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
            prior = await fetch_one(
                conn,
                "SELECT draft_id FROM confirmation_receipt WHERE idempotency_key = :k",
                {"k": idempotency_key},
            )
        if prior is not None:
            done = await drafts.get_draft(engine, actor, prior["draft_id"], workspace_id)
            return AutoResult(True, done, done.get("receipt"))
    draft = await drafts.create_draft(
        engine,
        actor,
        workspace_id,
        "amendment",
        {"target_id": str(receipt_id), "action": "reverse", "reason": reason},
    )
    result = await auto_confirm(engine, actor, workspace_id, UUID(draft["id"]), idempotency_key=idempotency_key)
    if not result.recorded:
        with contextlib.suppress(AppError):
            result.draft = await drafts.cancel_draft(engine, actor, UUID(draft["id"]), workspace_id)
    return result
