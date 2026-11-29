"""Actor-scoped reads for job status and the conversation timeline."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from app.context import workspace_transaction
from app.db import fetch_all, fetch_one
from app.domain.values import iso_z, utcnow
from app.errors import not_found, validation
from app.identity import Actor

EVENT_PAGE = 100


def _reply(src: dict[str, Any]) -> str | None:
    """Server-generated assistant text only (never raw model output)."""
    if src["stage"] in ("drafted", "answered"):
        return (src["interpretation"] or {}).get("assistant_text")
    if src["clarification"]:
        return src["clarification"].get("question")
    return None


def _recorded(r: dict[str, Any]) -> dict[str, Any]:
    from app.voice.replies import _draft_line

    pl, pv = r["payload"] or {}, r["preview"] or {}
    party = (
        (pv.get("buyer") or {}).get("display_name")
        or (pv.get("farmer") or {}).get("display_name")
        or (pv.get("party") or {}).get("display_name")
        or pl.get("display_name")
    )
    return {
        "draft_id": str(r["id"]),
        "kind": r["kind"],
        "receipt_ref": r["receipt_ref"],
        "summary": _draft_line({"kind": r["kind"], "payload": pl, "preview": pv}),
        "party": party,
        "crop": pl.get("crop") or (pv.get("lot") or {}).get("crop"),
        "quantity": pl.get("quantity"),
        "unit": pl.get("unit") or pv.get("unit"),
        "rate": pl.get("rate_rupees"),
        "amount_paise": pl.get("amount_paise") or pv.get("gross_paise"),
        "payment_mode": pl.get("payment_mode") or pl.get("mode"),
    }


def _open_draft(r: dict[str, Any]) -> dict[str, Any]:
    from app.voice.autorecord import open_reason

    status = r["status"]
    if status in ("awaiting_confirmation", "blocked") and r["expires_at"] <= utcnow():
        status = "expired"
    draft = {"kind": r["kind"], "status": status, "preview": r["preview"] or {}}
    return {
        "id": str(r["id"]),
        "kind": r["kind"],
        "status": status,
        "revision": r["revision"],
        "summary": (r["preview"] or {}).get("summary"),
        "reason": open_reason(draft) or "awaiting_confirmation",
        "missing_fields": (r["preview"] or {}).get("missing_fields") or [],
    }


def _status(src: dict[str, Any], job: dict[str, Any] | None, transcript: dict[str, Any] | None) -> dict[str, Any]:
    error = None
    if src["error_code"]:
        error = {"code": src["error_code"], "message": src["error_message"]}
    return {
        "job_id": str(src["job_id"]),
        "source_id": str(src["id"]),
        "conversation_id": str(src["conversation_id"]),
        "kind": src["kind"],
        "channel": src["channel"],
        "stage": src["stage"],
        "state": src["state"],
        "attempts": job["attempts"] if job else 0,
        "next_attempt_at": iso_z(job["next_attempt_at"]) if job and src["state"] == "retry_scheduled" else None,
        "duration_ms": src["duration_ms"],
        "transcript": (
            {
                "text": transcript["text_body"],
                "language_code": transcript["language_code"],
                "provider": transcript["provider"],
                "model": transcript["model"],
            }
            if transcript
            else None
        ),
        "clarification": src["clarification"],
        "reply": _reply(src),
        "error": error,
        "draft_ids": [str(d) for d in src["draft_ids"] or []],
        "received_at": iso_z(src["received_at"]),
        "updated_at": iso_z(src["updated_at"]),
    }


async def job_status(engine: AsyncEngine, actor: Actor, workspace_id: UUID, job_id: UUID) -> dict[str, Any]:
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        src = await fetch_one(conn, "SELECT * FROM source_message WHERE job_id = :id", {"id": job_id})
        if src is None:
            raise not_found("Job")
        job = await fetch_one(conn, "SELECT attempts, next_attempt_at, state FROM job WHERE id = :id", {"id": job_id})
        transcript = await fetch_one(conn, "SELECT * FROM transcript WHERE source_message_id = :id", {"id": src["id"]})
        rows = await fetch_all(
            conn,
            "SELECT d.id, d.kind, d.status, d.revision, d.payload, d.preview, d.expires_at, "
            "r.short_ref AS receipt_ref, r.result AS receipt_result FROM draft d "
            "LEFT JOIN confirmation_receipt r ON r.draft_id = d.id WHERE d.id = ANY(:ids)",
            {"ids": list(src["draft_ids"] or [])},
        )
        out = _status(src, job, transcript)
        interp = src["interpretation"] or {}
        out["parked"] = interp.get("parked") or []
        out["documents"] = interp.get("documents") or []
        by_id = {r["id"]: r for r in rows}
        ordered = [by_id[d] for d in src["draft_ids"] or [] if d in by_id]
        out["recorded"] = [_recorded(r) for r in ordered if r["status"] == "committed" and r["receipt_ref"]]
        out["drafts"] = [_open_draft(r) for r in ordered if not (r["status"] == "committed" and r["receipt_ref"])]
        return out


async def current_conversation(engine: AsyncEngine, actor: Actor, workspace_id: UUID) -> dict[str, Any]:
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        row = await fetch_one(conn, "SELECT id FROM conversation WHERE actor_user_id = :uid", {"uid": actor.user_id})
        return {"conversation_id": str(row["id"]) if row else None}


async def conversation_events(
    engine: AsyncEngine, actor: Actor, workspace_id: UUID, conversation_id: UUID, cursor: str | None
) -> dict[str, Any]:
    after = 0
    if cursor:
        if not cursor.isdigit() or len(cursor) > 18:
            raise validation({"cursor": "Invalid cursor."})
        after = int(cursor)
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        conv = await fetch_one(conn, "SELECT id FROM conversation WHERE id = :id", {"id": conversation_id})
        if conv is None:
            raise not_found("Conversation")
        rows = await fetch_all(
            conn,
            "SELECT * FROM conversation_event WHERE conversation_id = :id AND seq > :after ORDER BY seq LIMIT :n",
            {"id": conversation_id, "after": after, "n": EVENT_PAGE},
        )
    items = [
        {
            "id": str(r["id"]),
            "seq": str(r["seq"]),
            "kind": r["kind"],
            "source_id": str(r["source_message_id"]) if r["source_message_id"] else None,
            "body": r["body"],
            "created_at": iso_z(r["created_at"]),
        }
        for r in rows
    ]
    return {"items": items, "next_cursor": items[-1]["seq"] if items else (cursor or "0")}
