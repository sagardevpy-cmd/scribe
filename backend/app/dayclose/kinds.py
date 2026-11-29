"""Day close, lot carry and lot close draft kinds. All confirm through the shared draft controller."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.context import WorkspaceContext, audit
from app.dayclose.notifications import notify_owners
from app.db import execute, fetch_all, fetch_one, jsonb
from app.domain.capabilities import DRAFT_CAPABILITY
from app.domain.draft_kinds import HANDLERS, CommitInfo, DraftKind, Evaluation, _preview, _unknown, _uuid
from app.domain.lots import lot_stock
from app.domain.values import dec_str, iso_z, today_kolkata
from app.errors import conflict, validation

OPEN_DRAFT = "status IN ('awaiting_confirmation', 'blocked')"
CLOSED_DAY = ("closed", "closed_with_amendments")

# Extension points for other slices. Each provider returns source items for the business/day:
# {"id", "source_type", "kind", "received_at", "state": "pending"|"failed", "error"}.
SourceProvider = Callable[[AsyncConnection, UUID, date], Awaitable[list[dict[str, Any]]]]
SOURCE_PROVIDERS: list[SourceProvider] = []
# Each check returns human-readable problems that block closing a lot.
LotCheck = Callable[[AsyncConnection, WorkspaceContext, dict[str, Any]], Awaitable[list[str]]]
LOT_CLOSE_CHECKS: list[LotCheck] = []
# Each check returns charge-completeness issues for the day: {"lot_id", "short_ref", "message"}.
ChargeCheck = Callable[[AsyncConnection, UUID, date], Awaitable[list[dict[str, Any]]]]
CHARGE_CHECKS: list[ChargeCheck] = []


def _date(raw: Any, field: str, errors: dict[str, str]) -> str | None:
    if raw is None:
        return today_kolkata().isoformat()
    try:
        d = date.fromisoformat(raw) if isinstance(raw, str) and len(raw) == 10 else None
    except ValueError:
        d = None
    if d is None:
        errors[field] = "Enter the date as YYYY-MM-DD."
        return None
    if d > today_kolkata():
        errors[field] = "This date is in the future."
        return None
    return d.isoformat()


async def ensure_day(conn: AsyncConnection, workspace_id: UUID, local_date: date, *, lock: str = "") -> dict:
    await execute(
        conn,
        "INSERT INTO business_day (workspace_id, id, local_date) VALUES (:ws, :id, :d) ON CONFLICT DO NOTHING",
        {"ws": workspace_id, "id": uuid.uuid4(), "d": local_date},
    )
    row = await fetch_one(
        conn,
        f"SELECT * FROM business_day WHERE workspace_id = :ws AND local_date = :d {lock}",
        {"ws": workspace_id, "d": local_date},
    )
    assert row is not None
    return row


async def _whatsapp_sources(conn: AsyncConnection, workspace_id: UUID, day: date) -> list[dict[str, Any]]:
    rows = await fetch_all(
        conn,
        """
        SELECT id, message_type, state, error, created_at FROM whatsapp_inbound
        WHERE workspace_id = :ws AND state IN ('received', 'awaiting_pipeline', 'failed')
          AND (created_at AT TIME ZONE 'Asia/Kolkata')::date <= :d
        ORDER BY created_at, id
        """,
        {"ws": workspace_id, "d": day},
    )
    return [
        {
            "id": str(r["id"]),
            "source_type": "whatsapp_inbound",
            "kind": r["message_type"],
            "received_at": iso_z(r["created_at"]),
            "state": "failed" if r["state"] == "failed" else "pending",
            "error": r["error"],
        }
        for r in rows
    ]


async def _voice_sources(conn: AsyncConnection, workspace_id: UUID, day: date) -> list[dict[str, Any]]:
    """Shared intake sources (slice 2) via its owner-callable helper, when that helper is installed."""
    has = await fetch_one(conn, "SELECT to_regprocedure('app_day_close_sources(uuid,date)') IS NOT NULL AS ok")
    if not has or not has["ok"]:
        return []
    rows = await fetch_all(
        conn, "SELECT * FROM app_day_close_sources(:ws, :d) ORDER BY received_at, id", {"ws": workspace_id, "d": day}
    )
    return [
        {
            "id": str(r["id"]),
            "source_type": "source_message",
            "kind": r["kind"],
            "received_at": iso_z(r["received_at"]),
            "state": "failed" if r["stage"] in ("rejected", "failed") else "pending",
            "error": r["error_message"] or r["error_code"],
        }
        for r in rows
    ]


async def _lot_close_problems(conn: AsyncConnection, ctx: WorkspaceContext, lot: dict[str, Any]) -> list[str]:
    from app.domain.accounting import lot_close_problems

    return await lot_close_problems(conn, ctx, lot)


SOURCE_PROVIDERS.extend([_whatsapp_sources, _voice_sources])
LOT_CLOSE_CHECKS.append(_lot_close_problems)


def snapshot_hash(snapshot: dict[str, Any]) -> str:
    body = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(body.encode()).hexdigest()


class DayClose(DraftKind):
    kind = "day_close"
    KEYS: ClassVar[set[str]] = {"business_date", "exclusions"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        d = _date(raw.get("business_date"), "business_date", errors)
        exclusions = raw.get("exclusions") or []
        out_ex: list[dict[str, str]] = []
        if not isinstance(exclusions, list) or len(exclusions) > 200:
            errors["exclusions"] = "Send a list of {source_id, reason}."
        else:
            for i, ex in enumerate(exclusions):
                sid = ex.get("source_id") if isinstance(ex, dict) else None
                reason = ex.get("reason") if isinstance(ex, dict) else None
                try:
                    sid = str(UUID(str(sid)))
                except ValueError:
                    errors[f"exclusions.{i}.source_id"] = "Choose a failed source."
                    continue
                if not isinstance(reason, str) or not 3 <= len(reason.strip()) <= 500:
                    errors[f"exclusions.{i}.reason"] = "Give a reason (3 to 500 characters)."
                    continue
                out_ex.append({"source_id": sid, "reason": reason.strip()})
        if errors:
            raise validation(errors)
        out_ex.sort(key=lambda e: e["source_id"])
        return {"business_date": d, "exclusions": out_ex}

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        # FOR UPDATE on the day row serializes with confirmations, which hold today's row FOR SHARE.
        await ensure_day(conn, ctx.workspace_id, date.fromisoformat(payload["business_date"]), lock="FOR UPDATE")

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        ws = ctx.workspace_id
        d = date.fromisoformat(payload["business_date"])
        day = await ensure_day(conn, ws, d)
        if day["status"] in CLOSED_DAY:
            raise conflict("day_already_closed", f"{d.isoformat()} is already closed.", {"business_date": str(d)})
        drafts = await fetch_all(
            conn,
            f"""
            SELECT id, kind, preview->>'summary' AS summary, created_at, expires_at, expires_at <= now() AS expired
            FROM draft WHERE workspace_id = :ws AND {OPEN_DRAFT} AND kind NOT IN ('day_close', 'document_delivery')
              AND (created_at AT TIME ZONE 'Asia/Kolkata')::date <= :d
            ORDER BY created_at, id
            """,
            {"ws": ws, "d": d},
        )
        pending = [
            {"id": str(r["id"]), "kind": r["kind"], "summary": r["summary"], "created_at": iso_z(r["created_at"])}
            for r in drafts
            if not r["expired"]
        ]
        stale = [
            {"id": str(r["id"]), "kind": r["kind"], "summary": r["summary"], "created_at": iso_z(r["created_at"])}
            for r in drafts
            if r["expired"]
        ]
        sources: list[dict[str, Any]] = []
        for provider in SOURCE_PROVIDERS:
            sources.extend(await provider(conn, ws, d))
        excluded = {e["source_id"]: e["reason"] for e in payload["exclusions"]}
        failed_ids = {s["id"] for s in sources if s["state"] == "failed"}
        warnings: list[str] = []
        for sid in excluded:
            if sid not in failed_ids:
                warnings.append(f"Exclusion for {sid} ignored: it is not a failed source for this day.")
        pending_sources = [s for s in sources if s["state"] == "pending"]
        failed_sources = [
            {**s, "excluded": s["id"] in excluded, "exclusion_reason": excluded.get(s["id"])}
            for s in sources
            if s["state"] == "failed"
        ]
        exceptions = [
            {"source_id": s["id"], "source_type": s["source_type"], "reason": s["exclusion_reason"]}
            for s in failed_sources
            if s["excluded"]
        ]
        lots = await fetch_all(
            conn,
            """
            SELECT l.id, l.short_ref, l.crop, l.unit, p.display_name AS farmer_name,
                   (SELECT c.quantity FROM lot_carry c WHERE c.lot_id = l.id AND c.from_date = :d) AS carried
            FROM lot l JOIN party p ON p.workspace_id = l.workspace_id AND p.id = l.farmer_id
            WHERE l.status = 'open' AND (l.created_at AT TIME ZONE 'Asia/Kolkata')::date <= :d
            ORDER BY l.short_ref
            """,
            {"d": d},
        )
        open_lots = []
        for lot in lots:
            _, available = await lot_stock(conn, lot["id"])
            if available <= 0:
                disposition, needs = "sold_out", False
            elif lot["carried"] is not None:
                disposition, needs = "carry", False
            else:
                disposition, needs = None, True
            open_lots.append(
                {
                    "id": str(lot["id"]),
                    "short_ref": lot["short_ref"],
                    "crop": lot["crop"],
                    "farmer_name": lot["farmer_name"],
                    "available_quantity": dec_str(available),
                    "unit": lot["unit"],
                    "disposition": disposition,
                    "needs_disposition": needs,
                }
            )
        charge_issues: list[dict[str, Any]] = []
        for check in CHARGE_CHECKS:
            charge_issues.extend(await check(conn, ws, d))
        events = await fetch_all(
            conn,
            "SELECT kind, count(*) AS n FROM business_event WHERE posting_date = :d GROUP BY kind ORDER BY kind",
            {"d": d},
        )
        totals = await fetch_all(
            conn,
            """
            SELECT jl.account, sum(jl.debit_paise) AS dr, sum(jl.credit_paise) AS cr
            FROM journal_line jl JOIN journal j ON j.id = jl.journal_id
            WHERE j.posting_date = :d GROUP BY jl.account ORDER BY jl.account
            """,
            {"d": d},
        )
        blockers: list[str] = []
        missing: list[str] = []
        if pending:
            blockers.append(f"{len(pending)} draft(s) are waiting for confirmation or cancellation.")
            missing.append("pending_drafts")
        if pending_sources:
            blockers.append(f"{len(pending_sources)} message(s) are still being processed.")
            missing.append("pending_sources")
        unresolved_failed = [s for s in failed_sources if not s["excluded"]]
        if unresolved_failed:
            blockers.append(f"{len(unresolved_failed)} failed message(s): retry them or exclude each with a reason.")
            missing.append("failed_sources")
        needing = [lot for lot in open_lots if lot["needs_disposition"]]
        if needing:
            blockers.append(
                f"{len(needing)} lot(s) still have stock: carry, return or sell before closing "
                f"({', '.join(lot['short_ref'] for lot in needing)})."
            )
            missing.append("lot_dispositions")
        if charge_issues:
            blockers.append(f"{len(charge_issues)} charge issue(s) need attention.")
            missing.append("charges")
        effects = [
            f"Closes business day {d.isoformat()}. Postings for this day are rejected afterwards; corrections use "
            "amendments.",
            "No stock or money moves. Reminders never close a day; only this confirmation does.",
        ]
        if exceptions:
            effects.append(f"{len(exceptions)} failed message(s) are excluded with a recorded reason (not processed).")
        preview = _preview(
            f"Close day {d.isoformat()}",
            effects=effects,
            warnings=warnings + blockers,
            missing_fields=missing,
            business_date=d.isoformat(),
            day_status=day["status"],
            pending_drafts=pending,
            stale_drafts=stale,
            pending_sources=pending_sources,
            failed_sources=failed_sources,
            open_lots=open_lots,
            charge_issues=charge_issues,
            exclusions=payload["exclusions"],
            exceptions=exceptions,
            blockers=blockers,
            totals={
                "events_by_kind": {r["kind"]: int(r["n"]) for r in events},
                "journal": [
                    {"account": r["account"], "debit_paise": str(int(r["dr"])), "credit_paise": str(int(r["cr"]))}
                    for r in totals
                ],
            },
        )
        return Evaluation(preview, {"day": day, "exceptions": exceptions})

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        ws = ctx.workspace_id
        day = ev.plan["day"]
        snapshot = {k: v for k, v in ev.preview.items() if k not in ("missing_fields",)}
        digest = snapshot_hash(snapshot)
        await execute(
            conn,
            "UPDATE business_day SET status = 'closed', closed_at = now(), close_snapshot_hash = :h WHERE id = :id",
            {"h": digest, "id": day["id"]},
        )
        await execute(
            conn,
            """
            INSERT INTO day_close_snapshot (workspace_id, id, business_day_id, local_date, snapshot, snapshot_hash,
                                            exceptions, closed_by, business_event_id)
            VALUES (:ws, :id, :day, :d, CAST(:snap AS jsonb), :h, CAST(:ex AS jsonb), :by, :ev)
            """,
            {
                "ws": ws,
                "id": uuid.uuid4(),
                "day": day["id"],
                "d": day["local_date"],
                "snap": jsonb(snapshot),
                "h": digest,
                "ex": jsonb(ev.plan["exceptions"]),
                "by": ctx.user_id,
                "ev": info.event_id,
            },
        )
        for ex in ev.plan["exceptions"]:
            await execute(
                conn,
                """
                INSERT INTO day_close_exception (workspace_id, id, business_day_id, source_type, source_id, reason,
                                                 excluded_by, business_event_id)
                VALUES (:ws, :id, :day, :st, :sid, :reason, :by, :ev)
                """,
                {
                    "ws": ws,
                    "id": uuid.uuid4(),
                    "day": day["id"],
                    "st": ex["source_type"],
                    "sid": UUID(ex["source_id"]),
                    "reason": ex["reason"],
                    "by": ctx.user_id,
                    "ev": info.event_id,
                },
            )
        await audit(
            conn,
            ctx,
            ctx.user_id,
            "day.closed",
            "business_day",
            day["id"],
            after={
                "business_date": payload["business_date"],
                "snapshot_hash": digest,
                "exceptions": len(ev.plan["exceptions"]),
            },
        )
        result = {
            "business_day": {
                "business_date": payload["business_date"],
                "status": "closed",
                "close_snapshot_hash": digest,
                "exceptions": ev.plan["exceptions"],
            }
        }
        return f"Day {payload['business_date']} closed.", result


async def _lot_row(conn: AsyncConnection, lot_id: str, *, lock: bool = False) -> dict[str, Any]:
    lot = await fetch_one(
        conn,
        f"""
        SELECT l.*, p.display_name AS farmer_name FROM lot l
        JOIN party p ON p.workspace_id = l.workspace_id AND p.id = l.farmer_id
        WHERE l.id = :id {"FOR UPDATE OF l" if lock else ""}
        """,
        {"id": UUID(lot_id)},
    )
    if lot is None:
        raise validation({"lot_id": "Choose a lot from this business."})
    return lot


def _lot_wire(lot: dict[str, Any], available: Decimal) -> dict[str, Any]:
    return {
        "id": str(lot["id"]),
        "short_ref": lot["short_ref"],
        "crop": lot["crop"],
        "unit": lot["unit"],
        "farmer_name": lot["farmer_name"],
        "status": lot["status"],
        "available_quantity": dec_str(available),
    }


class LotCarry(DraftKind):
    kind = "lot_carry"
    KEYS: ClassVar[set[str]] = {"lot_id", "from_date", "note"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        lot_id = _uuid(raw, "lot_id", errors, "lot")
        d = _date(raw.get("from_date"), "from_date", errors)
        note = raw.get("note")
        if note is not None and (not isinstance(note, str) or len(note) > 300):
            errors["note"] = "Keep the note under 300 characters."
        if errors:
            raise validation(errors)
        return {"lot_id": lot_id, "from_date": d, "note": note.strip() if isinstance(note, str) else None}

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        await _lot_row(conn, payload["lot_id"], lock=True)

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        lot = await _lot_row(conn, payload["lot_id"])
        d = date.fromisoformat(payload["from_date"])
        if lot["status"] != "open":
            raise conflict("lot_not_open", f"Lot {lot['short_ref']} is not open.")
        day = await ensure_day(conn, ctx.workspace_id, d)
        if day["status"] in CLOSED_DAY:
            raise conflict("day_closed", f"{d.isoformat()} is already closed.")
        _, available = await lot_stock(conn, lot["id"])
        if available <= 0:
            raise conflict("nothing_to_carry", f"Lot {lot['short_ref']} has no remaining stock to carry.")
        already = await fetch_one(
            conn, "SELECT id FROM lot_carry WHERE lot_id = :id AND from_date = :d", {"id": lot["id"], "d": d}
        )
        if already is not None:
            raise conflict("already_carried", f"Lot {lot['short_ref']} is already carried from {d.isoformat()}.")
        to_date = d + timedelta(days=1)
        preview = _preview(
            f"Carry {lot['short_ref']} ({dec_str(available)} {lot['unit']} {lot['crop']}) to {to_date.isoformat()}",
            effects=[
                f"Lot {lot['short_ref']} stays open with the same lot number and {dec_str(available)} {lot['unit']}.",
                "No stock or money moves.",
            ],
            lot=_lot_wire(lot, available),
            from_date=d.isoformat(),
            to_date=to_date.isoformat(),
            quantity=dec_str(available),
        )
        return Evaluation(preview, {"lot": lot, "available": available, "from": d, "to": to_date})

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        plan = ev.plan
        lot = plan["lot"]
        await execute(
            conn,
            """
            INSERT INTO lot_carry (workspace_id, id, lot_id, from_date, to_date, quantity, business_event_id)
            VALUES (:ws, :id, :lot, :f, :t, :q, :ev)
            """,
            {
                "ws": ctx.workspace_id,
                "id": uuid.uuid4(),
                "lot": lot["id"],
                "f": plan["from"],
                "t": plan["to"],
                "q": plan["available"],
                "ev": info.event_id,
            },
        )
        await execute(conn, "UPDATE lot SET version = version + 1 WHERE id = :id", {"id": lot["id"]})
        result = {
            "carry": {
                "lot": ev.preview["lot"],
                "from_date": ev.preview["from_date"],
                "to_date": ev.preview["to_date"],
                "quantity": ev.preview["quantity"],
            }
        }
        return f"Lot {lot['short_ref']} carried to {ev.preview['to_date']}.", result


class LotClose(DraftKind):
    kind = "lot_close"
    KEYS: ClassVar[set[str]] = {"lot_id"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        lot_id = _uuid(raw, "lot_id", errors, "lot")
        if errors:
            raise validation(errors)
        return {"lot_id": lot_id}

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        await _lot_row(conn, payload["lot_id"], lock=True)

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        lot = await _lot_row(conn, payload["lot_id"])
        if lot["status"] == "closed":
            raise conflict("lot_already_closed", f"Lot {lot['short_ref']} is already closed.")
        received, available = await lot_stock(conn, lot["id"])
        problems: list[str] = []
        if available > 0:
            problems.append(f"{dec_str(available)} {lot['unit']} remain: sell, return or carry them before closing.")
        pending = await fetch_all(
            conn,
            f"""
            SELECT id, kind FROM draft WHERE {OPEN_DRAFT} AND expires_at > now() AND kind <> 'lot_close'
              AND payload->>'lot_id' = :lot
            """,
            {"lot": str(lot["id"])},
        )
        if pending:
            problems.append(f"{len(pending)} pending draft(s) for this lot must be confirmed or cancelled first.")
        for check in LOT_CLOSE_CHECKS:
            problems.extend(await check(conn, ctx, lot))
        if problems:
            raise conflict("lot_not_ready", f"Lot {lot['short_ref']} cannot be closed yet.", {"problems": problems})
        movements = await fetch_all(
            conn,
            "SELECT movement_type, sum(quantity) AS q FROM quantity_movement WHERE lot_id = :id "
            "GROUP BY movement_type ORDER BY movement_type",
            {"id": lot["id"]},
        )
        disposition = {r["movement_type"]: dec_str(Decimal(r["q"])) for r in movements}
        preview = _preview(
            f"Close lot {lot['short_ref']} ({lot['crop']}, {lot['farmer_name']})",
            effects=["Marks the lot closed. No stock or money moves.", f"Final quantities: {disposition}."],
            lot=_lot_wire(lot, available),
            received_quantity=dec_str(received),
            disposition=disposition,
        )
        return Evaluation(preview, {"lot": lot, "disposition": disposition})

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        lot = ev.plan["lot"]
        await execute(conn, "UPDATE lot SET status = 'closed', version = version + 1 WHERE id = :id", {"id": lot["id"]})
        await execute(
            conn,
            "INSERT INTO lot_closure (workspace_id, id, lot_id, disposition, business_event_id) "
            "VALUES (:ws, :id, :lot, CAST(:d AS jsonb), :ev)",
            {
                "ws": ctx.workspace_id,
                "id": uuid.uuid4(),
                "lot": lot["id"],
                "d": jsonb(ev.plan["disposition"]),
                "ev": info.event_id,
            },
        )
        return f"Lot {lot['short_ref']} closed.", {
            "lot_closure": {"lot": {**ev.preview["lot"], "status": "closed"}, "disposition": ev.plan["disposition"]}
        }


async def day_close_reminder(conn: AsyncConnection, workspace_id: UUID, local_date: date) -> None:
    """Reminder only: notifies owners. It never changes business_day status."""
    await notify_owners(
        conn,
        workspace_id,
        logical_key=f"day_close_reminder:{local_date.isoformat()}",
        kind="day_close_reminder",
        title=f"Day {local_date.isoformat()} is still open",
        body="Review pending work and close the day when ready. The day stays open until you close it.",
        target_type="day",
        target_id=local_date.isoformat(),
    )


def register() -> None:
    for handler, capability in (
        (DayClose(), "close_day"),
        (LotCarry(), "record_arrivals"),
        (LotClose(), "settle"),
    ):
        HANDLERS[handler.kind] = handler
        DRAFT_CAPABILITY[handler.kind] = capability


register()
