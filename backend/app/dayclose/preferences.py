from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine

from app.db import execute, fetch_one, set_scope
from app.domain.values import LANGUAGES
from app.errors import validation
from app.identity import Actor

KEYS = {"preferred_language", "notify_in_app", "notify_whatsapp", "display_name"}


async def _load(conn: Any, actor: Actor) -> dict[str, Any]:
    row = await fetch_one(
        conn,
        """
        SELECT u.preferred_language, u.display_name, coalesce(p.notify_in_app, true) AS notify_in_app,
               coalesce(p.notify_whatsapp, false) AS notify_whatsapp
        FROM app_user u LEFT JOIN user_preference p ON p.user_id = u.id WHERE u.id = :uid
        """,
        {"uid": actor.user_id},
    )
    assert row is not None
    return dict(row)


def _present(prefs: dict[str, Any], whatsapp_available: bool) -> dict[str, Any]:
    # D39: with the channel off the stored WhatsApp toggle is kept but reported as off.
    out = {**prefs, "whatsapp_available": whatsapp_available}
    if not whatsapp_available:
        out["notify_whatsapp"] = False
    return out


async def get_preferences(engine: AsyncEngine, actor: Actor, *, whatsapp_available: bool) -> dict[str, Any]:
    async with engine.begin() as conn:
        await set_scope(conn, workspace_id=None, user_id=actor.user_id)
        return _present(await _load(conn, actor), whatsapp_available)


async def patch_preferences(
    engine: AsyncEngine, actor: Actor, body: dict[str, Any], *, whatsapp_available: bool
) -> dict[str, Any]:
    """User-level preferences; independent of any business authority. A WhatsApp toggle is ignored while the
    channel is disabled (validated, never stored)."""
    errors: dict[str, str] = {}
    for key in body:
        if key not in KEYS:
            errors[key] = "Unknown field."
    lang = body.get("preferred_language")
    if "preferred_language" in body and lang is not None and lang not in LANGUAGES:
        errors["preferred_language"] = "Choose one of: " + ", ".join(LANGUAGES) + "."
    for flag in ("notify_in_app", "notify_whatsapp"):
        if flag in body and not isinstance(body[flag], bool):
            errors[flag] = "Use true or false."
    name = body.get("display_name")
    if "display_name" in body and name is not None and (not isinstance(name, str) or not 1 <= len(name.strip()) <= 80):
        errors["display_name"] = "Use 1 to 80 characters."
    if not body:
        errors["request"] = "Nothing to change."
    if errors:
        raise validation(errors)
    async with engine.begin() as conn:
        await set_scope(conn, workspace_id=None, user_id=actor.user_id)
        if "preferred_language" in body:
            await execute(
                conn, "UPDATE app_user SET preferred_language = :l WHERE id = :uid", {"l": lang, "uid": actor.user_id}
            )
        if "display_name" in body:
            await execute(
                conn,
                "UPDATE app_user SET display_name = :n WHERE id = :uid",
                {"n": name.strip() if isinstance(name, str) else None, "uid": actor.user_id},
            )
        if "notify_in_app" in body or ("notify_whatsapp" in body and whatsapp_available):
            current = await _load(conn, actor)
            await execute(
                conn,
                """
                INSERT INTO user_preference (user_id, notify_in_app, notify_whatsapp) VALUES (:uid, :a, :w)
                ON CONFLICT (user_id) DO UPDATE SET notify_in_app = :a, notify_whatsapp = :w, updated_at = now()
                """,
                {
                    "uid": actor.user_id,
                    "a": body.get("notify_in_app", current["notify_in_app"]),
                    "w": body["notify_whatsapp"]
                    if whatsapp_available and "notify_whatsapp" in body
                    else current["notify_whatsapp"],
                },
            )
        return _present(await _load(conn, actor), whatsapp_available)
