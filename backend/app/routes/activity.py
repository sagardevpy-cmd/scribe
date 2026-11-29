from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Query

from app.activity.queries import DEFAULT_LIMIT, KINDS, MAX_LIMIT, CursorError, Scope, activity_feed, decode_cursor
from app.context import workspace_transaction
from app.db import fetch_one
from app.deps import ActorDep, EngineDep, as_uuid
from app.domain.values import today_kolkata
from app.errors import not_found, validation

router = APIRouter(prefix="/api")


def _opt_uuid(value: str | None, field: str, errors: dict[str, str]) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(value)
    except ValueError:
        errors[field] = "Invalid id."
        return None


@router.get("/workspaces/{workspace_id}/activity")
async def get_activity(
    workspace_id: str,
    engine: EngineDep,
    actor: ActorDep,
    date_: str | None = Query(None, alias="date"),
    kind: str | None = Query(None),
    lot_id: str | None = Query(None),
    party_id: str | None = Query(None),
    limit: str | None = Query(None),
    cursor: str | None = Query(None, max_length=512),
) -> dict:
    ws = as_uuid(workspace_id, "Business")
    errors: dict[str, str] = {}
    lot = _opt_uuid(lot_id, "lot_id", errors)
    party = _opt_uuid(party_id, "party_id", errors)
    # A lot/party history spans all dates unless a date is given; the plain feed defaults to today.
    d: date | None = None if (lot_id or party_id) else today_kolkata()
    if date_ is not None:
        try:
            d = date.fromisoformat(date_)
        except ValueError:
            errors["date"] = "Use YYYY-MM-DD."
    if kind is not None and kind not in KINDS:
        errors["kind"] = f"Use one of: {', '.join(KINDS)}."
    n = DEFAULT_LIMIT
    if limit is not None:
        n = int(limit) if limit.isdigit() else 0
        if not 1 <= n <= MAX_LIMIT:
            errors["limit"] = f"Use a number from 1 to {MAX_LIMIT}."
    key = None
    if cursor:
        try:
            key = decode_cursor(cursor)
        except CursorError:
            errors["cursor"] = "Invalid cursor."
    if errors:
        raise validation(errors)
    async with workspace_transaction(engine, actor, ws, capability="view_reports") as (conn, _):
        if (
            lot is not None
            and await fetch_one(conn, "SELECT 1 FROM lot WHERE id = :id AND workspace_id = :ws", {"id": lot, "ws": ws})
            is None
        ):
            raise not_found("Lot")
        if (
            party is not None
            and await fetch_one(
                conn, "SELECT 1 FROM party WHERE id = :id AND workspace_id = :ws", {"id": party, "ws": ws}
            )
            is None
        ):
            raise not_found("Party")
        scope = Scope(ws=ws, day=d, lot_id=lot, party_id=party, cursor=key, limit=n)
        out = await activity_feed(conn, scope, kind=kind)
        out["excludes_drafts"] = True
        return out
