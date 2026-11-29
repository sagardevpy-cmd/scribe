from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.context import WorkspaceContext, next_ref, peek_ref
from app.db import execute, fetch_all, fetch_one, jsonb
from app.domain.ledger import Line, post_journal
from app.domain.lots import load_lot, lot_stock
from app.domain.normalize import normalize_text
from app.domain.parties import find_candidates, insert_party, load_party, validate_party_payload
from app.domain.values import (
    COMMISSION_ROUNDING_POLICY,
    LINE_ROUNDING_POLICY,
    UNITS,
    ValueProblem,
    dec_str,
    line_amount_paise,
    parse_paise,
    parse_quantity,
    today_kolkata,
)
from app.errors import validation


@dataclass
class Evaluation:
    preview: dict[str, Any]
    plan: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CommitInfo:
    event_id: UUID
    receipt_ref: str
    posting_date: date
    # Set for amendment replacements: the corrected record keeps the original's effective date.
    effective_date: date | None = None

    @property
    def effective(self) -> date:
        return self.effective_date or self.posting_date


def rupees(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    paise = abs(paise)
    return f"{sign}₹{paise // 100:,}.{paise % 100:02d}"


def _uuid(raw: dict[str, Any], key: str, errors: dict[str, str], label: str) -> str | None:
    value = raw.get(key)
    if not value:
        errors[key] = f"Choose the {label}."
        return None
    try:
        return str(UUID(str(value)))
    except ValueError:
        errors[key] = f"Choose a valid {label}."
        return None


def _opt_paise(raw: dict[str, Any], key: str, errors: dict[str, str], label: str) -> str | None:
    value = raw.get(key)
    if value is None:
        return None
    try:
        return str(parse_paise(value, label))
    except ValueProblem as exc:
        errors[key] = str(exc)
        return None


def _unknown(raw: dict[str, Any], allowed: set[str], errors: dict[str, str]) -> None:
    for key in raw:
        if key not in allowed:
            errors[key] = "Unknown field."


class DraftKind:
    kind: ClassVar[str]
    # False for kinds with no stock/money effect (e.g. document delivery): they may confirm after day close.
    ECONOMIC: ClassVar[bool] = True

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        raise NotImplementedError

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        raise NotImplementedError

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        raise NotImplementedError


def _preview(summary: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "summary": summary,
        "effects": [],
        "journal_lines": [],
        "warnings": [],
        "missing_fields": [],
    }
    base.update(kw)
    return base


class PartyCreate(DraftKind):
    kind = "party_create"

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        return validate_party_payload(raw)

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        await execute(
            conn, "SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))", {"k": f"party-create:{ctx.workspace_id}"}
        )

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        candidates, same_name = await find_candidates(conn, payload)
        missing: list[str] = []
        warnings: list[str] = []
        if candidates:
            warnings.append(
                f"{len(candidates)} existing part{'y has' if len(candidates) == 1 else 'ies have'} the same name "
                "or phone. Use the existing person, or confirm that this is a different person."
            )
        if same_name and not payload.get("locality") and not payload.get("description"):
            missing.append("locality")
            warnings.append("Someone with this name already exists. Add a village/locality or description.")
        role_label = " and ".join(payload["roles"])
        place = payload.get("locality") or payload.get("description")
        name = payload["display_name"] + (f" ({place})" if place else "")
        return Evaluation(
            _preview(
                f"New {role_label}: {name}",
                effects=[f"Creates a new {role_label} profile. No stock or money changes."],
                warnings=warnings,
                missing_fields=missing,
                candidates=candidates,
                proposed_party=payload,
                proposed_short_ref=await peek_ref(conn, ctx.workspace_id, payload["roles"][0]),
            )
        )

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        party_id = await insert_party(conn, ctx.workspace_id, payload, ctx.user_id)
        party = await load_party(conn, party_id)
        assert party is not None
        return f"{' and '.join(payload['roles']).capitalize()} {party['display_name']} ({party['short_ref']}) added.", {
            "party": party
        }


def _handling(
    snapshot: dict[str, Any],
    unit: str,
    quantity: Decimal,
    transport_paise: str | None,
    labour_flat_paise: str | None,
    *,
    additional: bool,
) -> tuple[list[dict[str, Any]], list[str], list[str], dict[str, str]]:
    charges: list[dict[str, Any]] = []
    missing: list[str] = []
    warnings: list[str] = []
    errors: dict[str, str] = {}
    labour = snapshot["labour"]
    transport = snapshot["transport"]
    flat = int(labour_flat_paise) if labour_flat_paise is not None else None

    if labour["basis"] == "none":
        if flat:
            errors["labour_flat_paise"] = "This business does not charge labour."
    elif labour["basis"] == "per_unit":
        if labour["unit"] == unit:
            if flat is not None:
                errors["labour_flat_paise"] = f"Labour is charged per {unit}; a flat amount is not used."
            else:
                rate = Decimal(labour["rate_rupees"])
                charges.append(
                    {
                        "category": "labour",
                        "payer": labour["payer"],
                        "basis": "per_unit",
                        "quantity": dec_str(quantity),
                        "rate_rupees": labour["rate_rupees"],
                        "amount_paise": line_amount_paise(quantity, rate),
                    }
                )
        elif flat is None:
            missing.append("labour_flat_paise")
            warnings.append(
                f"Labour is set per {labour['unit']} but this lot is counted in {unit}. No conversion is made; "
                "enter this lot's labour amount."
            )
        else:
            charges.append(
                {
                    "category": "labour",
                    "payer": labour["payer"],
                    "basis": "explicit_amount",
                    "quantity": None,
                    "rate_rupees": None,
                    "amount_paise": flat,
                }
            )
    elif labour["basis"] == "flat_per_lot":
        if flat is None and not additional:
            missing.append("labour_flat_paise")
        elif flat is not None:
            charges.append(
                {
                    "category": "labour",
                    "payer": labour["payer"],
                    "basis": "flat_per_lot",
                    "quantity": None,
                    "rate_rupees": None,
                    "amount_paise": flat,
                }
            )

    tp = int(transport_paise) if transport_paise is not None else None
    if transport["basis"] == "none":
        if tp:
            errors["transport_paise"] = "This business does not record transport charges."
    elif tp is None:
        missing.append("transport_paise")
    else:
        charges.append(
            {
                "category": "transport",
                "payer": transport["payer"],
                "basis": "per_lot_confirmed",
                "quantity": None,
                "rate_rupees": None,
                "amount_paise": tp,
            }
        )
    for ch in charges:
        if ch["payer"] == "buyer" and ch["amount_paise"] > 0:
            warnings.append(
                f"Buyer-paid {ch['category']} of {rupees(ch['amount_paise'])} is kept on the lot and charged at sale."
            )
    return charges, missing, warnings, errors


def _charge_lines(charges: list[dict[str, Any]], farmer: dict[str, Any]) -> list[Line]:
    lines: list[Line] = []
    for ch in charges:
        if ch["payer"] != "farmer" or ch["amount_paise"] <= 0:
            continue
        payable = "labour_payable" if ch["category"] == "labour" else "transport_payable"
        lines.append(
            Line(
                "farmer_payable",
                debit_paise=ch["amount_paise"],
                party_id=UUID(farmer["id"]),
                party_ref=farmer["short_ref"],
            )
        )
        lines.append(Line(payable, credit_paise=ch["amount_paise"]))
    return lines


def _charge_effects(charges: list[dict[str, Any]]) -> list[str]:
    out = []
    for ch in charges:
        who = "farmer" if ch["payer"] == "farmer" else "buyer (at sale)"
        if ch["basis"] == "per_unit":
            detail = f"{ch['quantity']} x {rupees(int(Decimal(ch['rate_rupees']) * 100))}"
            out.append(f"{ch['category'].capitalize()} {rupees(ch['amount_paise'])} ({detail}), paid by {who}.")
        else:
            out.append(f"{ch['category'].capitalize()} {rupees(ch['amount_paise'])}, paid by {who}.")
    return out


def _wire_charges(charges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**c, "amount_paise": str(c["amount_paise"])} for c in charges]


async def _insert_arrival(
    conn: AsyncConnection,
    ctx: WorkspaceContext,
    lot_id: UUID,
    unit: str,
    quantity: Decimal,
    charges: list[dict[str, Any]],
    info: CommitInfo,
) -> UUID:
    arrival_id = uuid.uuid4()
    ws = ctx.workspace_id
    await execute(
        conn,
        "INSERT INTO arrival (workspace_id, id, lot_id, quantity, unit, business_event_id) "
        "VALUES (:ws, :id, :lot, :q, :unit, :ev)",
        {"ws": ws, "id": arrival_id, "lot": lot_id, "q": quantity, "unit": unit, "ev": info.event_id},
    )
    await execute(
        conn,
        "INSERT INTO quantity_movement (workspace_id, id, lot_id, arrival_id, movement_type, quantity, "
        "business_event_id) VALUES (:ws, :id, :lot, :arr, 'received', :q, :ev)",
        {"ws": ws, "id": uuid.uuid4(), "lot": lot_id, "arr": arrival_id, "q": quantity, "ev": info.event_id},
    )
    for ch in charges:
        await execute(
            conn,
            """
            INSERT INTO lot_charge (workspace_id, id, lot_id, arrival_id, category, payer, basis, quantity,
                                    rate_rupees, amount_paise, posted, business_event_id)
            VALUES (:ws, :id, :lot, :arr, :cat, :payer, :basis, :q, :rate, :amt, :posted, :ev)
            """,
            {
                "ws": ws,
                "id": uuid.uuid4(),
                "lot": lot_id,
                "arr": arrival_id,
                "cat": ch["category"],
                "payer": ch["payer"],
                "basis": ch["basis"],
                "q": Decimal(ch["quantity"]) if ch["quantity"] else None,
                "rate": Decimal(ch["rate_rupees"]) if ch["rate_rupees"] else None,
                "amt": ch["amount_paise"],
                "posted": ch["payer"] == "farmer" and ch["amount_paise"] > 0,
                "ev": info.event_id,
            },
        )
    return arrival_id


async def _farmer(conn: AsyncConnection, farmer_id: str, field_name: str = "farmer_id") -> dict[str, Any]:
    party = await load_party(conn, UUID(farmer_id))
    if party is None or "farmer" not in party["roles"]:
        raise validation({field_name: "Choose a farmer from this business."})
    return party


class LotIntake(DraftKind):
    kind = "lot_intake"
    KEYS: ClassVar[set[str]] = {
        "farmer_id",
        "crop",
        "quantity",
        "unit",
        "advance_context",
        "transport_paise",
        "labour_flat_paise",
    }

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        farmer_id = _uuid(raw, "farmer_id", errors, "farmer")
        crop = raw.get("crop")
        if not isinstance(crop, str) or not crop.strip() or len(crop.strip()) > 80:
            errors["crop"] = "Enter the crop (at most 80 characters)."
            crop = None
        unit = raw.get("unit")
        quantity = None
        if unit not in UNITS:
            errors["unit"] = "Choose crate, peti, bag, kg or quintal."
        else:
            try:
                quantity = dec_str(parse_quantity(raw.get("quantity"), unit))
            except ValueProblem as exc:
                errors["quantity"] = str(exc)
        adv = raw.get("advance_context")
        advance: dict[str, Any] = {"kind": "none", "amount_paise": None}
        if adv is None:
            errors["advance_context"] = "Say whether there is an advance: none, existing or new_cash."
        elif not isinstance(adv, dict) or adv.get("kind") not in ("none", "existing", "new_cash"):
            errors["advance_context.kind"] = "Choose none, existing or new_cash."
        else:
            extra = set(adv) - {"kind", "amount_paise"}
            if extra:
                errors["advance_context"] = "Unknown field."
            amount = adv.get("amount_paise")
            if adv["kind"] == "none" and amount not in (None, "0"):
                errors["advance_context.amount_paise"] = "No advance amount when there is no advance."
                amount = None
            elif amount is not None:
                try:
                    amount = str(parse_paise(amount, "Advance amount", allow_zero=False))
                except ValueProblem as exc:
                    errors["advance_context.amount_paise"] = str(exc)
                    amount = None
            advance = {"kind": adv["kind"], "amount_paise": amount if adv["kind"] != "none" else None}
        out = {
            "farmer_id": farmer_id,
            "crop": crop.strip() if isinstance(crop, str) else None,
            "quantity": quantity,
            "unit": unit,
            "advance_context": advance,
            "transport_paise": _opt_paise(raw, "transport_paise", errors, "Transport"),
            "labour_flat_paise": _opt_paise(raw, "labour_flat_paise", errors, "Labour amount"),
        }
        if errors:
            raise validation(errors)
        return out

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        await execute(conn, "SELECT id FROM party WHERE id = :id FOR UPDATE", {"id": UUID(payload["farmer_id"])})

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        farmer = await _farmer(conn, payload["farmer_id"])
        ws = await fetch_one(
            conn, "SELECT charges, settings_version FROM workspace WHERE id = :id", {"id": ctx.workspace_id}
        )
        assert ws is not None
        snapshot = {
            **ws["charges"],
            "settings_version": ws["settings_version"],
            "rounding": {"line": LINE_ROUNDING_POLICY, "commission": COMMISSION_ROUNDING_POLICY},
        }
        quantity = Decimal(payload["quantity"])
        unit = payload["unit"]
        charges, missing, warnings, errors = _handling(
            snapshot, unit, quantity, payload["transport_paise"], payload["labour_flat_paise"], additional=False
        )
        if errors:
            raise validation(errors)
        lines = _charge_lines(charges, farmer)
        advance = payload["advance_context"]
        advance_paise = None
        effects = [f"Stock +{dec_str(quantity)} {unit} {payload['crop']} on a new lot."]
        if advance["kind"] == "new_cash":
            if advance["amount_paise"] is None:
                missing.append("advance_context.amount_paise")
            else:
                advance_paise = int(advance["amount_paise"])
                lines += [
                    Line(
                        "farmer_advance_receivable",
                        debit_paise=advance_paise,
                        party_id=UUID(farmer["id"]),
                        party_ref=farmer["short_ref"],
                    ),
                    Line("cash", credit_paise=advance_paise),
                ]
                effects.append(f"New cash advance of {rupees(advance_paise)} paid to the farmer now.")
        elif advance["kind"] == "existing":
            warnings.append("An earlier advance is only noted on this lot; no new advance is recorded.")
        effects += _charge_effects(charges)
        if not lines:
            effects.append("No money entries: stock only.")
        preview = _preview(
            f"New lot: {farmer['display_name']} ({farmer['short_ref']}), {dec_str(quantity)} {unit} {payload['crop']}",
            effects=effects,
            journal_lines=[line.wire() for line in lines],
            warnings=warnings,
            missing_fields=missing,
            proposed_lot_ref=await peek_ref(conn, ctx.workspace_id, "lot"),
            farmer=farmer,
            crop=payload["crop"],
            quantity=dec_str(quantity),
            unit=unit,
            advance_context=advance,
            charge_snapshot=snapshot,
            handling_charges=_wire_charges(charges),
            stock_before="0",
            stock_after=dec_str(quantity),
        )
        return Evaluation(
            preview,
            {
                "lines": lines,
                "charges": charges,
                "snapshot": snapshot,
                "farmer": farmer,
                "quantity": quantity,
                "advance_paise": advance_paise,
            },
        )

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        plan = ev.plan
        ws = ctx.workspace_id
        lot_id = uuid.uuid4()
        ref = await next_ref(conn, ws, "lot")
        farmer = plan["farmer"]
        await execute(
            conn,
            """
            INSERT INTO lot (workspace_id, id, short_ref, farmer_id, crop, normalized_crop, unit, status,
                             charge_snapshot, charge_snapshot_version, advance_context, business_event_id, created_by)
            VALUES (:ws, :id, :ref, :farmer, :crop, :ncrop, :unit, 'open', CAST(:snap AS jsonb), :sv,
                    CAST(:adv AS jsonb), :ev, :by)
            """,
            {
                "ws": ws,
                "id": lot_id,
                "ref": ref,
                "farmer": UUID(farmer["id"]),
                "crop": payload["crop"],
                "ncrop": normalize_text(payload["crop"]),
                "unit": payload["unit"],
                "snap": jsonb(plan["snapshot"]),
                "sv": plan["snapshot"]["settings_version"],
                "adv": jsonb(payload["advance_context"]),
                "ev": info.event_id,
                "by": ctx.user_id,
            },
        )
        await _insert_arrival(conn, ctx, lot_id, payload["unit"], plan["quantity"], plan["charges"], info)
        if plan["advance_paise"]:
            await execute(
                conn,
                """
                INSERT INTO advance (workspace_id, id, farmer_id, lot_id, source, amount_paise, money_account,
                                     effective_date, business_event_id)
                VALUES (:ws, :id, :farmer, :lot, 'new_cash', :amt, 'cash', :d, :ev)
                """,
                {
                    "ws": ws,
                    "id": uuid.uuid4(),
                    "farmer": UUID(farmer["id"]),
                    "lot": lot_id,
                    "amt": plan["advance_paise"],
                    "d": info.posting_date,
                    "ev": info.event_id,
                },
            )
        await post_journal(
            conn,
            ws,
            info.event_id,
            plan["lines"],
            effective_date=info.posting_date,
            posting_date=info.posting_date,
            memo=f"Lot {ref} intake",
        )
        lot = await load_lot(conn, lot_id, pending_receipt_refs={info.event_id: info.receipt_ref})
        summary = (
            f"Lot {ref} saved: {dec_str(plan['quantity'])} {payload['unit']} {payload['crop']} from "
            f"{farmer['display_name']} ({farmer['short_ref']})."
        )
        return summary, {"lot": lot}


class LotArrival(DraftKind):
    kind = "lot_arrival"
    KEYS: ClassVar[set[str]] = {"lot_id", "quantity", "transport_paise", "labour_flat_paise"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        lot_id = _uuid(raw, "lot_id", errors, "lot")
        quantity = raw.get("quantity")
        if not isinstance(quantity, str):
            errors["quantity"] = 'Enter the quantity as text, for example "20".'
        out = {
            "lot_id": lot_id,
            "quantity": quantity,
            "transport_paise": _opt_paise(raw, "transport_paise", errors, "Transport"),
            "labour_flat_paise": _opt_paise(raw, "labour_flat_paise", errors, "Labour amount"),
        }
        if errors:
            raise validation(errors)
        return out

    async def _lot(self, conn: AsyncConnection, payload: dict[str, Any]) -> dict[str, Any]:
        lot = await fetch_one(conn, "SELECT * FROM lot WHERE id = :id", {"id": UUID(payload["lot_id"])})
        if lot is None:
            raise validation({"lot_id": "Choose a lot from this business."})
        return lot

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        lot = await fetch_one(
            conn, "SELECT farmer_id FROM lot WHERE id = :id FOR UPDATE", {"id": UUID(payload["lot_id"])}
        )
        if lot is not None:
            await execute(conn, "SELECT id FROM party WHERE id = :id FOR UPDATE", {"id": lot["farmer_id"]})

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        lot = await self._lot(conn, payload)
        if lot["status"] != "open":
            raise validation({"lot_id": "This lot is not open for new arrivals."})
        try:
            quantity = parse_quantity(payload["quantity"], lot["unit"])
        except ValueProblem as exc:
            raise validation({"quantity": str(exc)}) from exc
        farmer = await _farmer(conn, str(lot["farmer_id"]), "lot_id")
        snapshot = lot["charge_snapshot"]
        charges, missing, warnings, errors = _handling(
            snapshot, lot["unit"], quantity, payload["transport_paise"], payload["labour_flat_paise"], additional=True
        )
        if errors:
            raise validation(errors)
        lines = _charge_lines(charges, farmer)
        _, available = await lot_stock(conn, lot["id"])
        effects = [f"Stock +{dec_str(quantity)} {lot['unit']} on lot {lot['short_ref']} as a separate delivery."]
        effects += _charge_effects(charges)
        if not lines:
            effects.append("No money entries: stock only.")
        preview = _preview(
            f"Additional arrival on {lot['short_ref']}: {dec_str(quantity)} {lot['unit']} {lot['crop']}",
            effects=effects,
            journal_lines=[line.wire() for line in lines],
            warnings=warnings,
            missing_fields=missing,
            lot={"id": str(lot["id"]), "short_ref": lot["short_ref"], "crop": lot["crop"], "unit": lot["unit"]},
            farmer=farmer,
            crop=lot["crop"],
            quantity=dec_str(quantity),
            unit=lot["unit"],
            charge_snapshot=snapshot,
            handling_charges=_wire_charges(charges),
            stock_before=dec_str(available),
            stock_after=dec_str(available + quantity),
        )
        return Evaluation(preview, {"lines": lines, "charges": charges, "lot": lot, "quantity": quantity})

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        plan = ev.plan
        lot = plan["lot"]
        await _insert_arrival(conn, ctx, lot["id"], lot["unit"], plan["quantity"], plan["charges"], info)
        await execute(conn, "UPDATE lot SET version = version + 1 WHERE id = :id", {"id": lot["id"]})
        await post_journal(
            conn,
            ctx.workspace_id,
            info.event_id,
            plan["lines"],
            effective_date=info.effective,
            posting_date=info.posting_date,
            memo=f"Lot {lot['short_ref']} additional arrival",
        )
        out = await load_lot(conn, lot["id"], pending_receipt_refs={info.event_id: info.receipt_ref})
        summary = f"Arrival saved on {lot['short_ref']}: {dec_str(plan['quantity'])} {lot['unit']} {lot['crop']}."
        return summary, {"lot": out}


OPENING_KINDS = {
    "buyer_receivable": ("buyer", "owes the business"),
    "farmer_advance": ("farmer", "has an outstanding advance of"),
    "farmer_payable": ("farmer", "is owed by the business"),
}


class OpeningBalance(DraftKind):
    kind = "opening_balance"
    KEYS: ClassVar[set[str]] = {"party_id", "kind", "amount_paise", "effective_date", "source_note"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        party_id = _uuid(raw, "party_id", errors, "party")
        kind = raw.get("kind")
        if kind not in OPENING_KINDS:
            errors["kind"] = "Choose buyer_receivable, farmer_advance or farmer_payable."
        amount = None
        try:
            amount = str(parse_paise(raw.get("amount_paise"), "Amount", allow_zero=False))
        except ValueProblem as exc:
            errors["amount_paise"] = str(exc)
        eff = raw.get("effective_date")
        try:
            eff_date = date.fromisoformat(eff) if isinstance(eff, str) and len(eff) == 10 else None
        except ValueError:
            eff_date = None
        if eff_date is None:
            errors["effective_date"] = "Enter the date as YYYY-MM-DD."
        elif eff_date > today_kolkata():
            errors["effective_date"] = "An opening balance cannot be dated in the future."
        note = raw.get("source_note")
        if not isinstance(note, str) or not note.strip() or len(note.strip()) > 500:
            errors["source_note"] = "Say where this balance comes from (for example: old khata book)."
        if errors:
            raise validation(errors)
        return {
            "party_id": party_id,
            "kind": kind,
            "amount_paise": amount,
            "effective_date": eff,
            "source_note": note.strip(),
        }

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        await execute(conn, "SELECT id FROM party WHERE id = :id FOR UPDATE", {"id": UUID(payload["party_id"])})

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        party = await load_party(conn, UUID(payload["party_id"]))
        role, phrase = OPENING_KINDS[payload["kind"]]
        if party is None or role not in party["roles"]:
            raise validation({"party_id": f"Choose a {role} from this business."})
        amount = int(payload["amount_paise"])
        pid, pref = UUID(party["id"]), party["short_ref"]
        control = "opening_balance_control"
        if payload["kind"] == "buyer_receivable":
            lines = [
                Line("buyer_receivable", debit_paise=amount, party_id=pid, party_ref=pref),
                Line(control, credit_paise=amount),
            ]
        elif payload["kind"] == "farmer_advance":
            lines = [
                Line("farmer_advance_receivable", debit_paise=amount, party_id=pid, party_ref=pref),
                Line(control, credit_paise=amount),
            ]
        else:
            lines = [
                Line(control, debit_paise=amount),
                Line("farmer_payable", credit_paise=amount, party_id=pid, party_ref=pref),
            ]
        existing = await fetch_all(
            conn,
            "SELECT id, amount_paise, effective_date, source_note FROM opening_entry "
            "WHERE party_id = :pid AND kind = :kind ORDER BY effective_date, created_at, id",
            {"pid": pid, "kind": payload["kind"]},
        )
        warnings = [
            f"An opening balance of {rupees(int(e['amount_paise']))} for this party is already recorded on "
            f"{e['effective_date'].isoformat()} ({e['source_note']}). Confirm only if this is an additional amount."
            for e in existing
        ]
        preview = _preview(
            f"Opening balance: {party['display_name']} ({pref}) {phrase} {rupees(amount)} as of "
            f"{payload['effective_date']}",
            effects=[
                f"Records a prior balance from: {payload['source_note']}.",
                "No cash moves today and no income is recorded.",
            ],
            journal_lines=[line.wire() for line in lines],
            warnings=warnings,
            existing_openings=[
                {
                    "id": str(e["id"]),
                    "amount_paise": str(e["amount_paise"]),
                    "effective_date": e["effective_date"].isoformat(),
                    "source_note": e["source_note"],
                }
                for e in existing
            ],
            party=party,
            kind=payload["kind"],
            amount_paise=payload["amount_paise"],
            effective_date=payload["effective_date"],
            source_note=payload["source_note"],
        )
        return Evaluation(preview, {"lines": lines, "party": party, "amount": amount})

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        ws = ctx.workspace_id
        party = ev.plan["party"]
        entry_id = uuid.uuid4()
        eff = date.fromisoformat(payload["effective_date"])
        await execute(
            conn,
            """
            INSERT INTO opening_entry (workspace_id, id, party_id, kind, amount_paise, effective_date, source_note,
                                       business_event_id)
            VALUES (:ws, :id, :pid, :kind, :amt, :eff, :note, :ev)
            """,
            {
                "ws": ws,
                "id": entry_id,
                "pid": UUID(party["id"]),
                "kind": payload["kind"],
                "amt": ev.plan["amount"],
                "eff": eff,
                "note": payload["source_note"],
                "ev": info.event_id,
            },
        )
        if payload["kind"] == "farmer_advance":
            await execute(
                conn,
                """
                INSERT INTO advance (workspace_id, id, farmer_id, source, amount_paise, effective_date,
                                     business_event_id)
                VALUES (:ws, :id, :pid, 'opening', :amt, :eff, :ev)
                """,
                {
                    "ws": ws,
                    "id": uuid.uuid4(),
                    "pid": UUID(party["id"]),
                    "amt": ev.plan["amount"],
                    "eff": eff,
                    "ev": info.event_id,
                },
            )
        await execute(
            conn,
            """
            INSERT INTO party_opening_status (workspace_id, party_id, status) VALUES (:ws, :pid, 'known')
            ON CONFLICT (workspace_id, party_id) DO UPDATE SET updated_at = now()
            """,
            {"ws": ws, "pid": UUID(party["id"])},
        )
        await post_journal(
            conn,
            ws,
            info.event_id,
            ev.plan["lines"],
            effective_date=eff,
            posting_date=info.posting_date,
            memo=f"Opening balance for {party['short_ref']}",
        )
        result = {
            "id": str(entry_id),
            "party_id": party["id"],
            "party_ref": party["short_ref"],
            "kind": payload["kind"],
            "amount_paise": payload["amount_paise"],
            "effective_date": payload["effective_date"],
            "source_note": payload["source_note"],
        }
        return ev.preview["summary"] + ".", {"opening_balance": result}


HANDLERS: dict[str, DraftKind] = {h.kind: h for h in (PartyCreate(), LotIntake(), LotArrival(), OpeningBalance())}
