from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.context import WorkspaceContext, audit, next_ref, resolve_membership, workspace_transaction
from app.db import execute, fetch_one, jsonb, set_scope
from app.domain import money_kinds  # noqa: F401  (registers money draft kinds)
from app.domain.capabilities import DRAFT_CAPABILITY
from app.domain.draft_kinds import HANDLERS, CommitInfo, DraftKind, Evaluation
from app.domain.ledger import open_business_day
from app.domain.values import iso_z, today_kolkata, utcnow
from app.errors import conflict, not_found, validation
from app.identity import Actor

DRAFT_TTL = timedelta(minutes=30)
VOLATILE_PREVIEW_KEYS = frozenset({"proposed_lot_ref", "proposed_short_ref"})
OPEN_STATUSES = ("awaiting_confirmation", "blocked")


def canonical_hash(kind: str, payload: dict[str, Any], preview: dict[str, Any]) -> str:
    stable = {k: v for k, v in preview.items() if k not in VOLATILE_PREVIEW_KEYS}
    body = json.dumps(
        {"kind": kind, "payload": payload, "preview": stable},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(body.encode()).hexdigest()


def receipt_out(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "short_ref": row["short_ref"],
        "draft_id": str(row["draft_id"]),
        "kind": row["kind"],
        "business_event_id": str(row["business_event_id"]),
        "summary": row["summary"],
        "created_at": iso_z(row["created_at"]),
        "result": row["result"],
    }


def draft_out(row: dict[str, Any], receipt: dict[str, Any] | None = None) -> dict[str, Any]:
    status = row["status"]
    if status in OPEN_STATUSES and row["expires_at"] <= utcnow():
        status = "expired"
    return {
        "id": str(row["id"]),
        "workspace_id": str(row["workspace_id"]),
        "kind": row["kind"],
        "status": status,
        "revision": row["revision"],
        "preview_hash": row["preview_hash"],
        "expires_at": iso_z(row["expires_at"]),
        "payload": row["payload"],
        "preview": row["preview"],
        "can_confirm": status == "awaiting_confirmation",
        "receipt": receipt_out(receipt) if receipt else None,
        "created_at": iso_z(row["created_at"]),
    }


async def _merge_guard(conn: AsyncConnection, kind: str, payload: dict[str, Any]) -> None:
    """New entries must use the canonical party, never one merged away (slice 4 party merge)."""
    from app.dayclose.merge import reject_merged_parties

    await reject_merged_parties(conn, kind, payload)


def _status_for(preview: dict[str, Any]) -> str:
    return "blocked" if preview.get("missing_fields") else "awaiting_confirmation"


async def _load_draft(conn: AsyncConnection, draft_id: UUID, *, for_update: bool = False) -> dict[str, Any]:
    row = await fetch_one(
        conn, f"SELECT * FROM draft WHERE id = :id {'FOR UPDATE' if for_update else ''}", {"id": draft_id}
    )
    if row is None:
        raise not_found("Draft")
    return row


async def _receipt_for(conn: AsyncConnection, draft_id: UUID) -> dict[str, Any] | None:
    return await fetch_one(conn, "SELECT * FROM confirmation_receipt WHERE draft_id = :id", {"id": draft_id})


async def create_draft(
    engine: AsyncEngine, actor: Actor, workspace_id: UUID, kind: str, raw: dict[str, Any]
) -> dict[str, Any]:
    handler = HANDLERS[kind]
    payload = handler.normalize(raw)
    async with workspace_transaction(engine, actor, workspace_id, capability=DRAFT_CAPABILITY[kind]) as (conn, ctx):
        await _merge_guard(conn, handler.kind, payload)
        ev = await handler.evaluate(conn, ctx, payload)
        preview_hash = canonical_hash(kind, payload, ev.preview)
        draft_id = uuid.uuid4()
        expires = utcnow() + DRAFT_TTL
        await execute(
            conn,
            """
            INSERT INTO draft (workspace_id, id, kind, status, revision, preview_hash, payload, preview, expires_at,
                               created_by)
            VALUES (:ws, :id, :kind, :status, 1, :hash, CAST(:payload AS jsonb), CAST(:preview AS jsonb), :exp, :by)
            """,
            {
                "ws": workspace_id,
                "id": draft_id,
                "kind": kind,
                "status": _status_for(ev.preview),
                "hash": preview_hash,
                "payload": jsonb(payload),
                "preview": jsonb(ev.preview),
                "exp": expires,
                "by": actor.user_id,
            },
        )
        await _insert_revision(conn, ctx, draft_id, 1, payload, ev.preview, preview_hash, expires)
        return draft_out(await _load_draft(conn, draft_id))


async def _insert_revision(
    conn: AsyncConnection,
    ctx: WorkspaceContext,
    draft_id: UUID,
    revision: int,
    payload: dict[str, Any],
    preview: dict[str, Any],
    preview_hash: str,
    expires: Any,
) -> None:
    await execute(
        conn,
        "UPDATE draft_revision SET status = 'superseded' WHERE draft_id = :id AND status = 'current'",
        {"id": draft_id},
    )
    await execute(
        conn,
        """
        INSERT INTO draft_revision (workspace_id, id, draft_id, revision, payload, preview, preview_hash, status,
                                    expires_at, created_by)
        VALUES (:ws, :id, :draft, :rev, CAST(:payload AS jsonb), CAST(:preview AS jsonb), :hash, 'current', :exp, :by)
        """,
        {
            "ws": ctx.workspace_id,
            "id": uuid.uuid4(),
            "draft": draft_id,
            "rev": revision,
            "payload": jsonb(payload),
            "preview": jsonb(preview),
            "hash": preview_hash,
            "exp": expires,
            "by": ctx.user_id,
        },
    )


async def _new_revision(
    conn: AsyncConnection,
    ctx: WorkspaceContext,
    draft: dict[str, Any],
    payload: dict[str, Any],
    ev: Evaluation,
) -> dict[str, Any]:
    revision = draft["revision"] + 1
    preview_hash = canonical_hash(draft["kind"], payload, ev.preview)
    expires = utcnow() + DRAFT_TTL
    await execute(
        conn,
        """
        UPDATE draft SET revision = :rev, preview_hash = :hash, payload = CAST(:payload AS jsonb),
               preview = CAST(:preview AS jsonb), status = :status, expires_at = :exp, updated_at = now()
        WHERE id = :id
        """,
        {
            "rev": revision,
            "hash": preview_hash,
            "payload": jsonb(payload),
            "preview": jsonb(ev.preview),
            "status": _status_for(ev.preview),
            "exp": expires,
            "id": draft["id"],
        },
    )
    await _insert_revision(conn, ctx, draft["id"], revision, payload, ev.preview, preview_hash, expires)
    return draft_out(await _load_draft(conn, draft["id"]))


async def _enter_draft(
    conn: AsyncConnection, actor: Actor, draft_id: UUID, header_workspace: UUID, *, lock_membership: bool = False
) -> WorkspaceContext:
    """Find the caller's own draft, enforce the draft's stored workspace, and verify current membership.

    Drafts are bound to the actor who created them; another member cannot act on them by knowing the id.
    """
    await set_scope(conn, workspace_id=None, user_id=actor.user_id)
    found = await fetch_one(
        conn,
        "SELECT workspace_id FROM draft WHERE id = :id AND created_by = :uid",
        {"id": draft_id, "uid": actor.user_id},
    )
    if found is None:
        raise not_found("Draft")
    if found["workspace_id"] != header_workspace:
        raise conflict(
            "workspace_mismatch",
            "This draft belongs to a different business than the one selected.",
            {"draft_workspace_id": str(found["workspace_id"])},
        )
    return await resolve_membership(conn, actor, found["workspace_id"], lock=lock_membership)


async def get_draft(engine: AsyncEngine, actor: Actor, draft_id: UUID, workspace_id: UUID) -> dict[str, Any]:
    async with engine.begin() as conn:
        await _enter_draft(conn, actor, draft_id, workspace_id)
        draft = await _load_draft(conn, draft_id)
        return draft_out(draft, await _receipt_for(conn, draft_id))


async def patch_draft(
    engine: AsyncEngine, actor: Actor, draft_id: UUID, workspace_id: UUID, body: dict[str, Any]
) -> dict[str, Any]:
    expected = body.get("expected_revision")
    patch = body.get("patch")
    errors = {}
    if not isinstance(expected, int) or isinstance(expected, bool):
        errors["expected_revision"] = "Required."
    if not isinstance(patch, dict):
        errors["patch"] = "Required object of fields to change."
    if errors:
        raise validation(errors)
    assert isinstance(patch, dict)
    async with engine.begin() as conn:
        ctx = await _enter_draft(conn, actor, draft_id, workspace_id)
        draft = await _load_draft(conn, draft_id, for_update=True)
        ctx.require(DRAFT_CAPABILITY[draft["kind"]])
        if draft["status"] not in OPEN_STATUSES:
            raise conflict("draft_not_confirmable", "This draft can no longer be changed.", {"status": draft["status"]})
        if draft["revision"] != expected:
            raise conflict(
                "stale_revision",
                "This draft changed. Review the latest version.",
                {"current_revision": draft["revision"]},
            )
        handler: DraftKind = HANDLERS[draft["kind"]]
        merged = {**draft["payload"], **patch}
        if draft["kind"] == "lot_arrival":
            merged["lot_id"] = draft["payload"]["lot_id"]
        payload = handler.normalize(merged)
        await _merge_guard(conn, handler.kind, payload)
        ev = await handler.evaluate(conn, ctx, payload)
        return await _new_revision(conn, ctx, draft, payload, ev)


async def cancel_draft(engine: AsyncEngine, actor: Actor, draft_id: UUID, workspace_id: UUID) -> dict[str, Any]:
    async with engine.begin() as conn:
        ctx = await _enter_draft(conn, actor, draft_id, workspace_id)
        draft = await _load_draft(conn, draft_id, for_update=True)
        if draft["status"] == "cancelled":
            return draft_out(draft)
        if draft["status"] not in OPEN_STATUSES:
            raise conflict(
                "draft_not_confirmable", "This draft can no longer be cancelled.", {"status": draft["status"]}
            )
        await execute(
            conn, "UPDATE draft SET status = 'cancelled', updated_at = now() WHERE id = :id", {"id": draft_id}
        )
        await execute(
            conn,
            "UPDATE draft_revision SET status = 'cancelled' WHERE draft_id = :id AND status = 'current'",
            {"id": draft_id},
        )
        await audit(conn, ctx, actor.user_id, "draft.cancelled", "draft", draft_id, after={"kind": draft["kind"]})
        return draft_out(await _load_draft(conn, draft_id))


def _confirm_body(body: dict[str, Any]) -> tuple[int, str, str]:
    errors = {}
    revision = body.get("revision")
    preview_hash = body.get("preview_hash")
    key = body.get("idempotency_key")
    if not isinstance(revision, int) or isinstance(revision, bool):
        errors["revision"] = "Required."
    if not isinstance(preview_hash, str) or not preview_hash:
        errors["preview_hash"] = "Required."
    if not isinstance(key, str) or not 8 <= len(key) <= 200:
        errors["idempotency_key"] = "Required: 8 to 200 characters, unique per confirmation."
    if errors:
        raise validation(errors)
    return revision, preview_hash, key  # type: ignore[return-value]


async def confirm_draft(
    engine: AsyncEngine, actor: Actor, draft_id: UUID, workspace_id: UUID, body: dict[str, Any]
) -> dict[str, Any]:
    revision, preview_hash, key = _confirm_body(body)
    try:
        return await _confirm(engine, actor, draft_id, workspace_id, revision, preview_hash, key)
    except IntegrityError as exc:
        if "idempotency_key" in str(exc.orig):
            raise conflict(
                "idempotency_key_reused", "This confirmation key was already used for a different draft."
            ) from exc
        raise


async def _confirm(
    engine: AsyncEngine, actor: Actor, draft_id: UUID, workspace_id: UUID, revision: int, preview_hash: str, key: str
) -> dict[str, Any]:
    refreshed: dict[str, Any] | None = None
    async with engine.begin() as conn:
        # 1. current membership, held FOR SHARE so revocation serializes with this commit
        ctx = await _enter_draft(conn, actor, draft_id, workspace_id, lock_membership=True)
        # 2. lock the draft
        draft = await _load_draft(conn, draft_id, for_update=True)
        # 3. replay returns the original receipt
        existing = await _receipt_for(conn, draft_id)
        if existing is not None:
            return {"receipt": receipt_out(existing), "draft": draft_out(draft, existing)}
        reused = await fetch_one(
            conn,
            "SELECT draft_id FROM confirmation_receipt WHERE workspace_id = :ws AND idempotency_key = :k",
            {"ws": ctx.workspace_id, "k": key},
        )
        if reused is not None:
            raise conflict("idempotency_key_reused", "This confirmation key was already used for a different draft.")
        # 4. revision, hash, expiry, status and capability
        if draft["status"] not in OPEN_STATUSES:
            raise conflict(
                "draft_not_confirmable", "This draft can no longer be confirmed.", {"status": draft["status"]}
            )
        if draft["revision"] != revision or draft["preview_hash"] != preview_hash:
            raise conflict(
                "stale_revision",
                "This draft changed. Review the latest version before confirming.",
                {"current_revision": draft["revision"], "draft": draft_out(draft)},
            )
        if draft["expires_at"] <= utcnow():
            raise conflict(
                "draft_expired",
                "This preview expired. Refresh it to review again; nothing was saved.",
                {"draft": draft_out(draft)},
            )
        if draft["status"] == "blocked":
            raise conflict(
                "draft_not_confirmable",
                "Some details are still missing.",
                {"missing_fields": draft["preview"].get("missing_fields", [])},
            )
        ctx.require(DRAFT_CAPABILITY[draft["kind"]])
        handler = HANDLERS[draft["kind"]]
        payload = draft["payload"]
        # 5. lock affected aggregates in stable order (lots, then parties)
        await handler.lock(conn, ctx, payload)
        # 6. recompute under locks and compare
        await _merge_guard(conn, handler.kind, payload)
        ev = await handler.evaluate(conn, ctx, payload)
        if canonical_hash(draft["kind"], payload, ev.preview) != draft["preview_hash"]:
            refreshed = await _new_revision(conn, ctx, draft, payload, ev)
        else:
            out = await _apply(conn, ctx, draft, handler, payload, ev, key)
    if refreshed is not None:
        raise conflict(
            "preview_changed",
            "Something changed since this preview. Review the refreshed preview and confirm again.",
            {"draft": refreshed},
        )
    return out


async def _apply(
    conn: AsyncConnection,
    ctx: WorkspaceContext,
    draft: dict[str, Any],
    handler: DraftKind,
    payload: dict[str, Any],
    ev: Evaluation,
    key: str,
) -> dict[str, Any]:
    ws = ctx.workspace_id
    today = today_kolkata()
    day = await open_business_day(conn, ws, today)
    if day["status"] != "open" and handler.ECONOMIC:
        raise conflict("day_closed", "This business day is closed. Ask the owner to reopen or amend.")
    event_id = uuid.uuid4()
    await execute(
        conn,
        """
        INSERT INTO business_event (workspace_id, id, kind, actor_user_id, idempotency_key, draft_id, business_day_id,
                                    effective_date, posting_date)
        VALUES (:ws, :id, :kind, :actor, :key, :draft, :day, :d, :d)
        """,
        {
            "ws": ws,
            "id": event_id,
            "kind": draft["kind"],
            "actor": ctx.user_id,
            "key": key,
            "draft": draft["id"],
            "day": day["id"],
            "d": today,
        },
    )
    receipt_id = uuid.uuid4()
    receipt_ref = await next_ref(conn, ws, "receipt")
    summary, result = await handler.commit(
        conn, ctx, payload, ev, CommitInfo(event_id=event_id, receipt_ref=receipt_ref, posting_date=today)
    )
    await execute(
        conn,
        "UPDATE draft SET status = 'committed', committed_at = now(), updated_at = now() WHERE id = :id",
        {"id": draft["id"]},
    )
    await execute(
        conn,
        "UPDATE draft_revision SET status = 'committed' WHERE draft_id = :id AND revision = :rev",
        {"id": draft["id"], "rev": draft["revision"]},
    )
    await execute(
        conn,
        """
        INSERT INTO confirmation_receipt (workspace_id, id, short_ref, draft_id, kind, business_event_id,
                                          idempotency_key, revision, preview_hash, summary, result, actor_user_id)
        VALUES (:ws, :id, :ref, :draft, :kind, :ev, :key, :rev, :hash, :summary, CAST(:result AS jsonb), :actor)
        """,
        {
            "ws": ws,
            "id": receipt_id,
            "ref": receipt_ref,
            "draft": draft["id"],
            "kind": draft["kind"],
            "ev": event_id,
            "key": key,
            "rev": draft["revision"],
            "hash": draft["preview_hash"],
            "summary": summary,
            "result": jsonb(result),
            "actor": ctx.user_id,
        },
    )
    await audit(
        conn,
        ctx,
        ctx.user_id,
        f"draft.confirmed.{draft['kind']}",
        "draft",
        draft["id"],
        after={
            "receipt_id": str(receipt_id),
            "receipt_ref": receipt_ref,
            "business_event_id": str(event_id),
            "revision": draft["revision"],
        },
        correlation_id=key,
    )
    outbox_id = uuid.uuid4()
    await execute(
        conn,
        """
        INSERT INTO outbox (workspace_id, id, logical_key, kind, channel, payload)
        VALUES (:ws, :id, :lk, 'receipt', 'internal', CAST(:payload AS jsonb))
        """,
        {
            "ws": ws,
            "id": outbox_id,
            "lk": f"receipt:{receipt_id}",
            "payload": jsonb(
                {"receipt_id": str(receipt_id), "short_ref": receipt_ref, "kind": draft["kind"], "summary": summary}
            ),
        },
    )
    await execute(
        conn,
        """
        INSERT INTO job (id, workspace_id, kind, payload, idempotency_key)
        VALUES (:id, :ws, 'receipt_outbox', CAST(:payload AS jsonb), :key)
        """,
        {"id": uuid.uuid4(), "ws": ws, "payload": jsonb({"outbox_id": str(outbox_id)}), "key": f"outbox:{outbox_id}"},
    )
    receipt = await _receipt_for(conn, draft["id"])
    assert receipt is not None
    return {"receipt": receipt_out(receipt), "draft": draft_out(await _load_draft(conn, draft["id"]), receipt)}
