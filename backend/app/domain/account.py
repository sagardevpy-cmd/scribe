from __future__ import annotations

from datetime import time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.db import fetch_all, set_scope
from app.domain.parties import insert_party
from app.domain.workspaces import insert_workspace
from app.identity import Actor, check_rate_limit, create_sample_user, create_session
from app.sms import mask_phone

SAMPLE_WORKSPACE = {
    "business_name": "Sample Mandi Traders (fictional)",
    "mandi_city": "Sample Mandi (fictional)",
    "shop_ref": "Sample shop 1",
    "configuration": "commission_agent",
    "preferred_language": "hi",
    "day_close_reminder_time": time(20, 0),
    "charges": {
        "commission": {"payer": "farmer", "farmer_percent": "6", "buyer_percent": "0"},
        "labour": {"basis": "per_unit", "payer": "farmer", "rate_rupees": "5.00", "unit": "crate"},
        "transport": {"basis": "per_lot_confirmed", "payer": "farmer"},
    },
}

SAMPLE_PARTIES = (
    {
        "display_name": "Ramesh Kumar",
        "original_script_name": "रमेश कुमार",
        "roles": ["farmer"],
        "locality": "Baldi village (fictional)",
        "description": None,
        "phone": None,
        "aliases": ["Ramesh"],
    },
    {
        "display_name": "Suresh Patel",
        "original_script_name": "सुरेश पटेल",
        "roles": ["farmer"],
        "locality": "Rampur (fictional)",
        "description": None,
        "phone": None,
        "aliases": [],
    },
    {
        "display_name": "Salim Traders",
        "original_script_name": "सलीम ट्रेडर्स",
        "roles": ["buyer"],
        "locality": None,
        "description": "Fictional buyer shop 12",
        "phone": None,
        "aliases": ["Salim bhai"],
    },
)


async def build_me(engine: AsyncEngine, actor: Actor) -> dict[str, Any]:
    async with engine.begin() as conn:
        await set_scope(conn, workspace_id=None, user_id=actor.user_id)
        rows = await fetch_all(
            conn,
            """
            SELECT m.id, m.workspace_id, w.business_name, m.role_preset, m.capabilities, w.is_sample
            FROM membership m JOIN workspace w ON w.id = m.workspace_id
            WHERE m.user_id = :uid AND m.status = 'active' AND w.is_sample = :sample
            ORDER BY m.created_at
            """,
            {"uid": actor.user_id, "sample": actor.is_sample},
        )
    return {
        "user": {
            "id": str(actor.user_id),
            "display_name": actor.display_name,
            "phone_masked": mask_phone(actor.phone) if actor.phone else None,
            "email": actor.email,
            "preferred_language": actor.preferred_language,
            "is_sample": actor.is_sample,
        },
        "memberships": [
            {
                "membership_id": str(r["id"]),
                "workspace_id": str(r["workspace_id"]),
                "workspace_name": r["business_name"],
                "role_preset": r["role_preset"],
                "capabilities": list(r["capabilities"]),
                "is_sample": r["is_sample"],
            }
            for r in rows
        ],
    }


async def start_sample_session(engine: AsyncEngine, settings: Settings, client_ip: str) -> str:
    async with engine.begin() as conn:
        await check_rate_limit(conn, settings, "sample_ip", client_ip, settings.sample_ip_hourly_limit)
        user_id = await create_sample_user(conn)
        token = await create_session(conn, settings, user_id)
        workspace_id = await insert_workspace(conn, user_id, SAMPLE_WORKSPACE, is_sample=True)
        for party in SAMPLE_PARTIES:
            await insert_party(conn, workspace_id, party, user_id)
    return token
