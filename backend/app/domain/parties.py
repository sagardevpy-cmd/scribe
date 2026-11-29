from __future__ import annotations

import re
import uuid
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.context import next_ref
from app.db import execute, fetch_all, fetch_one
from app.domain.normalize import like_escape, normalize_text, phone_digits
from app.domain.values import iso_z, paise_str
from app.errors import validation

ROLES = ("farmer", "buyer")
_PHONE_OK = re.compile(r"^\+?[\d\s\-()]{7,20}$")
PARTY_KEYS = {"display_name", "original_script_name", "roles", "locality", "description", "phone", "aliases"}


def _opt_text(raw: dict[str, Any], key: str, errors: dict[str, str], max_len: int) -> str | None:
    value = raw.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        errors[key] = "Must be text."
        return None
    value = value.strip()
    if len(value) > max_len:
        errors[key] = f"At most {max_len} characters."
    return value or None


def validate_party_payload(raw: dict[str, Any]) -> dict[str, Any]:
    errors: dict[str, str] = {}
    for key in raw:
        if key not in PARTY_KEYS:
            errors[key] = "Unknown field."
    name = _opt_text(raw, "display_name", errors, 120)
    if not name:
        errors.setdefault("display_name", "Enter the name.")
    roles = raw.get("roles")
    clean_roles: list[str] = []
    if not isinstance(roles, list) or not roles:
        errors["roles"] = "Choose farmer, buyer or both."
    else:
        for r in roles:
            if r not in ROLES:
                errors["roles"] = "Roles must be farmer and/or buyer."
            elif r not in clean_roles:
                clean_roles.append(r)
    phone = _opt_text(raw, "phone", errors, 20)
    if phone and (not _PHONE_OK.match(phone) or not 7 <= len(phone_digits(phone)) <= 15):
        errors["phone"] = "Enter a valid phone number or leave it empty."
    aliases_raw = raw.get("aliases") or []
    aliases: list[str] = []
    if not isinstance(aliases_raw, list) or len(aliases_raw) > 10:
        errors["aliases"] = "Up to 10 aliases as text."
    else:
        for a in aliases_raw:
            if not isinstance(a, str) or not a.strip() or len(a.strip()) > 120:
                errors["aliases"] = "Each alias must be non-empty text of at most 120 characters."
            elif a.strip() not in aliases:
                aliases.append(a.strip())
    out = {
        "display_name": name,
        "original_script_name": _opt_text(raw, "original_script_name", errors, 120),
        "roles": clean_roles,
        "locality": _opt_text(raw, "locality", errors, 120),
        "description": _opt_text(raw, "description", errors, 300),
        "phone": phone,
        "aliases": aliases,
    }
    if errors:
        raise validation(errors)
    return out


async def load_parties(conn: AsyncConnection, ids: list[UUID]) -> dict[UUID, dict[str, Any]]:
    if not ids:
        return {}
    rows = await fetch_all(conn, "SELECT * FROM party WHERE id = ANY(:ids)", {"ids": list(ids)})
    roles = await fetch_all(
        conn,
        "SELECT party_id, role FROM party_role WHERE party_id = ANY(:ids) ORDER BY created_at, role",
        {"ids": list(ids)},
    )
    aliases = await fetch_all(
        conn,
        "SELECT party_id, alias FROM party_alias WHERE party_id = ANY(:ids) ORDER BY created_at, alias",
        {"ids": list(ids)},
    )
    out: dict[UUID, dict[str, Any]] = {}
    for r in rows:
        out[r["id"]] = {
            "id": str(r["id"]),
            "short_ref": r["short_ref"],
            "display_name": r["display_name"],
            "original_script_name": r["original_script_name"],
            "roles": [],
            "locality": r["locality"],
            "description": r["description"],
            "phone": r["phone"],
            "aliases": [],
            "version": r["version"],
            "created_at": iso_z(r["created_at"]),
        }
    for r in roles:
        if r["party_id"] in out:
            out[r["party_id"]]["roles"].append(r["role"])
    for r in aliases:
        if r["party_id"] in out:
            out[r["party_id"]]["aliases"].append(r["alias"])
    for p in out.values():
        p["roles"].sort(key=ROLES.index)
    return out


async def load_party(conn: AsyncConnection, party_id: UUID) -> dict[str, Any] | None:
    return (await load_parties(conn, [party_id])).get(party_id)


async def search_parties(conn: AsyncConnection, q: str | None, role: str | None, limit: int = 50) -> list[dict]:
    params: dict[str, Any] = {"limit": limit}
    where = ["TRUE"]
    if role:
        where.append("EXISTS (SELECT 1 FROM party_role pr WHERE pr.party_id = p.id AND pr.role = :role)")
        params["role"] = role
    norm = normalize_text(q)
    if norm:
        params["pat"] = f"%{like_escape(norm)}%"
        params["refpat"] = f"%{like_escape((q or '').strip().lower())}%"
        clauses = [
            "p.normalized_name LIKE :pat",
            "p.normalized_original LIKE :pat",
            "p.normalized_locality LIKE :pat",
            "lower(p.short_ref) LIKE :refpat",
            "EXISTS (SELECT 1 FROM party_alias a WHERE a.party_id = p.id AND a.normalized LIKE :pat)",
        ]
        digits = re.sub(r"\D", "", q or "")
        if len(digits) >= 3:
            params["digits"] = f"%{digits}%"
            clauses.append("p.phone_digits LIKE :digits")
        where.append("(" + " OR ".join(clauses) + ")")
    rows = await fetch_all(
        conn,
        f"SELECT p.id FROM party p WHERE {' AND '.join(where)} ORDER BY p.normalized_name, p.short_ref LIMIT :limit",
        params,
    )
    ids = [r["id"] for r in rows]
    parties = await load_parties(conn, ids)
    return [parties[i] for i in ids if i in parties]


async def find_candidates(conn: AsyncConnection, payload: dict[str, Any]) -> tuple[list[dict], bool]:
    """Return (candidates, any_same_name)."""
    names = {normalize_text(payload["display_name"])}
    if payload.get("original_script_name"):
        names.add(normalize_text(payload["original_script_name"]))
    names |= {normalize_text(a) for a in payload.get("aliases") or []}
    names.discard("")
    digits = phone_digits(payload.get("phone"))
    rows = await fetch_all(
        conn,
        """
        SELECT p.id,
               (p.normalized_name = ANY(:names) OR p.normalized_original = ANY(:names)
                OR EXISTS (SELECT 1 FROM party_alias a WHERE a.party_id = p.id AND a.normalized = ANY(:names)))
                 AS same_name
        FROM party p
        WHERE p.normalized_name = ANY(:names) OR p.normalized_original = ANY(:names)
           OR EXISTS (SELECT 1 FROM party_alias a WHERE a.party_id = p.id AND a.normalized = ANY(:names))
           OR (:digits <> '' AND p.phone_digits = :digits)
        ORDER BY p.short_ref
        LIMIT 20
        """,
        {"names": sorted(names), "digits": digits},
    )
    parties = await load_parties(conn, [r["id"] for r in rows])
    return [parties[r["id"]] for r in rows if r["id"] in parties], any(r["same_name"] for r in rows)


async def insert_party(
    conn: AsyncConnection, workspace_id: UUID, payload: dict[str, Any], created_by: UUID | None
) -> UUID:
    party_id = uuid.uuid4()
    short_ref = await next_ref(conn, workspace_id, payload["roles"][0])
    await execute(
        conn,
        """
        INSERT INTO party (workspace_id, id, short_ref, display_name, normalized_name, original_script_name,
                           normalized_original, locality, normalized_locality, description, phone, phone_digits,
                           created_by)
        VALUES (:ws, :id, :ref, :name, :nname, :orig, :norig, :loc, :nloc, :descr, :phone, :digits, :by)
        """,
        {
            "ws": workspace_id,
            "id": party_id,
            "ref": short_ref,
            "name": payload["display_name"],
            "nname": normalize_text(payload["display_name"]),
            "orig": payload.get("original_script_name"),
            "norig": normalize_text(payload.get("original_script_name")) or None,
            "loc": payload.get("locality"),
            "nloc": normalize_text(payload.get("locality")) or None,
            "descr": payload.get("description"),
            "phone": payload.get("phone"),
            "digits": phone_digits(payload.get("phone")) or None,
            "by": created_by,
        },
    )
    for role in payload["roles"]:
        await execute(
            conn,
            "INSERT INTO party_role (workspace_id, party_id, role) VALUES (:ws, :pid, :role)",
            {"ws": workspace_id, "pid": party_id, "role": role},
        )
    for alias in payload.get("aliases") or []:
        await execute(
            conn,
            "INSERT INTO party_alias (workspace_id, id, party_id, alias, normalized) VALUES (:ws, :id, :pid, :a, :n)",
            {"ws": workspace_id, "id": uuid.uuid4(), "pid": party_id, "a": alias, "n": normalize_text(alias)},
        )
    return party_id


async def party_balances(conn: AsyncConnection, party_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        conn,
        """
        SELECT
          coalesce(sum(debit_paise - credit_paise) FILTER (WHERE account = 'buyer_receivable'), 0) AS br,
          coalesce(sum(credit_paise - debit_paise) FILTER (WHERE account = 'farmer_payable'), 0) AS fp,
          coalesce(sum(debit_paise - credit_paise) FILTER (WHERE account = 'farmer_advance_receivable'), 0) AS fa,
          coalesce(sum(credit_paise - debit_paise) FILTER (WHERE account = 'party_credit'), 0) AS pc
        FROM journal_line WHERE party_id = :pid
        """,
        {"pid": party_id},
    )
    assert row is not None
    known = await fetch_one(
        conn,
        """
        SELECT (EXISTS (SELECT 1 FROM party_opening_status WHERE party_id = :pid)
             OR EXISTS (SELECT 1 FROM opening_entry WHERE party_id = :pid)) AS known
        """,
        {"pid": party_id},
    )
    return {
        "party_id": str(party_id),
        "balances": {
            "buyer_receivable_paise": paise_str(row["br"]),
            "farmer_payable_paise": paise_str(row["fp"]),
            "farmer_advance_paise": paise_str(row["fa"]),
            "party_credit_paise": paise_str(row["pc"]),
        },
        "opening_status": "known" if known and known["known"] else "unknown",
    }
