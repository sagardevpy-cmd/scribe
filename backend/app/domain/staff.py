from __future__ import annotations

import secrets
import uuid
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.config import Settings
from app.context import audit, workspace_transaction
from app.db import execute, fetch_all, fetch_one, set_local, set_scope
from app.domain.capabilities import ROLE_PRESETS, capabilities_for
from app.domain.values import iso_z, utcnow
from app.errors import AppError, conflict, not_found, validation
from app.identity import Actor, normalize_phone, public_users, token_hash
from app.passwords import normalize_email

INVITE_TTL = timedelta(days=7)


async def create_invite(
    engine: AsyncEngine, settings: Settings, actor: Actor, workspace_id: UUID, body: dict[str, Any]
) -> dict[str, Any]:
    errors: dict[str, str] = {}
    role = body.get("role_preset")
    if role not in ROLE_PRESETS:
        errors["role_preset"] = "Choose owner, sales, payments or trusted."
    email: str | None = None
    phone: str | None = None
    raw_email, raw_phone = body.get("email"), body.get("phone")
    if raw_email is not None and raw_phone is not None:
        errors["email"] = "Invite by email or by phone, not both."
    elif raw_phone is not None and settings.phone_otp_enabled:
        try:
            phone = normalize_phone(raw_phone if isinstance(raw_phone, str) else "")
        except AppError as exc:
            errors.update(exc.details.get("fields", {}))
    else:
        email = normalize_email(raw_email)
        if email is None:
            errors["email"] = "Enter the staff member's email address, for example name@example.com."
    if errors:
        raise validation(errors)
    token = secrets.token_urlsafe(32)
    invite_id = uuid.uuid4()
    expires = utcnow() + INVITE_TTL
    async with workspace_transaction(engine, actor, workspace_id, capability="manage_staff") as (conn, ctx):
        if ctx.is_sample:
            raise validation({"email" if email else "phone": "Sample businesses cannot invite real staff."})
        await execute(
            conn,
            """
            INSERT INTO invite (workspace_id, id, intended_phone, intended_email, role_preset, token_hash,
                                expires_at, created_by)
            VALUES (:ws, :id, :phone, :email, :role, :hash, :exp, :by)
            """,
            {
                "ws": workspace_id,
                "id": invite_id,
                "phone": phone,
                "email": email,
                "role": role,
                "hash": token_hash(token),
                "exp": expires,
                "by": actor.user_id,
            },
        )
        await audit(
            conn,
            ctx,
            actor.user_id,
            "invite.created",
            "invite",
            invite_id,
            after={"role_preset": role, "expires_at": iso_z(expires)},
        )
    return {
        "invite_id": str(invite_id),
        "token": token,
        "invite_url": f"{settings.app_base_url.rstrip('/')}/invite/{token}",
        "expires_at": iso_z(expires),
    }


async def accept_invite(engine: AsyncEngine, actor: Actor, token: str) -> None:
    email = actor.email.lower() if actor.email else None
    if actor.is_sample or not (actor.phone or email) or not token or len(token) > 200:
        raise not_found("Invite")
    async with engine.begin() as conn:
        await set_scope(conn, workspace_id=None, user_id=actor.user_id)
        # The invite is visible only when its intended phone/email equals the caller's verified phone/account email.
        await set_local(conn, "app.verified_phone", actor.phone or "")
        await set_local(conn, "app.verified_email", email or "")
        inv = await fetch_one(conn, "SELECT * FROM invite WHERE token_hash = :h", {"h": token_hash(token)})
        await set_local(conn, "app.verified_phone", "")
        await set_local(conn, "app.verified_email", "")
        if (
            inv is None
            or not (
                (inv["intended_email"] is not None and inv["intended_email"] == email)
                or (inv["intended_phone"] is not None and inv["intended_phone"] == actor.phone)
            )
            or inv["accepted_at"] is not None
            or inv["revoked_at"] is not None
            or inv["expires_at"] <= utcnow()
        ):
            raise not_found("Invite")
        ws = inv["workspace_id"]
        await set_scope(conn, workspace_id=ws, user_id=actor.user_id)
        ws_row = await fetch_one(conn, "SELECT is_sample FROM workspace WHERE id = :id", {"id": ws})
        if ws_row is None or ws_row["is_sample"]:
            raise not_found("Invite")
        locked = await fetch_one(
            conn, "SELECT id FROM invite WHERE id = :id AND accepted_at IS NULL FOR UPDATE", {"id": inv["id"]}
        )
        if locked is None:
            raise not_found("Invite")
        existing = await fetch_one(
            conn,
            "SELECT id FROM membership WHERE workspace_id = :ws AND user_id = :uid FOR UPDATE",
            {"ws": ws, "uid": actor.user_id},
        )
        caps = capabilities_for(inv["role_preset"])
        if existing:
            await execute(
                conn,
                "UPDATE membership SET role_preset = :role, capabilities = :caps, status = 'active', "
                "revoked_at = NULL, updated_at = now() WHERE id = :id",
                {"role": inv["role_preset"], "caps": caps, "id": existing["id"]},
            )
            membership_id = existing["id"]
        else:
            membership_id = uuid.uuid4()
            await execute(
                conn,
                "INSERT INTO membership (workspace_id, id, user_id, role_preset, capabilities, status) "
                "VALUES (:ws, :id, :uid, :role, :caps, 'active')",
                {"ws": ws, "id": membership_id, "uid": actor.user_id, "role": inv["role_preset"], "caps": caps},
            )
        await execute(
            conn,
            "UPDATE invite SET accepted_at = now(), accepted_by = :uid WHERE id = :id",
            {"uid": actor.user_id, "id": inv["id"]},
        )
        await audit(
            conn,
            ws,
            actor.user_id,
            "invite.accepted",
            "membership",
            membership_id,
            after={"role_preset": inv["role_preset"], "invite_id": str(inv["id"])},
        )


def _membership_out(row: dict[str, Any], users: dict[UUID, dict[str, Any]]) -> dict[str, Any]:
    return {
        "membership_id": str(row["id"]),
        "user": users.get(
            row["user_id"],
            {"id": str(row["user_id"]), "display_name": None, "phone_masked": None, "email_masked": None},
        ),
        "role_preset": row["role_preset"],
        "status": row["status"],
        "created_at": iso_z(row["created_at"]),
    }


async def list_memberships(engine: AsyncEngine, actor: Actor, workspace_id: UUID) -> dict[str, Any]:
    async with workspace_transaction(engine, actor, workspace_id, capability="manage_staff") as (conn, _):
        rows = await fetch_all(
            conn, "SELECT * FROM membership WHERE workspace_id = :ws ORDER BY created_at", {"ws": workspace_id}
        )
        users = await public_users(conn, [r["user_id"] for r in rows])
        return {"items": [_membership_out(r, users) for r in rows]}


async def _active_owner_count(conn: AsyncConnection, workspace_id: UUID) -> int:
    rows = await fetch_all(
        conn,
        "SELECT id FROM membership WHERE workspace_id = :ws AND role_preset = 'owner' AND status = 'active' FOR UPDATE",
        {"ws": workspace_id},
    )
    return len(rows)


async def patch_membership(
    engine: AsyncEngine, actor: Actor, workspace_id: UUID, membership_id: UUID, body: dict[str, Any]
) -> dict[str, Any]:
    errors: dict[str, str] = {}
    for key in body:
        if key not in ("role_preset", "status"):
            errors[key] = "Unknown field."
    role = body.get("role_preset")
    status = body.get("status")
    if role is not None and role not in ROLE_PRESETS:
        errors["role_preset"] = "Choose owner, sales, payments or trusted."
    if status is not None and status != "revoked":
        errors["status"] = "Only revoked is accepted."
    if role is None and status is None:
        errors["request"] = "Change role_preset or status."
    if errors:
        raise validation(errors)
    async with workspace_transaction(engine, actor, workspace_id, capability="manage_staff") as (conn, ctx):
        # Serializes with in-flight confirmations, which hold this row FOR SHARE.
        row = await fetch_one(
            conn,
            "SELECT * FROM membership WHERE id = :id AND workspace_id = :ws FOR UPDATE",
            {"id": membership_id, "ws": workspace_id},
        )
        if row is None:
            raise not_found("Membership")
        before = {"role_preset": row["role_preset"], "status": row["status"]}
        new_role = role or row["role_preset"]
        new_status = status or row["status"]
        if (
            row["role_preset"] == "owner"
            and row["status"] == "active"
            and (new_status == "revoked" or new_role != "owner")
        ) and await _active_owner_count(conn, workspace_id) <= 1:
            raise conflict("last_owner", "A business must keep at least one active owner.")
        await execute(
            conn,
            """
            UPDATE membership SET role_preset = :role, capabilities = :caps, status = :status,
                   revoked_at = CASE WHEN :status = 'revoked' THEN coalesce(revoked_at, now()) ELSE revoked_at END,
                   updated_at = now()
            WHERE id = :id
            """,
            {"role": new_role, "caps": capabilities_for(new_role), "status": new_status, "id": membership_id},
        )
        after = {"role_preset": new_role, "status": new_status}
        await audit(
            conn, ctx, actor.user_id, "membership.updated", "membership", membership_id, before=before, after=after
        )
        updated = await fetch_one(conn, "SELECT * FROM membership WHERE id = :id", {"id": membership_id})
        assert updated is not None
        users = await public_users(conn, [updated["user_id"]])
        return _membership_out(updated, users)
