from __future__ import annotations

import re
import uuid
from datetime import time
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.context import audit, init_ref_counters, workspace_transaction
from app.db import execute, fetch_one, jsonb, set_scope
from app.domain.capabilities import capabilities_for
from app.domain.values import (
    LANGUAGES,
    UNITS,
    ValueProblem,
    dec_str,
    iso_z,
    parse_percent,
    parse_rupee_rate,
)
from app.errors import AppError, conflict, forbidden, validation
from app.identity import Actor

CONFIGURATIONS = ("commission_agent", "independent_broker")
COMMISSION_PAYERS = ("farmer", "buyer", "both", "none")
SIDE_PAYERS = ("farmer", "buyer")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _check_keys(raw: dict[str, Any], allowed: set[str], prefix: str, errors: dict[str, str]) -> None:
    for key in raw:
        if key not in allowed:
            errors[f"{prefix}.{key}"] = "Unknown field."


def validate_charges(raw: Any, prefix: str = "charges", *, partial: bool = False) -> dict[str, Any]:
    errors: dict[str, str] = {}
    if not isinstance(raw, dict):
        raise validation({prefix: "Choose commission, labour and transport charges explicitly."})
    _check_keys(raw, {"commission", "labour", "transport"}, prefix, errors)
    out: dict[str, Any] = {}

    def block(name: str) -> dict[str, Any] | None:
        value = raw.get(name)
        if value is None:
            if not partial:
                errors[f"{prefix}.{name}"] = f"Choose the {name} rule explicitly (choose none if there is no charge)."
            return None
        if not isinstance(value, dict):
            errors[f"{prefix}.{name}"] = "Must be an object."
            return None
        return value

    if (c := block("commission")) is not None:
        p = f"{prefix}.commission"
        _check_keys(c, {"payer", "farmer_percent", "buyer_percent"}, p, errors)
        payer = c.get("payer")
        if payer not in COMMISSION_PAYERS:
            errors[f"{p}.payer"] = "Choose farmer, buyer, both or none."
        percents = {}
        for side in ("farmer", "buyer"):
            key = f"{side}_percent"
            if key not in c or c[key] is None:
                errors[f"{p}.{key}"] = "Enter the percent explicitly (0 is allowed)."
                continue
            try:
                percents[side] = parse_percent(c[key], "Percent")
            except ValueProblem as exc:
                errors[f"{p}.{key}"] = str(exc)
        if payer in COMMISSION_PAYERS and len(percents) == 2:
            for side in ("farmer", "buyer"):
                pays = payer == "both" or payer == side
                if not pays and percents[side] != 0:
                    errors[f"{p}.{side}_percent"] = f"Must be 0 because the {side} does not pay commission."
            out["commission"] = {
                "payer": payer,
                "farmer_percent": dec_str(percents["farmer"]),
                "buyer_percent": dec_str(percents["buyer"]),
            }

    if (lab := block("labour")) is not None:
        p = f"{prefix}.labour"
        _check_keys(lab, {"basis", "payer", "rate_rupees", "unit"}, p, errors)
        basis = lab.get("basis")
        if basis not in ("none", "per_unit", "flat_per_lot"):
            errors[f"{p}.basis"] = "Choose none, per_unit or flat_per_lot."
        elif basis == "none":
            for key in ("rate_rupees", "unit"):
                if lab.get(key) not in (None, ""):
                    errors[f"{p}.{key}"] = "Not used when there is no labour charge."
            out["labour"] = {"basis": "none", "payer": None, "rate_rupees": None, "unit": None}
        else:
            payer = lab.get("payer")
            if payer not in SIDE_PAYERS:
                errors[f"{p}.payer"] = "Choose who pays labour: farmer or buyer."
            entry: dict[str, Any] = {"basis": basis, "payer": payer, "rate_rupees": None, "unit": None}
            if basis == "per_unit":
                try:
                    entry["rate_rupees"] = format(parse_rupee_rate(lab.get("rate_rupees"), "Labour rate"), "f")
                except ValueProblem as exc:
                    errors[f"{p}.rate_rupees"] = str(exc)
                if lab.get("unit") not in UNITS:
                    errors[f"{p}.unit"] = "Choose the unit the labour rate applies to."
                else:
                    entry["unit"] = lab["unit"]
            else:
                for key in ("rate_rupees", "unit"):
                    if lab.get(key) not in (None, ""):
                        errors[f"{p}.{key}"] = "Flat labour is confirmed per lot; no rate or unit is stored."
            out["labour"] = entry

    if (tr := block("transport")) is not None:
        p = f"{prefix}.transport"
        _check_keys(tr, {"basis", "payer"}, p, errors)
        basis = tr.get("basis")
        if basis not in ("none", "per_lot_confirmed"):
            errors[f"{p}.basis"] = "Choose none or per_lot_confirmed."
        elif basis == "none":
            out["transport"] = {"basis": "none", "payer": None}
        else:
            payer = tr.get("payer")
            if payer not in SIDE_PAYERS:
                errors[f"{p}.payer"] = "Choose who pays transport: farmer or buyer."
            out["transport"] = {"basis": basis, "payer": payer}

    if errors:
        raise validation(errors)
    return out


def _text(raw: dict[str, Any], key: str, errors: dict[str, str], *, required: bool, max_len: int) -> str | None:
    value = raw.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            errors[key] = "Required."
        return None
    if not isinstance(value, str):
        errors[key] = "Must be text."
        return None
    value = value.strip()
    if len(value) > max_len:
        errors[key] = f"At most {max_len} characters."
    return value


def _reminder(raw: dict[str, Any], errors: dict[str, str]) -> time | None:
    value = raw.get("day_close_reminder_time")
    if value is None:
        return None
    if not isinstance(value, str) or not _TIME.match(value):
        errors["day_close_reminder_time"] = "Use 24-hour HH:MM, for example 20:00."
        return None
    h, m = value.split(":")
    return time(int(h), int(m))


def workspace_out(row: dict[str, Any]) -> dict[str, Any]:
    reminder = row["day_close_reminder_time"]
    return {
        "id": str(row["id"]),
        "business_name": row["business_name"],
        "mandi_city": row["mandi_city"],
        "shop_ref": row["shop_ref"],
        "configuration": row["configuration"],
        "timezone": row["timezone"],
        "preferred_language": row["preferred_language"],
        "day_close_reminder_time": reminder.strftime("%H:%M") if reminder else None,
        "charges": row["charges"],
        "setup_status": row["setup_status"],
        "is_sample": row["is_sample"],
        "settings_version": row["settings_version"],
        "created_at": iso_z(row["created_at"]),
    }


CREATE_KEYS = {
    "business_name",
    "mandi_city",
    "shop_ref",
    "configuration",
    "preferred_language",
    "day_close_reminder_time",
    "charges",
}


def validate_create(raw: dict[str, Any]) -> dict[str, Any]:
    errors: dict[str, str] = {}
    for key in raw:
        if key not in CREATE_KEYS:
            errors[key] = "Unknown field."
    out = {
        "business_name": _text(raw, "business_name", errors, required=True, max_len=120),
        "mandi_city": _text(raw, "mandi_city", errors, required=True, max_len=120),
        "shop_ref": _text(raw, "shop_ref", errors, required=False, max_len=60),
        "day_close_reminder_time": _reminder(raw, errors),
    }
    if raw.get("configuration") not in CONFIGURATIONS:
        errors["configuration"] = "Choose commission_agent or independent_broker."
    out["configuration"] = raw.get("configuration")
    if raw.get("preferred_language") not in LANGUAGES:
        errors["preferred_language"] = "Choose one of: " + ", ".join(LANGUAGES) + "."
    out["preferred_language"] = raw.get("preferred_language")
    try:
        out["charges"] = validate_charges(raw.get("charges"))
    except AppError as exc:
        errors.update(exc.details.get("fields", {}))
    if errors:
        raise validation(errors)
    return out


async def insert_workspace(conn: AsyncConnection, user_id: UUID, data: dict[str, Any], *, is_sample: bool) -> UUID:
    workspace_id = uuid.uuid4()
    await set_scope(conn, workspace_id=workspace_id, user_id=user_id)
    await execute(
        conn,
        """
        INSERT INTO workspace (id, business_name, mandi_city, shop_ref, configuration, preferred_language,
                               day_close_reminder_time, charges, is_sample, created_by)
        VALUES (:id, :name, :city, :shop, :cfg, :lang, :rem, CAST(:charges AS jsonb), :sample, :uid)
        """,
        {
            "id": workspace_id,
            "name": data["business_name"],
            "city": data["mandi_city"],
            "shop": data["shop_ref"],
            "cfg": data["configuration"],
            "lang": data["preferred_language"],
            "rem": data["day_close_reminder_time"],
            "charges": jsonb(data["charges"]),
            "sample": is_sample,
            "uid": user_id,
        },
    )
    await execute(
        conn,
        """
        INSERT INTO membership (workspace_id, id, user_id, role_preset, capabilities, status)
        VALUES (:ws, :id, :uid, 'owner', :caps, 'active')
        """,
        {"ws": workspace_id, "id": uuid.uuid4(), "uid": user_id, "caps": capabilities_for("owner")},
    )
    await init_ref_counters(conn, workspace_id)
    await audit(conn, workspace_id, user_id, "workspace.created", "workspace", workspace_id, after=data)
    return workspace_id


async def load_workspace(conn: AsyncConnection, workspace_id: UUID) -> dict[str, Any]:
    row = await fetch_one(conn, "SELECT * FROM workspace WHERE id = :id", {"id": workspace_id})
    if row is None:
        raise AppError(404, "not_found", "Business not found.")
    return row


async def create_workspace(engine: AsyncEngine, actor: Actor, raw: dict[str, Any]) -> dict[str, Any]:
    if actor.is_sample:
        raise forbidden("Sample sessions cannot create real businesses. Verify your phone to set one up.")
    data = validate_create(raw)
    async with engine.begin() as conn:
        workspace_id = await insert_workspace(conn, actor.user_id, data, is_sample=False)
        return workspace_out(await load_workspace(conn, workspace_id))


async def get_workspace(engine: AsyncEngine, actor: Actor, workspace_id: UUID) -> dict[str, Any]:
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        return workspace_out(await load_workspace(conn, workspace_id))


PATCH_KEYS = {
    "expected_settings_version",
    "business_name",
    "mandi_city",
    "shop_ref",
    "preferred_language",
    "day_close_reminder_time",
    "charges",
}


async def patch_settings(engine: AsyncEngine, actor: Actor, workspace_id: UUID, raw: dict[str, Any]) -> dict[str, Any]:
    errors: dict[str, str] = {}
    for key in raw:
        if key not in PATCH_KEYS:
            errors[key] = "This setting cannot be changed here."
    expected = raw.get("expected_settings_version")
    if not isinstance(expected, int) or isinstance(expected, bool):
        errors["expected_settings_version"] = "Required."
    updates: dict[str, Any] = {}
    if "business_name" in raw:
        updates["business_name"] = _text(raw, "business_name", errors, required=True, max_len=120)
    if "mandi_city" in raw:
        updates["mandi_city"] = _text(raw, "mandi_city", errors, required=True, max_len=120)
    if "shop_ref" in raw:
        updates["shop_ref"] = _text(raw, "shop_ref", errors, required=False, max_len=60)
    if "preferred_language" in raw:
        if raw["preferred_language"] not in LANGUAGES:
            errors["preferred_language"] = "Choose one of: " + ", ".join(LANGUAGES) + "."
        updates["preferred_language"] = raw["preferred_language"]
    if "day_close_reminder_time" in raw:
        updates["day_close_reminder_time"] = _reminder(raw, errors)
    charges_patch = None
    if "charges" in raw:
        try:
            charges_patch = validate_charges(raw["charges"], partial=True)
        except AppError as exc:
            errors.update(exc.details.get("fields", {}))
    if errors:
        raise validation(errors)

    async with workspace_transaction(engine, actor, workspace_id, capability="manage_settings") as (conn, ctx):
        current = await fetch_one(conn, "SELECT * FROM workspace WHERE id = :id FOR UPDATE", {"id": workspace_id})
        assert current is not None
        if current["settings_version"] != expected:
            raise conflict(
                "stale_revision",
                "Settings were changed by someone else. Reload and try again.",
                {"current_settings_version": current["settings_version"]},
            )
        before = workspace_out(current)
        charges = dict(current["charges"])
        if charges_patch:
            charges.update(charges_patch)
        await execute(
            conn,
            """
            UPDATE workspace SET business_name = :name, mandi_city = :city, shop_ref = :shop,
                   preferred_language = :lang, day_close_reminder_time = :rem, charges = CAST(:charges AS jsonb),
                   settings_version = settings_version + 1, updated_at = now()
            WHERE id = :id
            """,
            {
                "id": workspace_id,
                "name": updates.get("business_name", current["business_name"]),
                "city": updates.get("mandi_city", current["mandi_city"]),
                "shop": updates.get("shop_ref", current["shop_ref"]),
                "lang": updates.get("preferred_language", current["preferred_language"]),
                "rem": updates.get("day_close_reminder_time", current["day_close_reminder_time"]),
                "charges": jsonb(charges),
            },
        )
        after = workspace_out(await load_workspace(conn, workspace_id))
        await audit(
            conn,
            ctx,
            actor.user_id,
            "workspace.settings_updated",
            "workspace",
            workspace_id,
            before=before,
            after=after,
        )
        return after
