"""Authorised corrections of posted records through linked reversal + replacement (never edits history).

The amendment business event carries the reversal journal: the original lines mirrored, with the original effective
date and today's posting date, plus each kind's side-effect undo (stock 'amend_in'/'amend_out', money_reversal row).
A replacement is a second, linked business event (same kind as the original, idempotency key 'amend-repl:<id>',
effective on the original date) committed by the original kind's own
draft handler, so it is not counted as a new trade of today. Originals, documents and closure snapshots stay untouched;
a closed original day becomes 'closed_with_amendments'.

The preview runs the reversal and replacement inside a savepoint that is rolled back, so blocked reversals and
replacement stock/balance checks surface before confirmation and are re-run under locks at confirm.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.context import WorkspaceContext, audit
from app.dayclose.kinds import ensure_day
from app.dayclose.notifications import notify_owners
from app.db import execute, fetch_all, fetch_one, scalar
from app.domain.capabilities import DRAFT_CAPABILITY
from app.domain.draft_kinds import HANDLERS, CommitInfo, DraftKind, Evaluation, _preview, _unknown
from app.domain.ledger import Line, post_journal
from app.domain.parties import party_balances
from app.domain.values import ValueProblem, parse_paise, today_kolkata
from app.errors import AppError, conflict, validation

VOLATILE = frozenset({"proposed_lot_ref", "proposed_short_ref", "proposed_ref"})
MONEY_KINDS = ("sale", "collection", "payout", "advance", "cost_payment", "settlement", "lot_return")
TARGET_KIND_ALIASES = {"arrival": "lot_arrival", "payment": None}


async def _mirrored(conn: AsyncConnection, event_id: UUID) -> list[Line]:
    rows = await fetch_all(
        conn,
        """
        SELECT jl.account, jl.debit_paise, jl.credit_paise, jl.party_id, p.short_ref
        FROM journal_line jl JOIN journal j ON j.id = jl.journal_id LEFT JOIN party p ON p.id = jl.party_id
        WHERE j.business_event_id = :ev ORDER BY jl.line_no
        """,
        {"ev": event_id},
    )
    return [
        Line(
            r["account"],
            debit_paise=int(r["credit_paise"]),
            credit_paise=int(r["debit_paise"]),
            party_id=r["party_id"],
            party_ref=r["short_ref"],
        )
        for r in rows
    ]


async def _original_payload(conn: AsyncConnection, event: dict[str, Any]) -> dict[str, Any]:
    """The draft payload behind a posted record; for an amendment replacement, the payload it was posted with."""
    if event["draft_id"] is not None:
        row = await fetch_one(conn, "SELECT payload FROM draft WHERE id = :id", {"id": event["draft_id"]})
        if row is None:
            raise validation({"target_id": "Original draft not visible."})
        return dict(row["payload"])
    key = event.get("idempotency_key") or ""
    if key.startswith("amend-repl:"):
        amend_event = UUID(key.split(":", 1)[1])
        amend = await fetch_one(
            conn,
            "SELECT d.payload, l.original_event_id FROM business_event e JOIN draft d ON d.id = e.draft_id "
            "JOIN amendment_link l ON l.amendment_event_id = e.id WHERE e.id = :id",
            {"id": amend_event},
        )
        if amend is not None:
            original = await fetch_one(
                conn, "SELECT * FROM business_event WHERE id = :id", {"id": amend["original_event_id"]}
            )
            base = await _original_payload(conn, original) if original else {}
            return {**base, **(amend["payload"].get("replacement") or {})}
    raise validation({"target_id": "This record has no editable source; use reverse."})


class AmendKind:
    """Per-kind reversal side effects and replacement mapping."""

    async def reverse(
        self,
        conn: AsyncConnection,
        ctx: WorkspaceContext,
        event: dict[str, Any],
        reversal_event_id: UUID,
        replacement: dict[str, Any] | None,
    ) -> list[Line]:
        raise NotImplementedError

    async def replacement(
        self, conn: AsyncConnection, event: dict[str, Any], fields: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        raise NotImplementedError


class OpeningAmend(AmendKind):
    async def _entry(self, conn: AsyncConnection, event: dict[str, Any]) -> dict[str, Any]:
        entry = await fetch_one(conn, "SELECT * FROM opening_entry WHERE business_event_id = :ev", {"ev": event["id"]})
        if entry is None:
            raise validation({"target_id": "Opening balance record not found."})
        if entry["kind"] == "farmer_advance":
            raise validation({"target_id": "Opening advances are corrected through the advance workflow, not here."})
        return entry

    async def reverse(self, conn, ctx, event, reversal_event_id, replacement):  # type: ignore[no-untyped-def]
        entry = await self._entry(conn, event)
        new = 0
        if replacement is not None:
            try:
                new = parse_paise(replacement.get("amount_paise"), "Amount", allow_zero=False)
            except ValueProblem as exc:
                raise validation({"replacement.amount_paise": str(exc)}) from exc
        reduction = int(entry["amount_paise"]) - new
        if reduction > 0:
            bal = (await party_balances(conn, entry["party_id"]))["balances"]
            key = "buyer_receivable_paise" if entry["kind"] == "buyer_receivable" else "farmer_payable_paise"
            if int(bal[key]) < reduction:
                raise conflict(
                    "amendment_exceeds_balance",
                    "Part of this balance was already collected or paid; correct those records first.",
                    {"current_balance_paise": bal[key], "reduction_paise": str(reduction)},
                )
        return await _mirrored(conn, event["id"])

    async def replacement(self, conn, event, fields):  # type: ignore[no-untyped-def]
        errors: dict[str, str] = {}
        _unknown(fields, {"amount_paise"}, errors)
        if errors:
            raise validation(errors)
        entry = await self._entry(conn, event)
        return "opening_balance", {
            "party_id": str(entry["party_id"]),
            "kind": entry["kind"],
            "amount_paise": fields.get("amount_paise"),
            "effective_date": entry["effective_date"].isoformat(),
            "source_note": f"Correction: {entry['source_note']}"[:500],
        }


class ArrivalAmend(AmendKind):
    """Lot intake/arrival quantity corrections: the lot keeps its id; stock moves by explicit amend movements."""

    async def _arrival(self, conn: AsyncConnection, event: dict[str, Any]) -> dict[str, Any]:
        arrival = await fetch_one(
            conn,
            "SELECT a.*, l.status AS lot_status, l.short_ref, l.advance_context FROM arrival a "
            "JOIN lot l ON l.id = a.lot_id WHERE a.business_event_id = :ev",
            {"ev": event["id"]},
        )
        if arrival is None:
            raise validation({"target_id": "Arrival record not found."})
        return arrival

    async def reverse(self, conn, ctx, event, reversal_event_id, replacement):  # type: ignore[no-untyped-def]
        from app.domain.money_reversal import reverse_money_event

        arrival = await self._arrival(conn, event)
        if arrival["lot_status"] != "open":
            raise conflict("reversal_blocked", "The lot is closed.", {"problems": ["The lot is closed."]})
        # The accounting slice records the reversal (amend_out, money_reversal row) so its read models agree.
        return await reverse_money_event(conn, ctx, event["id"], reversal_event_id)

    async def replacement(self, conn, event, fields):  # type: ignore[no-untyped-def]
        errors: dict[str, str] = {}
        _unknown(fields, {"quantity", "transport_paise", "labour_flat_paise"}, errors)
        if errors:
            raise validation(errors)
        arrival = await self._arrival(conn, event)
        original = await _original_payload(conn, event)
        return "lot_arrival", {
            "lot_id": str(arrival["lot_id"]),
            "quantity": fields.get("quantity", original.get("quantity")),
            "transport_paise": fields.get("transport_paise", original.get("transport_paise")),
            "labour_flat_paise": fields.get("labour_flat_paise", original.get("labour_flat_paise")),
        }


class MoneyAmend(AmendKind):
    """Sale/payment/settlement/return corrections through the accounting slice's reversal hook."""

    async def reverse(self, conn, ctx, event, reversal_event_id, replacement):  # type: ignore[no-untyped-def]
        from app.domain.money_reversal import reverse_money_event

        return await reverse_money_event(conn, ctx, event["id"], reversal_event_id)

    async def replacement(self, conn, event, fields):  # type: ignore[no-untyped-def]
        original = await _original_payload(conn, event)
        return event["kind"], {**original, **fields}


AMENDABLE: dict[str, AmendKind] = {
    "opening_balance": OpeningAmend(),
    "lot_intake": ArrivalAmend(),
    "lot_arrival": ArrivalAmend(),
    **{k: MoneyAmend() for k in MONEY_KINDS},
}


def _hash(preview: dict[str, Any] | None) -> str:
    from app.domain.drafts import canonical_hash

    return canonical_hash("amendment_replacement", {}, preview or {})


def _strip(preview: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in preview.items() if k not in VOLATILE}


async def _event_aggregates(conn: AsyncConnection, event_id: UUID) -> tuple[set[UUID], set[UUID]]:
    lots: set[UUID] = set()
    parties: set[UUID] = set()
    for r in await fetch_all(
        conn,
        "SELECT DISTINCT jl.party_id FROM journal_line jl JOIN journal j ON j.id = jl.journal_id "
        "WHERE j.business_event_id = :ev AND jl.party_id IS NOT NULL",
        {"ev": event_id},
    ):
        parties.add(r["party_id"])
    queries = {
        "arrival": "SELECT lot_id FROM arrival WHERE business_event_id = :ev",
        "sale": "SELECT lot_id, farmer_id, buyer_id FROM sale WHERE business_event_id = :ev",
        "stock_return": "SELECT lot_id FROM stock_return WHERE business_event_id = :ev",
        "payment": "SELECT lot_id, party_id FROM payment WHERE business_event_id = :ev",
        "settlement_item": "SELECT s.lot_id FROM settlement_item i JOIN settlement st ON st.id = i.settlement_id "
        "JOIN sale s ON s.id = i.sale_id WHERE st.business_event_id = :ev",
    }
    for table, sql in queries.items():
        if not await scalar(conn, "SELECT to_regclass(:t) IS NOT NULL", {"t": table}):
            continue
        for r in await fetch_all(conn, sql, {"ev": event_id}):
            if r.get("lot_id"):
                lots.add(r["lot_id"])
            for k in ("farmer_id", "buyer_id", "party_id"):
                if r.get(k):
                    parties.add(r[k])
    return lots, parties


async def _insert_event(conn: AsyncConnection, ctx: WorkspaceContext, kind: str, key: str, effective: date) -> UUID:
    today = today_kolkata()
    day = await ensure_day(conn, ctx.workspace_id, today)
    event_id = uuid.uuid4()
    await execute(
        conn,
        """
        INSERT INTO business_event (workspace_id, id, kind, actor_user_id, idempotency_key, draft_id, business_day_id,
                                    effective_date, posting_date)
        VALUES (:ws, :id, :kind, :actor, :key, NULL, :day, :eff, :post)
        """,
        {
            "ws": ctx.workspace_id,
            "id": event_id,
            "kind": kind,
            "actor": ctx.user_id,
            "key": key,
            "day": day["id"],
            "eff": effective,
            "post": today,
        },
    )
    return event_id


class Amendment(DraftKind):
    kind = "amendment"
    KEYS: ClassVar[set[str]] = {"target_id", "target_kind", "action", "replacement", "reason"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        target = raw.get("target_id")
        try:
            target = str(UUID(str(target)))
        except ValueError:
            errors["target_id"] = "Choose the saved record (receipt or event id) to correct."
        action = raw.get("action") or ("replace" if raw.get("replacement") else "reverse")
        if action not in ("reverse", "replace"):
            errors["action"] = "Use reverse or replace."
        replacement = raw.get("replacement")
        if action == "replace" and (not isinstance(replacement, dict) or not replacement):
            errors["replacement"] = "Give the corrected fields."
        reason = raw.get("reason")
        if not isinstance(reason, str) or not 3 <= len(reason.strip()) <= 500:
            errors["reason"] = "Say why this record is being corrected."
        tk = raw.get("target_kind")
        if tk is not None and not isinstance(tk, str):
            errors["target_kind"] = "Unknown record type."
        if errors:
            raise validation(errors)
        return {
            "target_id": target,
            "target_kind": tk,
            "action": action,
            "replacement": replacement if action == "replace" else None,
            "reason": reason.strip(),  # type: ignore[union-attr]
        }

    async def _event(self, conn: AsyncConnection, target_id: str) -> dict[str, Any]:
        tid = UUID(target_id)
        event = await fetch_one(
            conn,
            """
            SELECT e.*, r.short_ref AS receipt_ref, r.summary AS receipt_summary FROM business_event e
            LEFT JOIN confirmation_receipt r ON r.business_event_id = e.id
            WHERE e.id = :id OR r.id = :id
            """,
            {"id": tid},
        )
        if event is None:
            # Also accept a domain row id (sale, payment, arrival) through its business_event_id.
            for table in ("sale", "payment", "arrival", "opening_entry", "settlement", "stock_return"):
                exists = await fetch_one(conn, "SELECT to_regclass(:t) IS NOT NULL AS ok", {"t": table})
                if not exists or not exists["ok"]:
                    continue
                row = await fetch_one(conn, f"SELECT business_event_id FROM {table} WHERE id = :id", {"id": tid})
                if row is not None:
                    return await self._event(conn, str(row["business_event_id"]))
            raise validation({"target_id": "Choose a saved record from this business."})
        return event

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        """Row locks held for the whole confirm transaction (outside the preview savepoint): lots asc, parties asc."""
        event = await self._event(conn, payload["target_id"])
        await execute(conn, "SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))", {"k": f"amend:{event['id']}"})
        lots, parties = await _event_aggregates(conn, event["id"])
        rhandler, rpayload = None, None
        handler = AMENDABLE.get(event["kind"])
        if handler is not None and payload["action"] == "replace":
            try:
                rkind, raw = await handler.replacement(conn, event, payload["replacement"] or {})
                rhandler = HANDLERS[rkind]
                rpayload = rhandler.normalize(raw)
            except AppError:
                rhandler = None  # evaluate reports the validation problem
        if rpayload:
            for key in ("lot_id",):
                if rpayload.get(key):
                    lots.add(UUID(str(rpayload[key])))
            for key in ("party_id", "buyer_id", "farmer_id"):
                if rpayload.get(key):
                    parties.add(UUID(str(rpayload[key])))
        if rhandler is not None and rhandler.kind == "settlement" and rpayload is not None:
            # A settlement locks every lot of its farmer; take them all here so no lot is locked after a party.
            farmer = rpayload.get("farmer_id")
            if not farmer and rpayload.get("lot_id"):
                farmer = await scalar(
                    conn, "SELECT farmer_id FROM lot WHERE id = :id", {"id": UUID(str(rpayload["lot_id"]))}
                )
            if farmer:
                for r in await fetch_all(conn, "SELECT id FROM lot WHERE farmer_id = :f", {"f": UUID(str(farmer))}):
                    lots.add(r["id"])
        # Lots first (so their sales cannot change underneath), then read their buyers, then parties.
        for lot_id in sorted(lots):
            row = await fetch_one(conn, "SELECT farmer_id FROM lot WHERE id = :id FOR UPDATE", {"id": lot_id})
            if row:
                parties.add(row["farmer_id"])
        if lots and await scalar(conn, "SELECT to_regclass('sale') IS NOT NULL"):
            # The sale-reversal commission true-up writes to the last live buyer after the reversal; match
            # reverse_money_event's own lock set: every buyer on those lots.
            for r in await fetch_all(
                conn,
                "SELECT DISTINCT buyer_id FROM sale s WHERE s.lot_id = ANY(:lots)",
                {"lots": sorted(lots)},
            ):
                parties.add(r["buyer_id"])
        for party_id in sorted(parties):
            await execute(conn, "SELECT id FROM party WHERE id = :id FOR UPDATE", {"id": party_id})
        if rhandler is not None and rpayload is not None:
            await rhandler.lock(conn, ctx, rpayload)  # rows above are already held; adds kind-specific locks

    async def _common(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> tuple:
        event = await self._event(conn, payload["target_id"])
        handler = AMENDABLE.get(event["kind"])
        if handler is None:
            raise validation({"target_id": f"Corrections for '{event['kind']}' records are not available."})
        done = await fetch_one(conn, "SELECT id FROM amendment_link WHERE original_event_id = :ev", {"ev": event["id"]})
        if done is not None:
            raise conflict("already_amended", "This record was already corrected; correct the newer record instead.")
        jrow = await fetch_one(
            conn, "SELECT effective_date FROM journal WHERE business_event_id = :ev", {"ev": event["id"]}
        )
        effective: date = jrow["effective_date"] if jrow else event["effective_date"]
        return event, handler, effective

    async def _replacement_eval(
        self,
        conn: AsyncConnection,
        ctx: WorkspaceContext,
        event: dict[str, Any],
        handler: AmendKind,
        fields: dict[str, Any],
    ) -> tuple[str, dict[str, Any], Evaluation]:
        rkind, raw = await handler.replacement(conn, event, fields)
        rhandler = HANDLERS[rkind]
        rpayload = rhandler.normalize(raw)
        from app.dayclose.merge import reject_merged_parties

        await reject_merged_parties(conn, rkind, rpayload)
        await rhandler.lock(conn, ctx, rpayload)
        rev = await rhandler.evaluate(conn, ctx, rpayload)
        if rev.preview.get("missing_fields"):
            raise validation(
                {"replacement": "Corrected record is incomplete: " + ", ".join(rev.preview["missing_fields"])}
            )
        return rkind, rpayload, rev

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        event, handler, effective = await self._common(conn, ctx, payload)
        # Simulate reversal + replacement in a savepoint so blocked reversals and stock checks show in the preview.
        nested = await conn.begin_nested()
        try:
            sim_event = await _insert_event(conn, ctx, "amendment", f"amend-sim:{uuid.uuid4()}", effective)
            reversal = await handler.reverse(conn, ctx, event, sim_event, payload["replacement"])
            # Post the reversal journal too, so the replacement is evaluated against the same state as at commit.
            await post_journal(
                conn,
                ctx.workspace_id,
                sim_event,
                reversal,
                effective_date=effective,
                posting_date=today_kolkata(),
                memo="amendment preview (rolled back)",
            )
            repl_preview = None
            if payload["action"] == "replace":
                _, _, rev = await self._replacement_eval(conn, ctx, event, handler, payload["replacement"])
                repl_preview = _strip(rev.preview)
        finally:
            await nested.rollback()
        orig_day = await fetch_one(
            conn,
            "SELECT status FROM business_day WHERE workspace_id = :ws AND local_date = :d",
            {"ws": ctx.workspace_id, "d": event["posting_date"]},
        )
        today = today_kolkata()
        prior = event["posting_date"] < today or bool(
            orig_day and orig_day["status"] in ("closed", "closed_with_amendments")
        )
        effects = [
            f"Reverses {event['receipt_ref'] or event['kind']} with a linked entry; the original stays on record.",
            "A record reversal is not a refund: no money is paid back by this entry.",
        ]
        if repl_preview:
            effects.append(f"Replacement: {repl_preview.get('summary')}.")
        if prior:
            effects.append(
                f"Prior-period adjustment: effective {effective.isoformat()}, posted {today.isoformat()}. "
                "Not counted as today's new trade."
            )
        journal = [ln.wire() for ln in reversal] + (repl_preview or {}).get("journal_lines", [])
        preview = _preview(
            f"Correct {event['receipt_ref'] or event['kind']}: {payload['action']}",
            effects=effects,
            journal_lines=journal,
            original={
                "business_event_id": str(event["id"]),
                "receipt_ref": event["receipt_ref"],
                "kind": event["kind"],
                "summary": event["receipt_summary"],
                "fields": await self._fields(conn, event),
                "effective_date": effective.isoformat(),
                "posting_date": event["posting_date"].isoformat(),
            },
            replacement={
                "summary": repl_preview.get("summary"),
                "fields": payload["replacement"],
                "preview": repl_preview,
            }
            if repl_preview
            else None,
            action=payload["action"],
            reason=payload["reason"],
            effective_date=effective.isoformat(),
            posting_date=today.isoformat(),
            prior_period=prior,
            links={"original_ref": event["receipt_ref"], "reversal_ref": None, "replacement_ref": None},
        )
        return Evaluation(
            preview,
            {
                "event": event,
                "handler": handler,
                "effective": effective,
                "prior": prior,
                "reversal_wire": [ln.wire() for ln in reversal],
                "replacement_preview": repl_preview,
            },
        )

    async def _fields(self, conn: AsyncConnection, event: dict[str, Any]) -> dict[str, Any] | None:
        try:
            return await _original_payload(conn, event)
        except AppError:
            return None

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        event, handler, effective = ev.plan["event"], ev.plan["handler"], ev.plan["effective"]
        lines = await handler.reverse(conn, ctx, event, info.event_id, payload["replacement"])
        if [ln.wire() for ln in lines] != ev.plan["reversal_wire"]:
            raise conflict(
                "preview_changed",
                "Something changed since this preview. Refresh it and confirm again.",
                {"changed": ["reversal"]},
            )
        journal_id = await post_journal(
            conn,
            ctx.workspace_id,
            info.event_id,
            lines,
            effective_date=effective,
            posting_date=info.posting_date,
            memo=f"Reversal of {event['receipt_ref'] or event['id']}: {payload['reason']}"[:300],
        )
        replacement_event = None
        replacement_journal = None
        replacement_result = None
        if payload["action"] == "replace":
            rkind, rpayload, rev = await self._replacement_eval(conn, ctx, event, handler, payload["replacement"])
            now_preview, then = _strip(rev.preview), ev.plan["replacement_preview"] or {}
            if _hash(now_preview) != _hash(then):
                changed = sorted(k for k in set(now_preview) | set(then) if now_preview.get(k) != then.get(k))
                raise conflict(
                    "preview_changed",
                    "Something changed since this preview. Refresh it and confirm again.",
                    {"changed": changed},
                )
            # Same kind as the original so it can itself be corrected; the key marks it as a replacement and its
            # effective date keeps it out of today's trade volume.
            replacement_event = await _insert_event(conn, ctx, rkind, f"amend-repl:{info.event_id}", effective)
            _, replacement_result = await HANDLERS[rkind].commit(
                conn,
                ctx,
                rpayload,
                rev,
                CommitInfo(
                    event_id=replacement_event,
                    receipt_ref=info.receipt_ref,
                    posting_date=info.posting_date,
                    effective_date=effective,
                ),
            )
            jr = await fetch_one(
                conn, "SELECT id FROM journal WHERE business_event_id = :ev", {"ev": replacement_event}
            )
            replacement_journal = jr["id"] if jr else None
        link_id = uuid.uuid4()
        await execute(
            conn,
            """
            INSERT INTO amendment_link (workspace_id, id, amendment_event_id, original_event_id, reversal_journal_id,
                                        replacement_journal_id, action, reason, original_effective_date,
                                        posting_date, prior_period, created_by)
            VALUES (:ws, :id, :aev, :oev, :j, :rj, :act, :reason, :eff, :post, :prior, :by)
            """,
            {
                "ws": ctx.workspace_id,
                "id": link_id,
                "aev": info.event_id,
                "oev": event["id"],
                "j": journal_id,
                "rj": replacement_journal,
                "act": payload["action"],
                "reason": payload["reason"],
                "eff": effective,
                "post": info.posting_date,
                "prior": ev.plan["prior"],
                "by": ctx.user_id,
            },
        )
        await execute(
            conn,
            "UPDATE business_day SET status = 'closed_with_amendments' WHERE local_date = :d AND status = 'closed'",
            {"d": event["posting_date"]},
        )
        if ctx.role_preset != "owner":
            await notify_owners(
                conn,
                ctx.workspace_id,
                logical_key=f"amendment:{event['id']}",
                kind="amendment",
                title=f"Correction saved for {event['receipt_ref'] or event['kind']}",
                body=f"{payload['action'].capitalize()} by a staff member. Reason: {payload['reason']}",
                target_type="receipt",
                target_id=info.receipt_ref,
            )
        await audit(
            conn,
            ctx,
            ctx.user_id,
            "record.amended",
            "business_event",
            event["id"],
            after={
                "amendment_event_id": str(info.event_id),
                "action": payload["action"],
                "replacement_event_id": str(replacement_event) if replacement_event else None,
                "prior_period": ev.plan["prior"],
            },
        )
        links = {
            **ev.preview["links"],
            "reversal_ref": info.receipt_ref,
            "replacement_ref": info.receipt_ref if replacement_event else None,
        }
        return (
            f"Correction saved for {event['receipt_ref'] or event['kind']}.",
            {
                "amendment": {
                    "id": str(link_id),
                    "original": ev.preview["original"],
                    "links": links,
                    "replacement_event_id": str(replacement_event) if replacement_event else None,
                    "replacement": replacement_result,
                    "effective_date": ev.preview["effective_date"],
                    "posting_date": ev.preview["posting_date"],
                    "prior_period": ev.plan["prior"],
                }
            },
        )


HANDLERS["amendment"] = Amendment()
DRAFT_CAPABILITY["amendment"] = "amend_finalised"
