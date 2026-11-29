"""Owner-reviewed duplicate party merge (I-10) as a versioned canonical-resolution mapping.

Merging never rewrites historical ids: events, journals, lots, documents and aliases keep the source party id.
Readers resolve a party to its canonical id with `canonical_party_id`. Cross-business ids are invisible under RLS.
"""

from __future__ import annotations

import uuid
from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.context import WorkspaceContext, audit
from app.db import execute, fetch_all, fetch_one, jsonb, scalar
from app.domain.capabilities import DRAFT_CAPABILITY
from app.domain.draft_kinds import HANDLERS, CommitInfo, DraftKind, Evaluation, _preview, _unknown, _uuid
from app.domain.parties import load_party, party_balances
from app.domain.values import iso_z
from app.errors import AppError, conflict, validation


async def canonical_party_id(conn: AsyncConnection, party_id: UUID) -> UUID:
    row = await fetch_one(
        conn,
        """
        WITH RECURSIVE chain(id, depth) AS (
            SELECT CAST(:pid AS uuid), 0
            UNION ALL
            SELECT m.target_party_id, c.depth + 1 FROM party_merge m JOIN chain c ON m.source_party_id = c.id
            WHERE c.depth < 50
        )
        SELECT id FROM chain ORDER BY depth DESC LIMIT 1
        """,
        {"pid": party_id},
    )
    return row["id"] if row else party_id


PARTY_FIELDS = ("party_id", "farmer_id", "buyer_id")
EXEMPT_KINDS = frozenset({"party_merge", "amendment", "party_create"})


async def merged_away_ids(conn: AsyncConnection) -> set[str]:
    return {str(r["source_party_id"]) for r in await fetch_all(conn, "SELECT source_party_id FROM party_merge")}


async def reject_merged_parties(conn: AsyncConnection, kind: str, payload: dict[str, Any]) -> None:
    if kind in EXEMPT_KINDS:
        return
    errors: dict[str, str] = {}
    canonical: dict[str, str] = {}
    for field in PARTY_FIELDS:
        value = payload.get(field)
        if not value:
            continue
        try:
            pid = UUID(str(value))
        except ValueError:
            continue
        if await fetch_one(conn, "SELECT 1 AS x FROM party_merge WHERE source_party_id = :p", {"p": pid}):
            target = await canonical_party_id(conn, pid)
            ref = await scalar(conn, "SELECT short_ref FROM party WHERE id = :id", {"id": target})
            errors[field] = f"This party was merged into {ref}; use {ref} instead."
            canonical[field] = str(target)
    if errors:
        raise AppError(
            422,
            "party_merged",
            "A selected party was merged into another; use the kept party.",
            {"fields": errors, "canonical_party_ids": canonical},
        )


async def merged_sources(conn: AsyncConnection, party_id: UUID) -> list[UUID]:
    rows = await fetch_all(
        conn,
        """
        WITH RECURSIVE src(id, depth) AS (
            SELECT source_party_id, 1 FROM party_merge WHERE target_party_id = :pid
            UNION ALL
            SELECT m.source_party_id, s.depth + 1 FROM party_merge m JOIN src s ON m.target_party_id = s.id
            WHERE s.depth < 50
        )
        SELECT id FROM src ORDER BY id
        """,
        {"pid": party_id},
    )
    return [r["id"] for r in rows]


async def with_merged_balances(conn: AsyncConnection, party_id: UUID, own: dict[str, Any]) -> dict[str, Any]:
    """Aggregated view for a kept party: its own balances plus each merged-away party's, listed separately.

    Nothing is transferred: each source keeps its own journal history under its original id.
    """
    sources = await merged_sources(conn, party_id)
    if not sources:
        return {**own, "merged_sources": [], "aggregated_balances": own["balances"]}
    total = {k: int(v) for k, v in own["balances"].items()}
    listed = []
    for sid in sources:
        bal = await party_balances(conn, sid)
        ref = await scalar(conn, "SELECT short_ref FROM party WHERE id = :id", {"id": sid})
        listed.append({"party_id": str(sid), "short_ref": ref, "balances": bal["balances"]})
        for k, v in bal["balances"].items():
            total[k] = total.get(k, 0) + int(v)
    return {**own, "merged_sources": listed, "aggregated_balances": {k: str(v) for k, v in total.items()}}


async def list_merges(conn: AsyncConnection) -> list[dict[str, Any]]:
    rows = await fetch_all(conn, "SELECT * FROM party_merge ORDER BY mapping_version")
    return [
        {
            "id": str(r["id"]),
            "source_party_id": str(r["source_party_id"]),
            "target_party_id": str(r["target_party_id"]),
            "mapping_version": r["mapping_version"],
            "impact": r["impact"],
            "created_at": iso_z(r["created_at"]),
        }
        for r in rows
    ]


class PartyMerge(DraftKind):
    kind = "party_merge"
    KEYS: ClassVar[set[str]] = {"source_party_id", "target_party_id", "note"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        source = _uuid(raw, "source_party_id", errors, "duplicate party")
        target = _uuid(raw, "target_party_id", errors, "party to keep")
        if source and source == target:
            errors["target_party_id"] = "A party cannot be merged into itself."
        note = raw.get("note")
        if note is not None and (not isinstance(note, str) or len(note) > 300):
            errors["note"] = "Keep the note under 300 characters."
        if errors:
            raise validation(errors)
        return {"source_party_id": source, "target_party_id": target, "note": note}

    async def _has(self, conn: AsyncConnection, table: str) -> bool:
        return bool(await scalar(conn, "SELECT to_regclass(:t) IS NOT NULL", {"t": table}))

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        await execute(
            conn, "SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))", {"k": f"party-merge:{ctx.workspace_id}"}
        )
        for pid in sorted([payload["source_party_id"], payload["target_party_id"]]):
            await execute(conn, "SELECT id FROM party WHERE id = :id FOR UPDATE", {"id": UUID(pid)})

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        sid, tid = UUID(payload["source_party_id"]), UUID(payload["target_party_id"])
        source, target = await load_party(conn, sid), await load_party(conn, tid)
        errors = {}
        if source is None:
            errors["source_party_id"] = "Choose a party from this business."
        if target is None:
            errors["target_party_id"] = "Choose a party from this business."
        if errors:
            raise validation(errors)
        assert source is not None and target is not None
        if await fetch_one(conn, "SELECT id FROM party_merge WHERE source_party_id = :s", {"s": sid}):
            raise conflict("already_merged", f"{source['short_ref']} was already merged.")
        if await canonical_party_id(conn, tid) == sid or await fetch_one(
            conn, "SELECT id FROM party_merge WHERE source_party_id = :t", {"t": tid}
        ):
            raise conflict("merge_cycle", f"{target['short_ref']} is itself merged; merge into its canonical party.")
        version = int(await scalar(conn, "SELECT coalesce(max(mapping_version), 0) + 1 FROM party_merge") or 1)

        async def count(sql: str) -> int:
            return int(await scalar(conn, sql, {"p": sid}) or 0)

        impact = {
            "lots": await count("SELECT count(*) FROM lot WHERE farmer_id = :p"),
            "journal_lines": await count("SELECT count(*) FROM journal_line WHERE party_id = :p"),
            "opening_entries": await count("SELECT count(*) FROM opening_entry WHERE party_id = :p"),
            "open_drafts": await count(
                "SELECT count(*) FROM draft WHERE status IN ('awaiting_confirmation', 'blocked') "
                "AND expires_at > now() AND kind <> 'party_merge' AND payload::text LIKE '%' || CAST(:p AS text) || '%'"
            ),
            "sales": await count("SELECT count(*) FROM sale WHERE farmer_id = :p OR buyer_id = :p")
            if await self._has(conn, "sale")
            else 0,
            "payments": await count("SELECT count(*) FROM payment WHERE party_id = :p")
            if await self._has(conn, "payment")
            else 0,
            "source_balances": (await party_balances(conn, sid))["balances"],
            "target_balances": (await party_balances(conn, tid))["balances"],
            "roles_added_to_target": sorted(set(source["roles"]) - set(target["roles"])),
        }
        labels = {
            "buyer_receivable_paise": "Buyer owes",
            "farmer_payable_paise": "Owed to farmer",
            "farmer_advance_paise": "Farmer advance",
            "party_credit_paise": "Party credit",
        }
        impact["balances_moved"] = [
            {"label": labels[k], "amount_paise": v} for k, v in impact["source_balances"].items() if v != "0"
        ]
        missing = ["pending_drafts"] if impact["open_drafts"] else []
        warnings = (
            [f"{impact['open_drafts']} pending draft(s) mention {source['short_ref']}; confirm or cancel them first."]
            if missing
            else []
        )
        preview = _preview(
            f"Merge {source['display_name']} ({source['short_ref']}) into {target['display_name']} "
            f"({target['short_ref']})",
            effects=[
                f"New entries must use {target['short_ref']}; {source['short_ref']} is refused in new drafts and "
                "hidden from party search (it can still be shown with include_merged).",
                f"{target['short_ref']}'s balance view adds {source['short_ref']}'s balances, listed separately.",
                f"{source['short_ref']}'s past entries, journals and documents stay recorded under "
                f"{source['short_ref']}; no balance is transferred and no money or stock moves.",
            ],
            warnings=warnings,
            missing_fields=missing,
            source=source,
            target=target,
            mapping_version=version,
            impact=impact,
        )
        return Evaluation(preview, {"version": version, "impact": impact, "source": source, "target": target})

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        sid, tid = UUID(payload["source_party_id"]), UUID(payload["target_party_id"])
        merge_id = uuid.uuid4()
        await execute(
            conn,
            """
            INSERT INTO party_merge (workspace_id, id, source_party_id, target_party_id, mapping_version, impact,
                                     business_event_id, created_by)
            VALUES (:ws, :id, :s, :t, :v, CAST(:impact AS jsonb), :ev, :by)
            """,
            {
                "ws": ctx.workspace_id,
                "id": merge_id,
                "s": sid,
                "t": tid,
                "v": ev.plan["version"],
                "impact": jsonb(ev.plan["impact"]),
                "ev": info.event_id,
                "by": ctx.user_id,
            },
        )
        for role in ev.plan["impact"]["roles_added_to_target"]:
            await execute(
                conn,
                "INSERT INTO party_role (workspace_id, party_id, role) VALUES (:ws, :p, :r) ON CONFLICT DO NOTHING",
                {"ws": ctx.workspace_id, "p": tid, "r": role},
            )
        await audit(
            conn,
            ctx,
            ctx.user_id,
            "party.merged",
            "party",
            sid,
            after={"target_party_id": str(tid), "mapping_version": ev.plan["version"]},
        )
        return (
            f"{ev.plan['source']['short_ref']} merged into {ev.plan['target']['short_ref']}.",
            {
                "party_merge": {
                    "id": str(merge_id),
                    "source_party_id": str(sid),
                    "target_party_id": str(tid),
                    "mapping_version": ev.plan["version"],
                }
            },
        )


HANDLERS["party_merge"] = PartyMerge()
DRAFT_CAPABILITY["party_merge"] = "merge_parties"
