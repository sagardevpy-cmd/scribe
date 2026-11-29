from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.context import WorkspaceContext
from app.db import execute, fetch_one
from app.domain.accounting import (
    account_balance,
    charge_share_paise,
    cumulative_fee_paise,
    live,
    lock_lots,
    lock_parties,
    lot_commission_posted,
)
from app.domain.conversions import current_conversion
from app.domain.draft_kinds import CommitInfo, DraftKind, Evaluation, _preview, _unknown, rupees
from app.domain.ledger import Line, post_journal
from app.domain.lots import lot_stock
from app.domain.parties import load_party
from app.domain.values import (
    UNITS,
    ValueProblem,
    dec_str,
    line_amount_paise,
    parse_paise,
    parse_quantity,
    parse_rupee_rate,
    rate_str,
)
from app.errors import conflict, validation
from app.identity import Actor

PAYMENT_MODES = ("credit", "cash", "upi", "bank")
DEAL_MODES = ("full_settlement", "fee_only")


def _opt_uuid(raw: dict[str, Any], key: str, errors: dict[str, str], label: str) -> str | None:
    value = raw.get(key)
    if value in (None, ""):
        return None
    try:
        return str(UUID(str(value)))
    except ValueError:
        errors[key] = f"Choose a valid {label}."
        return None


async def load_sale(conn: AsyncConnection, sale_id: UUID) -> dict[str, Any] | None:
    r = await fetch_one(
        conn,
        """
        SELECT s.*, l.short_ref AS lot_ref, l.crop, f.short_ref AS farmer_ref, f.display_name AS farmer_name,
               b.short_ref AS buyer_ref, b.display_name AS buyer_name
        FROM sale s JOIN lot l ON l.id = s.lot_id JOIN party f ON f.id = s.farmer_id JOIN party b ON b.id = s.buyer_id
        WHERE s.id = :id
        """,
        {"id": sale_id},
    )
    if r is None:
        return None
    return {
        "id": str(r["id"]),
        "lot": {"id": str(r["lot_id"]), "short_ref": r["lot_ref"], "crop": r["crop"]},
        "farmer": {"id": str(r["farmer_id"]), "short_ref": r["farmer_ref"], "display_name": r["farmer_name"]},
        "buyer": {"id": str(r["buyer_id"]), "short_ref": r["buyer_ref"], "display_name": r["buyer_name"]},
        "deal_mode": r["deal_mode"],
        "quantity": dec_str(r["quantity"]),
        "unit": r["unit"],
        "rate_rupees": rate_str(r["rate_rupees"]),
        "price_unit": r["price_unit"],
        "conversion": (
            {
                "id": str(r["conversion_id"]),
                "factor": dec_str(Decimal(r["conversion_factor"])),
                "version": r["conversion_version"],
                "priced_quantity": dec_str(Decimal(r["priced_quantity"])),
            }
            if r["conversion_id"]
            else None
        ),
        "gross_paise": str(r["gross_paise"]),
        "farmer_fee_paise": str(r["farmer_fee_paise"]),
        "buyer_fee_paise": str(r["buyer_fee_paise"]),
        "buyer_labour_paise": str(r["buyer_labour_paise"]),
        "buyer_transport_paise": str(r["buyer_transport_paise"]),
        "payment_mode": r["payment_mode"],
        "amount_received_paise": str(r["amount_received_paise"]),
        "business_event_id": str(r["business_event_id"]),
        "effective_date": r["effective_date"].isoformat(),
    }


async def buyer_charge_deltas(
    conn: AsyncConnection, lot_id: UUID, sold_after: Decimal, prior: dict[str, Any]
) -> dict[str, int]:
    """Buyer-paid labour/transport kept on the lot, charged to buyers in proportion to cumulative sold quantity.

    Each category posts the delta between its cumulative share (ROUND_HALF_UP to paise; the full amount once the
    received quantity is sold) and what live sales already charged.
    """
    row = await fetch_one(
        conn,
        f"""
        SELECT coalesce((SELECT sum(amount_paise) FROM lot_charge c
                         WHERE lot_id = :lot AND payer = 'buyer' AND category = 'labour' AND {live("c")}), 0)
                 AS labour,
               coalesce((SELECT sum(amount_paise) FROM lot_charge c
                         WHERE lot_id = :lot AND payer = 'buyer' AND category = 'transport' AND {live("c")}), 0)
                 AS transport,
               coalesce((SELECT sum(quantity) FROM arrival a WHERE lot_id = :lot AND {live("a")}), 0) AS received
        """,
        {"lot": lot_id},
    )
    assert row is not None
    received = Decimal(row["received"])
    out = {}
    for cat, posted_key in (("labour", "bl"), ("transport", "bt")):
        total = int(row[cat])
        out[cat] = max(0, charge_share_paise(total, sold_after, received) - int(prior[posted_key]))
    return out


class SaleDraft(DraftKind):
    kind = "sale"
    KEYS: ClassVar[set[str]] = {
        "lot_id",
        "buyer_id",
        "quantity",
        "rate_rupees",
        "price_unit",
        "payment_mode",
        "amount_received_paise",
        "source_message_id",
        "deal_mode",
    }

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        out: dict[str, Any] = {
            "lot_id": _opt_uuid(raw, "lot_id", errors, "lot"),
            "buyer_id": _opt_uuid(raw, "buyer_id", errors, "buyer"),
            "source_message_id": _opt_uuid(raw, "source_message_id", errors, "source message"),
        }
        quantity = raw.get("quantity")
        if quantity is not None and (not isinstance(quantity, str) or not quantity.strip()):
            errors["quantity"] = 'Enter the quantity as text, for example "12".'
        out["quantity"] = quantity.strip() if isinstance(quantity, str) and quantity.strip() else None
        rate = raw.get("rate_rupees")
        out["rate_rupees"] = None
        if rate is not None:
            try:
                r = parse_rupee_rate(rate)
                if r <= 0:
                    raise ValueProblem("Rate must be greater than zero.")
                out["rate_rupees"] = rate_str(r)
            except ValueProblem as exc:
                errors["rate_rupees"] = str(exc)
        price_unit = raw.get("price_unit")
        if price_unit is not None and price_unit not in UNITS:
            errors["price_unit"] = "Choose crate, peti, bag, kg or quintal."
        out["price_unit"] = price_unit
        mode = raw.get("payment_mode")
        if mode is not None and mode not in PAYMENT_MODES:
            errors["payment_mode"] = "Choose credit, cash, upi or bank."
        out["payment_mode"] = mode
        out["amount_received_paise"] = None
        received = raw.get("amount_received_paise")
        if received is not None:
            if mode == "credit":
                errors["amount_received_paise"] = "A credit sale has no amount received; record a collection."
            else:
                try:
                    out["amount_received_paise"] = str(parse_paise(received, "Amount received", allow_zero=False))
                except ValueProblem as exc:
                    errors["amount_received_paise"] = str(exc)
        deal = raw.get("deal_mode")
        if deal is not None and deal not in DEAL_MODES:
            errors["deal_mode"] = "Choose full_settlement or fee_only."
        out["deal_mode"] = deal
        if errors:
            raise validation(errors)
        return out

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        parties: list[UUID] = []
        if payload["lot_id"]:
            lot_id = UUID(payload["lot_id"])
            await lock_lots(conn, [lot_id])
            lot = await fetch_one(conn, "SELECT farmer_id FROM lot WHERE id = :id", {"id": lot_id})
            if lot:
                parties.append(lot["farmer_id"])
        if payload["buyer_id"]:
            parties.append(UUID(payload["buyer_id"]))
        await lock_parties(conn, parties)

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        missing: list[str] = []
        warnings: list[str] = []
        for key in ("lot_id", "buyer_id", "quantity", "rate_rupees", "payment_mode"):
            if payload[key] is None:
                missing.append(key)
        ws = await fetch_one(conn, "SELECT configuration FROM workspace WHERE id = :id", {"id": ctx.workspace_id})
        assert ws is not None
        lot = None
        farmer = None
        if payload["lot_id"]:
            lot = await fetch_one(conn, "SELECT * FROM lot WHERE id = :id", {"id": UUID(payload["lot_id"])})
            if lot is None:
                raise validation({"lot_id": "Choose a lot from this business."})
            if lot["status"] != "open":
                raise validation({"lot_id": "This lot is not open for sales."})
            farmer = await load_party(conn, lot["farmer_id"])
        buyer = None
        if payload["buyer_id"]:
            buyer = await load_party(conn, UUID(payload["buyer_id"]))
            if buyer is None or "buyer" not in buyer["roles"]:
                raise validation({"buyer_id": "Choose a buyer from this business."})
            if farmer and buyer["id"] == farmer["id"]:
                raise validation({"buyer_id": "The buyer cannot be the lot's own farmer."})

        base_preview: dict[str, Any] = {
            "lot": None,
            "farmer": farmer,
            "buyer": buyer,
            "payment_mode": payload["payment_mode"],
        }
        if lot is None or missing:
            if lot is not None:
                base_preview["lot"] = {"id": str(lot["id"]), "short_ref": lot["short_ref"], "crop": lot["crop"]}
                _, available = await lot_stock(conn, lot["id"])
                base_preview["unit"] = lot["unit"]
                base_preview["stock_before"] = dec_str(available)
            return Evaluation(
                _preview(
                    "Sale: some details are still needed", missing_fields=missing, warnings=warnings, **base_preview
                )
            )

        assert farmer is not None and buyer is not None
        unit = lot["unit"]
        price_unit = payload["price_unit"] or unit
        conversion = None
        if price_unit != unit:
            conversion = await current_conversion(conn, unit, price_unit)
            if conversion is None:
                raise validation(
                    {
                        "price_unit": f"This lot is counted in {unit} and no {unit} to {price_unit} conversion is "
                        f"recorded, so the rate must be per {unit}. No conversion is guessed."
                    }
                )
        try:
            quantity = parse_quantity(payload["quantity"], unit)
        except ValueProblem as exc:
            raise validation({"quantity": str(exc)}) from exc
        _, available = await lot_stock(conn, lot["id"])
        if quantity > available:
            raise conflict(
                "insufficient_stock",
                f"Only {dec_str(available)} {unit} left on lot {lot['short_ref']}.",
                {"available_quantity": dec_str(available), "requested_quantity": dec_str(quantity)},
            )
        rate = Decimal(payload["rate_rupees"])
        factor = Decimal(conversion["factor"]) if conversion else None
        priced_quantity = quantity * factor if factor is not None else quantity
        gross = line_amount_paise(priced_quantity, rate)

        deal_mode = payload["deal_mode"] or (
            "fee_only" if ws["configuration"] == "independent_broker" else "full_settlement"
        )
        prior = await fetch_one(
            conn,
            """
            SELECT coalesce(sum(gross_paise), 0) AS gross, coalesce(sum(farmer_fee_paise), 0) AS ff,
                   coalesce(sum(buyer_fee_paise), 0) AS bf, array_agg(DISTINCT deal_mode) AS modes,
                   coalesce(sum(quantity), 0) AS sold, coalesce(sum(buyer_labour_paise), 0) AS bl,
                   coalesce(sum(buyer_transport_paise), 0) AS bt
            FROM sale s WHERE lot_id = :lot AND {live}
            """.format(live=live("s")),
            {"lot": lot["id"]},
        )
        assert prior is not None
        modes = [m for m in (prior["modes"] or []) if m]
        if modes and modes != [deal_mode]:
            raise validation({"deal_mode": f"Sales on this lot are recorded as {modes[0]}; use the same deal mode."})
        commission = lot["charge_snapshot"]["commission"]
        farmer_pct = Decimal(commission.get("farmer_percent") or "0")
        buyer_pct = Decimal(commission.get("buyer_percent") or "0")
        prev_gross = int(prior["gross"])
        # Delta against fees actually posted on the live sales, so the lot total always tracks the cumulative
        # policy (also after an amendment reversed an earlier sale). Never negative: a shortfall waits for later.
        posted = await lot_commission_posted(conn, lot["id"])
        farmer_fee = max(0, cumulative_fee_paise(prev_gross + gross, farmer_pct) - posted["farmer"])
        buyer_fee = max(0, cumulative_fee_paise(prev_gross + gross, buyer_pct) - posted["buyer"])
        buyer_charges = await buyer_charge_deltas(conn, lot["id"], Decimal(prior["sold"]) + quantity, prior)

        fid, fref = UUID(farmer["id"]), farmer["short_ref"]
        bid, bref = UUID(buyer["id"]), buyer["short_ref"]
        lines: list[Line] = []
        effects = [
            f"Stock -{dec_str(quantity)} {unit} on lot {lot['short_ref']}: {dec_str(available)} -> "
            f"{dec_str(available - quantity)}."
        ]
        mode = payload["payment_mode"]
        received = 0
        if deal_mode == "full_settlement":
            buyer_total = gross + buyer_fee + sum(buyer_charges.values())
            lines.append(Line("buyer_receivable", debit_paise=gross, party_id=bid, party_ref=bref))
            lines.append(Line("farmer_payable", credit_paise=gross, party_id=fid, party_ref=fref))
            if farmer_fee:
                lines.append(Line("farmer_payable", debit_paise=farmer_fee, party_id=fid, party_ref=fref))
                lines.append(Line("commission_income", credit_paise=farmer_fee))
            if buyer_fee:
                lines.append(Line("buyer_receivable", debit_paise=buyer_fee, party_id=bid, party_ref=bref))
                lines.append(Line("commission_income", credit_paise=buyer_fee))
            for cat, amt in buyer_charges.items():
                if amt:
                    lines.append(Line("buyer_receivable", debit_paise=amt, party_id=bid, party_ref=bref))
                    lines.append(Line(f"{cat}_payable", credit_paise=amt))
            if mode != "credit":
                received = int(payload["amount_received_paise"]) if payload["amount_received_paise"] else buyer_total
                if received > buyer_total:
                    raise validation(
                        {
                            "amount_received_paise": f"More than this sale's {rupees(buyer_total)}. Record the extra "
                            "as a separate collection."
                        }
                    )
                lines.append(Line(mode, debit_paise=received))
                lines.append(Line("buyer_receivable", credit_paise=received, party_id=bid, party_ref=bref))
            effects.append(f"{buyer['display_name']} owes {rupees(buyer_total)} for this sale.")
            if received:
                effects.append(f"{rupees(received)} received now by {mode}; collected in the same entry.")
        else:
            if payload["amount_received_paise"]:
                raise validation(
                    {"amount_received_paise": "Fee-only deals do not receive produce money; record fee collections."}
                )
            if farmer_fee:
                lines.append(Line("fee_receivable", debit_paise=farmer_fee, party_id=fid, party_ref=fref))
                lines.append(Line("commission_income", credit_paise=farmer_fee))
            if buyer_fee:
                lines.append(Line("fee_receivable", debit_paise=buyer_fee, party_id=bid, party_ref=bref))
                lines.append(Line("commission_income", credit_paise=buyer_fee))
            for cat, amt in buyer_charges.items():
                if amt:
                    lines.append(Line("fee_receivable", debit_paise=amt, party_id=bid, party_ref=bref))
                    lines.append(Line(f"{cat}_payable", credit_paise=amt))
            effects.append(
                f"Fee-only deal: produce value {rupees(gross)} is informational and paid directly by the buyer "
                "to the farmer."
            )
        if farmer_fee:
            effects.append(f"Farmer commission {rupees(farmer_fee)}.")
        if buyer_fee:
            effects.append(f"Buyer commission {rupees(buyer_fee)}.")
        for cat, amt in buyer_charges.items():
            if amt:
                effects.append(f"Buyer-paid {cat} {rupees(amt)} (this sale's share of the lot's {cat}).")

        buyer_due_before = await account_balance(conn, "buyer_receivable", bid)
        farmer_payable_before = await account_balance(conn, "farmer_payable", fid)

        def delta(account: str, party: UUID) -> int:
            sign = -1 if account in ("farmer_payable",) else 1
            return sum(
                sign * (ln.debit_paise - ln.credit_paise)
                for ln in lines
                if ln.account == account and ln.party_id == party
            )

        buyer_due_after = buyer_due_before + delta("buyer_receivable", bid)
        farmer_payable_after = farmer_payable_before + delta("farmer_payable", fid)
        fee_before_b = await account_balance(conn, "fee_receivable", bid)
        fee_before_f = await account_balance(conn, "fee_receivable", fid)
        summary = (
            f"Sale: {dec_str(quantity)} {unit} {lot['crop']} ({lot['short_ref']}) to {buyer['display_name']} "
            f"({bref}) at {rupees(int(rate * 100))}/{unit} = {rupees(gross)}, {mode}"
        )
        preview = _preview(
            summary,
            effects=effects,
            journal_lines=[ln.wire() for ln in lines],
            warnings=warnings,
            missing_fields=[],
            lot={"id": str(lot["id"]), "short_ref": lot["short_ref"], "crop": lot["crop"]},
            farmer=farmer,
            buyer=buyer,
            deal_mode=deal_mode,
            quantity=dec_str(quantity),
            unit=unit,
            rate_rupees=rate_str(rate),
            price_unit=price_unit,
            priced_quantity=dec_str(priced_quantity),
            conversion=(
                {
                    "id": str(conversion["id"]),
                    "from_unit": conversion["from_unit"],
                    "to_unit": conversion["to_unit"],
                    "factor": dec_str(Decimal(conversion["factor"])),
                    "version": conversion["version"],
                    "provenance": conversion["provenance"],
                }
                if conversion
                else None
            ),
            payment_mode=mode,
            gross_paise=str(gross),
            farmer_fee_paise=str(farmer_fee),
            buyer_fee_paise=str(buyer_fee),
            buyer_labour_paise=str(buyer_charges["labour"]),
            buyer_transport_paise=str(buyer_charges["transport"]),
            buyer_total_paise=str(
                (gross if deal_mode == "full_settlement" else 0) + buyer_fee + sum(buyer_charges.values())
            ),
            amount_received_paise=str(received),
            commission={
                "farmer_percent": dec_str(farmer_pct),
                "buyer_percent": dec_str(buyer_pct),
                "rounding": "cumulative_lot_commission_round_half_up_to_whole_inr",
                "lot_gross_before_paise": str(prev_gross),
                "lot_gross_after_paise": str(prev_gross + gross),
                "lot_farmer_fee_after_paise": str(posted["farmer"] + farmer_fee),
                "lot_buyer_fee_after_paise": str(posted["buyer"] + buyer_fee),
            },
            stock_before=dec_str(available),
            stock_after=dec_str(available - quantity),
            buyer_due_before_paise=str(buyer_due_before),
            buyer_due_after_paise=str(buyer_due_after),
            farmer_payable_before_paise=str(farmer_payable_before),
            farmer_payable_after_paise=str(farmer_payable_after),
            buyer_fee_receivable_after_paise=str(fee_before_b + delta("fee_receivable", bid)),
            farmer_fee_receivable_after_paise=str(fee_before_f + delta("fee_receivable", fid)),
        )
        return Evaluation(
            preview,
            {
                "lines": lines,
                "lot": lot,
                "farmer": farmer,
                "buyer": buyer,
                "quantity": quantity,
                "rate": rate,
                "gross": gross,
                "farmer_fee": farmer_fee,
                "buyer_fee": buyer_fee,
                "buyer_charges": buyer_charges,
                "cumulative": prev_gross + gross,
                "deal_mode": deal_mode,
                "received": received,
                "price_unit": price_unit,
                "conversion": conversion,
                "priced_quantity": priced_quantity,
            },
        )

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        p = ev.plan
        ws = ctx.workspace_id
        lot, farmer, buyer = p["lot"], p["farmer"], p["buyer"]
        sale_id = uuid.uuid4()
        await execute(
            conn,
            """
            INSERT INTO sale (workspace_id, id, lot_id, farmer_id, buyer_id, deal_mode, quantity, unit, rate_rupees,
                              price_unit, gross_paise, farmer_fee_paise, buyer_fee_paise, cumulative_gross_paise,
                              buyer_labour_paise, buyer_transport_paise,
                              payment_mode, amount_received_paise, source_message_id, business_event_id,
                              effective_date, conversion_id, conversion_factor, conversion_version, priced_quantity)
            VALUES (:ws, :id, :lot, :farmer, :buyer, :deal, :q, :unit, :rate, :pu, :gross, :ff, :bf, :cum, :bl, :bt,
                    :mode, :recv, :src, :ev, :d, :cid, :cf, :cv, :pq)
            """,
            {
                "ws": ws,
                "id": sale_id,
                "lot": lot["id"],
                "farmer": UUID(farmer["id"]),
                "buyer": UUID(buyer["id"]),
                "deal": p["deal_mode"],
                "q": p["quantity"],
                "unit": lot["unit"],
                "rate": p["rate"],
                "pu": p["price_unit"],
                "cid": p["conversion"]["id"] if p["conversion"] else None,
                "cf": p["conversion"]["factor"] if p["conversion"] else None,
                "cv": p["conversion"]["version"] if p["conversion"] else None,
                "pq": p["priced_quantity"] if p["conversion"] else None,
                "gross": p["gross"],
                "ff": p["farmer_fee"],
                "bf": p["buyer_fee"],
                "bl": p["buyer_charges"]["labour"],
                "bt": p["buyer_charges"]["transport"],
                "cum": p["cumulative"],
                "mode": payload["payment_mode"],
                "recv": p["received"],
                "src": UUID(payload["source_message_id"]) if payload["source_message_id"] else None,
                "ev": info.event_id,
                "d": info.effective,
            },
        )
        await execute(
            conn,
            "INSERT INTO quantity_movement (workspace_id, id, lot_id, movement_type, quantity, business_event_id) "
            "VALUES (:ws, :id, :lot, 'sold', :q, :ev)",
            {"ws": ws, "id": uuid.uuid4(), "lot": lot["id"], "q": p["quantity"], "ev": info.event_id},
        )
        receivables: list[tuple[str, UUID, str, int]] = []
        if p["deal_mode"] == "full_settlement":
            buyer_total = p["gross"] + p["buyer_fee"] + sum(p["buyer_charges"].values())
            receivables.append(("sale", UUID(buyer["id"]), "buyer_receivable", buyer_total))
        else:
            if p["farmer_fee"]:
                receivables.append(("sale_fee_farmer", UUID(farmer["id"]), "fee_receivable", p["farmer_fee"]))
            buyer_side = p["buyer_fee"] + sum(p["buyer_charges"].values())
            if buyer_side:
                receivables.append(("sale_fee_buyer", UUID(buyer["id"]), "fee_receivable", buyer_side))
        sale_receivable_id = None
        for source, party, account, amount in receivables:
            rid = uuid.uuid4()
            if source == "sale":
                sale_receivable_id = rid
            await execute(
                conn,
                """
                INSERT INTO receivable (workspace_id, id, party_id, account, source_type, sale_id, amount_paise,
                                        effective_date, business_event_id)
                VALUES (:ws, :id, :party, :acct, :src, :sale, :amt, :d, :ev)
                """,
                {
                    "ws": ws,
                    "id": rid,
                    "party": party,
                    "acct": account,
                    "src": source,
                    "sale": sale_id,
                    "amt": amount,
                    "d": info.effective,
                    "ev": info.event_id,
                },
            )
        if p["received"]:
            payment_id = uuid.uuid4()
            await execute(
                conn,
                """
                INSERT INTO payment (workspace_id, id, kind, party_id, money_account, amount_paise, sale_id, lot_id,
                                     business_event_id, effective_date)
                VALUES (:ws, :id, 'collection', :party, :acct, :amt, :sale, :lot, :ev, :d)
                """,
                {
                    "ws": ws,
                    "id": payment_id,
                    "party": UUID(buyer["id"]),
                    "acct": payload["payment_mode"],
                    "amt": p["received"],
                    "sale": sale_id,
                    "lot": lot["id"],
                    "ev": info.event_id,
                    "d": info.effective,
                },
            )
            await execute(
                conn,
                """
                INSERT INTO allocation (workspace_id, id, payment_id, receivable_id, amount_paise, business_event_id)
                VALUES (:ws, :id, :pay, :rec, :amt, :ev)
                """,
                {
                    "ws": ws,
                    "id": uuid.uuid4(),
                    "pay": payment_id,
                    "rec": sale_receivable_id,
                    "amt": p["received"],
                    "ev": info.event_id,
                },
            )
        await execute(conn, "UPDATE lot SET version = version + 1 WHERE id = :id", {"id": lot["id"]})
        await post_journal(
            conn,
            ws,
            info.event_id,
            p["lines"],
            effective_date=info.effective,
            posting_date=info.posting_date,
            memo=f"Sale {lot['short_ref']} {dec_str(p['quantity'])} {lot['unit']} to {buyer['short_ref']}",
        )
        sale = await load_sale(conn, sale_id)
        assert sale is not None
        _, remaining = await lot_stock(conn, lot["id"])
        sale["lot_remaining_quantity"] = dec_str(remaining)
        summary = (
            f"Sale saved: {sale['quantity']} {sale['unit']} {lot['crop']} ({lot['short_ref']}) to "
            f"{buyer['display_name']} ({buyer['short_ref']}) = {rupees(p['gross'])}. "
            f"{sale['lot_remaining_quantity']} {sale['unit']} left on {lot['short_ref']}."
        )
        return summary, {"sale": sale}


async def create_sale_draft(
    engine: AsyncEngine, actor: Actor, workspace_id: UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    """Create a sale draft (no posting). Same validation/preview/confirm path as POST /api/sales/drafts."""
    from app.domain.drafts import create_draft

    return await create_draft(engine, actor, workspace_id, "sale", payload)
