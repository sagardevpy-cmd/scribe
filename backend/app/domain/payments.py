from __future__ import annotations

import uuid
from datetime import date
from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.context import WorkspaceContext
from app.db import execute, fetch_all, fetch_one, jsonb
from app.domain.accounting import (
    MONEY_ACCOUNTS,
    account_balance,
    debt_wire,
    fifo_allocate,
    live,
    lock_lots,
    lock_parties,
    open_debts,
    outstanding_advances,
    plan_recovery,
    recovery_cap,
)
from app.domain.draft_kinds import CommitInfo, DraftKind, Evaluation, _preview, _unknown, _uuid, rupees
from app.domain.ledger import Line, post_journal
from app.domain.lots import lot_stock
from app.domain.parties import load_party
from app.domain.values import ValueProblem, dec_str, parse_paise, parse_quantity, today_kolkata
from app.errors import validation


def _amount(raw: dict[str, Any], errors: dict[str, str], key: str = "amount_paise") -> str | None:
    try:
        return str(parse_paise(raw.get(key), "Amount", allow_zero=False))
    except ValueProblem as exc:
        errors[key] = str(exc)
        return None


def _mode(raw: dict[str, Any], errors: dict[str, str]) -> str | None:
    mode = raw.get("mode")
    if mode not in MONEY_ACCOUNTS:
        errors["mode"] = "Choose cash, upi or bank."
        return None
    return mode


def _note(raw: dict[str, Any], errors: dict[str, str]) -> str | None:
    note = raw.get("note")
    if note is None:
        return None
    if not isinstance(note, str) or len(note) > 500:
        errors["note"] = "Note must be text of at most 500 characters."
        return None
    return note.strip() or None


async def _party(conn: AsyncConnection, party_id: str, role: str | None, field: str) -> dict[str, Any]:
    party = await load_party(conn, UUID(party_id))
    if party is None or (role and role not in party["roles"]):
        raise validation({field: f"Choose a {role or 'party'} from this business."})
    return party


async def _insert_payment(
    conn: AsyncConnection,
    ctx: WorkspaceContext,
    info: CommitInfo,
    *,
    kind: str,
    party_id: UUID | None,
    mode: str,
    amount: int,
    payable: int = 0,
    advance: int = 0,
    unapplied: int = 0,
    category: str | None = None,
    lot_id: UUID | None = None,
    note: str | None = None,
) -> UUID:
    pid = uuid.uuid4()
    await execute(
        conn,
        """
        INSERT INTO payment (workspace_id, id, kind, party_id, category, money_account, amount_paise, payable_paise,
                             advance_paise, unapplied_paise, lot_id, note, business_event_id, effective_date)
        VALUES (:ws, :id, :kind, :party, :cat, :acct, :amt, :pay, :adv, :un, :lot, :note, :ev, :d)
        """,
        {
            "ws": ctx.workspace_id,
            "id": pid,
            "kind": kind,
            "party": party_id,
            "cat": category,
            "acct": mode,
            "amt": amount,
            "pay": payable,
            "adv": advance,
            "un": unapplied,
            "lot": lot_id,
            "note": note,
            "ev": info.event_id,
            "d": info.effective,
        },
    )
    return pid


async def _post(conn: AsyncConnection, ctx: WorkspaceContext, info: CommitInfo, lines: list[Line], memo: str) -> None:
    await post_journal(
        conn,
        ctx.workspace_id,
        info.event_id,
        lines,
        effective_date=info.effective,
        posting_date=info.posting_date,
        memo=memo,
    )


# ---------------------------------------------------------------- collection


class Collection(DraftKind):
    kind = "collection"
    KEYS: ClassVar[set[str]] = {"party_id", "amount_paise", "mode", "allocations", "note"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        mode = raw.get("mode")
        if mode not in (*MONEY_ACCOUNTS, "party_credit"):
            errors["mode"] = "Choose cash, upi, bank, or party_credit to apply existing credit."
        out: dict[str, Any] = {
            "party_id": _uuid(raw, "party_id", errors, "buyer"),
            "amount_paise": _amount(raw, errors),
            "mode": mode,
            "note": _note(raw, errors),
            "allocations": None,
        }
        allocs = raw.get("allocations")
        if allocs is not None:
            if not isinstance(allocs, list) or len(allocs) > 200:
                errors["allocations"] = "Give a list of {debt_id, amount_paise}."
            else:
                norm = []
                seen = set()
                for i, a in enumerate(allocs):
                    if not isinstance(a, dict) or set(a) - {"debt_id", "amount_paise"}:
                        errors[f"allocations.{i}"] = "Each allocation has debt_id and amount_paise."
                        continue
                    did = _uuid(a, "debt_id", errors, "debt")
                    try:
                        amt = str(parse_paise(a.get("amount_paise"), "Allocation", allow_zero=False))
                    except ValueProblem as exc:
                        errors[f"allocations.{i}.amount_paise"] = str(exc)
                        continue
                    if did in seen:
                        errors[f"allocations.{i}.debt_id"] = "Each debt can appear once."
                    seen.add(did)
                    norm.append({"debt_id": did, "amount_paise": amt})
                out["allocations"] = norm
                if out["amount_paise"] and sum(int(a["amount_paise"]) for a in norm) > int(out["amount_paise"]):
                    errors["allocations"] = "Allocations add up to more than the amount received."
        if errors:
            raise validation(errors)
        return out

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        await lock_parties(conn, [UUID(payload["party_id"])])

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        party = await _party(conn, payload["party_id"], None, "party_id")
        pid, pref = UUID(party["id"]), party["short_ref"]
        amount = int(payload["amount_paise"])
        debts = [d for d in await open_debts(conn, pid) if d.outstanding_paise > 0]
        problems: dict[str, str] = {}
        if payload["allocations"] is None:
            plan, excess = fifo_allocate(debts, amount)
            alloc_mode = "oldest_first"
        else:
            # Fit against current balances is state-dependent: report it as a blocked preview (so a confirm that
            # no longer fits returns preview_changed with this refreshed draft) rather than rejecting the input.
            by_id = {d.debt_id: d for d in debts}
            plan = []
            for i, a in enumerate(payload["allocations"]):
                d = by_id.get(a["debt_id"])
                amt = int(a["amount_paise"])
                if d is None:
                    problems["allocations"] = f"Allocation {i + 1}: this debt is no longer open for this party."
                elif amt > d.outstanding_paise:
                    problems["allocations"] = (
                        f"Allocation {i + 1}: only {rupees(d.outstanding_paise)} is outstanding on {d.label}."
                    )
                else:
                    plan.append((d, amt))
            excess = amount - sum(a for _, a in plan)
            alloc_mode = "explicit"
        by_account: dict[str, int] = {}
        for d, a in plan:
            by_account[d.account] = by_account.get(d.account, 0) + a
        credit_before = await account_balance(conn, "party_credit", pid)
        if payload["mode"] == "party_credit":
            if amount > credit_before:
                problems["amount_paise"] = f"Only {rupees(max(0, credit_before))} of credit is available."
            elif excess:
                problems["amount_paise"] = (
                    f"Existing credit can only be applied to open dues; {rupees(excess)} has no open due to go to."
                )
            lines = [Line("party_credit", debit_paise=amount, party_id=pid, party_ref=pref)]
        else:
            lines = [Line(payload["mode"], debit_paise=amount)]
        for account in ("buyer_receivable", "fee_receivable"):
            if by_account.get(account):
                lines.append(Line(account, credit_paise=by_account[account], party_id=pid, party_ref=pref))
        warnings = list(problems.values())
        if payload["mode"] == "party_credit":
            effects = [f"{rupees(amount)} of {party['display_name']}'s existing credit applied; no new money received."]
        else:
            effects = [f"{rupees(amount)} received from {party['display_name']} ({pref}) by {payload['mode']}."]
        if excess:
            lines.append(Line("party_credit", credit_paise=excess, party_id=pid, party_ref=pref))
        if excess and payload["mode"] != "party_credit":
            warnings.append(
                f"{rupees(excess)} is more than the selected dues. It is kept as {party['display_name']}'s credit "
                "for later use; it is not income and is not refunded automatically."
            )
        for d, a in plan:
            effects.append(f"{rupees(a)} applied to {d.label}; {rupees(d.outstanding_paise - a)} left on it.")
        due_before = await account_balance(conn, "buyer_receivable", pid)
        fee_before = await account_balance(conn, "fee_receivable", pid)
        credit_change = excess - (amount if payload["mode"] == "party_credit" else 0)
        preview = _preview(
            f"Collection: {rupees(amount)} from {party['display_name']} ({pref}) by {payload['mode']}",
            effects=effects,
            journal_lines=[ln.wire() for ln in lines],
            warnings=warnings,
            missing_fields=sorted(problems),
            party=party,
            amount_paise=str(amount),
            mode=payload["mode"],
            allocation_mode=alloc_mode,
            allocations=[
                {**debt_wire(d), "amount_paise": str(a), "outstanding_after_paise": str(d.outstanding_paise - a)}
                for d, a in plan
            ],
            open_debts=[debt_wire(d) for d in debts],
            unapplied_paise=str(excess),
            buyer_due_before_paise=str(due_before),
            buyer_due_after_paise=str(due_before - by_account.get("buyer_receivable", 0)),
            fee_receivable_after_paise=str(fee_before - by_account.get("fee_receivable", 0)),
            party_credit_before_paise=str(credit_before),
            party_credit_after_paise=str(credit_before + credit_change),
        )
        return Evaluation(preview, {"lines": lines, "party": party, "plan": plan, "excess": excess, "amount": amount})

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        p = ev.plan
        party = p["party"]
        pay_id = await _insert_payment(
            conn,
            ctx,
            info,
            kind="collection",
            party_id=UUID(party["id"]),
            mode=payload["mode"],
            amount=p["amount"],
            unapplied=p["excess"],
            note=payload["note"],
        )
        for d, a in p["plan"]:
            col = "opening_entry_id" if d.debt_type == "opening" else "receivable_id"
            await execute(
                conn,
                f"""
                INSERT INTO allocation (workspace_id, id, payment_id, {col}, amount_paise, business_event_id)
                VALUES (:ws, :id, :pay, :debt, :amt, :ev)
                """,
                {
                    "ws": ctx.workspace_id,
                    "id": uuid.uuid4(),
                    "pay": pay_id,
                    "debt": UUID(d.debt_id),
                    "amt": a,
                    "ev": info.event_id,
                },
            )
        await _post(conn, ctx, info, p["lines"], f"Collection from {party['short_ref']}")
        result = {
            "payment_id": str(pay_id),
            "party_id": party["id"],
            "amount_paise": str(p["amount"]),
            "mode": payload["mode"],
            "allocations": ev.preview["allocations"],
            "unapplied_paise": str(p["excess"]),
        }
        return f"Collection saved: {rupees(p['amount'])} from {party['display_name']}.", {"collection": result}


# ---------------------------------------------------------------- payout


class Payout(DraftKind):
    kind = "payout"
    KEYS: ClassVar[set[str]] = {"farmer_id", "amount_paise", "mode", "excess_as_advance", "note"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        flag = raw.get("excess_as_advance")
        if flag is not None and not isinstance(flag, bool):
            errors["excess_as_advance"] = "Use true or false."
        out = {
            "farmer_id": _uuid(raw, "farmer_id", errors, "farmer"),
            "amount_paise": _amount(raw, errors),
            "mode": _mode(raw, errors),
            "excess_as_advance": flag,
            "note": _note(raw, errors),
        }
        if errors:
            raise validation(errors)
        return out

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        await lock_parties(conn, [UUID(payload["farmer_id"])])

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        farmer = await _party(conn, payload["farmer_id"], "farmer", "farmer_id")
        fid, fref = UUID(farmer["id"]), farmer["short_ref"]
        amount = int(payload["amount_paise"])
        payable = await account_balance(conn, "farmer_payable", fid)
        advance_before = await account_balance(conn, "farmer_advance_receivable", fid)
        from_payable = min(amount, max(0, payable))
        excess = amount - from_payable
        missing: list[str] = []
        warnings: list[str] = []
        lines: list[Line] = []
        if from_payable:
            lines.append(Line("farmer_payable", debit_paise=from_payable, party_id=fid, party_ref=fref))
        effects = [f"{rupees(amount)} paid to {farmer['display_name']} ({fref}) by {payload['mode']}."]
        if excess:
            if payload["excess_as_advance"] is not True:
                missing.append("excess_as_advance")
                warnings.append(
                    f"Only {rupees(max(0, payable))} is payable. Confirm that the extra {rupees(excess)} is a new "
                    "advance, or reduce the amount."
                )
            else:
                effects.append(f"{rupees(excess)} beyond the payable is recorded as a new advance.")
            lines.append(Line("farmer_advance_receivable", debit_paise=excess, party_id=fid, party_ref=fref))
        lines.append(Line(payload["mode"], credit_paise=amount))
        effects.append("Buyer dues are not changed by a farmer payout.")
        preview = _preview(
            f"Payout: {rupees(amount)} to {farmer['display_name']} ({fref}) by {payload['mode']}",
            effects=effects,
            journal_lines=[ln.wire() for ln in lines],
            warnings=warnings,
            missing_fields=missing,
            farmer=farmer,
            amount_paise=str(amount),
            mode=payload["mode"],
            payable_before_paise=str(payable),
            from_payable_paise=str(from_payable),
            new_advance_paise=str(excess),
            payable_after_paise=str(payable - from_payable),
            advance_after_paise=str(advance_before + excess),
        )
        return Evaluation(preview, {"lines": lines, "farmer": farmer, "from_payable": from_payable, "excess": excess})

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        p = ev.plan
        farmer = p["farmer"]
        amount = int(payload["amount_paise"])
        pay_id = await _insert_payment(
            conn,
            ctx,
            info,
            kind="payout",
            party_id=UUID(farmer["id"]),
            mode=payload["mode"],
            amount=amount,
            payable=p["from_payable"],
            advance=p["excess"],
            note=payload["note"],
        )
        if p["excess"]:
            await execute(
                conn,
                """
                INSERT INTO advance (workspace_id, id, farmer_id, source, amount_paise, money_account, effective_date,
                                     business_event_id)
                VALUES (:ws, :id, :f, 'payout_excess', :amt, :acct, :d, :ev)
                """,
                {
                    "ws": ctx.workspace_id,
                    "id": uuid.uuid4(),
                    "f": UUID(farmer["id"]),
                    "amt": p["excess"],
                    "acct": payload["mode"],
                    "d": info.effective,
                    "ev": info.event_id,
                },
            )
        await _post(conn, ctx, info, p["lines"], f"Payout to {farmer['short_ref']}")
        result = {
            "payment_id": str(pay_id),
            "farmer_id": farmer["id"],
            "amount_paise": str(amount),
            "mode": payload["mode"],
            "from_payable_paise": str(p["from_payable"]),
            "new_advance_paise": str(p["excess"]),
        }
        return f"Payout saved: {rupees(amount)} to {farmer['display_name']}.", {"payout": result}


# ---------------------------------------------------------------- advance


class Advance(DraftKind):
    kind = "advance"
    KEYS: ClassVar[set[str]] = {"farmer_id", "amount_paise", "mode", "lot_id", "note"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        out = {
            "farmer_id": _uuid(raw, "farmer_id", errors, "farmer"),
            "amount_paise": _amount(raw, errors),
            "mode": _mode(raw, errors),
            "lot_id": _uuid(raw, "lot_id", errors, "lot") if raw.get("lot_id") else None,
            "note": _note(raw, errors),
        }
        if errors:
            raise validation(errors)
        return out

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        await lock_parties(conn, [UUID(payload["farmer_id"])])

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        farmer = await _party(conn, payload["farmer_id"], "farmer", "farmer_id")
        fid, fref = UUID(farmer["id"]), farmer["short_ref"]
        if payload["lot_id"]:
            lot = await fetch_one(conn, "SELECT farmer_id FROM lot WHERE id = :id", {"id": UUID(payload["lot_id"])})
            if lot is None or lot["farmer_id"] != fid:
                raise validation({"lot_id": "Choose a lot of this farmer."})
        amount = int(payload["amount_paise"])
        before = await account_balance(conn, "farmer_advance_receivable", fid)
        lines = [
            Line("farmer_advance_receivable", debit_paise=amount, party_id=fid, party_ref=fref),
            Line(payload["mode"], credit_paise=amount),
        ]
        preview = _preview(
            f"New advance: {rupees(amount)} to {farmer['display_name']} ({fref}) by {payload['mode']}",
            effects=[f"New {payload['mode']} advance of {rupees(amount)} paid now; recovered later at settlement."],
            journal_lines=[ln.wire() for ln in lines],
            farmer=farmer,
            amount_paise=str(amount),
            mode=payload["mode"],
            advance_before_paise=str(before),
            advance_after_paise=str(before + amount),
        )
        return Evaluation(preview, {"lines": lines, "farmer": farmer, "amount": amount})

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        p = ev.plan
        farmer = p["farmer"]
        lot_id = UUID(payload["lot_id"]) if payload["lot_id"] else None
        pay_id = await _insert_payment(
            conn,
            ctx,
            info,
            kind="advance",
            party_id=UUID(farmer["id"]),
            mode=payload["mode"],
            amount=p["amount"],
            advance=p["amount"],
            lot_id=lot_id,
            note=payload["note"],
        )
        adv_id = uuid.uuid4()
        await execute(
            conn,
            """
            INSERT INTO advance (workspace_id, id, farmer_id, lot_id, source, amount_paise, money_account,
                                 effective_date, business_event_id)
            VALUES (:ws, :id, :f, :lot, 'new_cash', :amt, :acct, :d, :ev)
            """,
            {
                "ws": ctx.workspace_id,
                "id": adv_id,
                "f": UUID(farmer["id"]),
                "lot": lot_id,
                "amt": p["amount"],
                "acct": payload["mode"],
                "d": info.effective,
                "ev": info.event_id,
            },
        )
        await _post(conn, ctx, info, p["lines"], f"Advance to {farmer['short_ref']}")
        result = {
            "payment_id": str(pay_id),
            "advance_id": str(adv_id),
            "farmer_id": farmer["id"],
            "amount_paise": str(p["amount"]),
            "mode": payload["mode"],
        }
        return f"Advance saved: {rupees(p['amount'])} to {farmer['display_name']}.", {"advance": result}


# ---------------------------------------------------------------- labour/transport payment


class CostPayment(DraftKind):
    kind = "cost_payment"
    KEYS: ClassVar[set[str]] = {"category", "amount_paise", "mode", "note"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        if raw.get("category") not in ("labour", "transport"):
            errors["category"] = "Choose labour or transport."
        out = {
            "category": raw.get("category"),
            "amount_paise": _amount(raw, errors),
            "mode": _mode(raw, errors),
            "note": _note(raw, errors),
        }
        if errors:
            raise validation(errors)
        return out

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        await execute(
            conn,
            "SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))",
            {"k": f"cost-payable:{ctx.workspace_id}:{payload['category']}"},
        )

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        account = f"{payload['category']}_payable"
        amount = int(payload["amount_paise"])
        owed = await account_balance(conn, account)
        if amount > owed:
            raise validation({"amount_paise": f"Only {rupees(max(0, owed))} of {payload['category']} is owed."})
        lines = [Line(account, debit_paise=amount), Line(payload["mode"], credit_paise=amount)]
        preview = _preview(
            f"Pay {payload['category']}: {rupees(amount)} by {payload['mode']}",
            effects=[f"Settles {rupees(amount)} of {payload['category']} owed; no new expense category."],
            journal_lines=[ln.wire() for ln in lines],
            category=payload["category"],
            amount_paise=str(amount),
            mode=payload["mode"],
            owed_before_paise=str(owed),
            owed_after_paise=str(owed - amount),
        )
        return Evaluation(preview, {"lines": lines, "amount": amount})

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        amount = ev.plan["amount"]
        pay_id = await _insert_payment(
            conn,
            ctx,
            info,
            kind="cost_payment",
            party_id=None,
            mode=payload["mode"],
            amount=amount,
            category=payload["category"],
            note=payload["note"],
        )
        await _post(conn, ctx, info, ev.plan["lines"], f"{payload['category'].capitalize()} paid")
        result = {
            "payment_id": str(pay_id),
            "category": payload["category"],
            "amount_paise": str(amount),
            "mode": payload["mode"],
        }
        return f"{payload['category'].capitalize()} payment saved: {rupees(amount)}.", {"cost_payment": result}


# ---------------------------------------------------------------- settlement


class Settlement(DraftKind):
    kind = "settlement"
    KEYS: ClassVar[set[str]] = {"subject", "lot_id", "farmer_id", "business_date", "advance_ids"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        subject = raw.get("subject")
        out: dict[str, Any] = {"subject": subject, "lot_id": None, "farmer_id": None, "business_date": None}
        if subject == "lot":
            out["lot_id"] = _uuid(raw, "lot_id", errors, "lot")
        elif subject == "farmer_day":
            out["farmer_id"] = _uuid(raw, "farmer_id", errors, "farmer")
            bd = raw.get("business_date")
            try:
                out["business_date"] = date.fromisoformat(bd).isoformat() if bd else today_kolkata().isoformat()
            except (TypeError, ValueError):
                errors["business_date"] = "Use YYYY-MM-DD."
        else:
            errors["subject"] = "Choose lot or farmer_day."
        ids = raw.get("advance_ids")
        out["advance_ids"] = None
        if ids is not None:
            if not isinstance(ids, list) or len(ids) > 100:
                errors["advance_ids"] = "Give a list of advance ids to recover (may be empty)."
            else:
                norm = []
                for i, v in enumerate(ids):
                    try:
                        s = str(UUID(str(v)))
                    except ValueError:
                        errors[f"advance_ids.{i}"] = "Not a valid advance id."
                        continue
                    if s not in norm:
                        norm.append(s)
                out["advance_ids"] = norm
        if errors:
            raise validation(errors)
        return out

    async def _subject(self, conn: AsyncConnection, payload: dict[str, Any]) -> tuple[UUID, list[UUID]]:
        if payload["subject"] == "lot":
            lot = await fetch_one(conn, "SELECT farmer_id FROM lot WHERE id = :id", {"id": UUID(payload["lot_id"])})
            if lot is None:
                raise validation({"lot_id": "Choose a lot from this business."})
            return lot["farmer_id"], [UUID(payload["lot_id"])]
        fid = UUID(payload["farmer_id"])
        rows = await fetch_all(
            conn,
            f"SELECT DISTINCT lot_id FROM sale s WHERE farmer_id = :f AND effective_date = :d AND {live('s')}",
            {"f": fid, "d": date.fromisoformat(payload["business_date"])},
        )
        return fid, [r["lot_id"] for r in rows]

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        farmer_id, lot_ids = await self._subject(conn, payload)
        if payload["subject"] == "farmer_day":
            rows = await fetch_all(conn, "SELECT id FROM lot WHERE farmer_id = :f", {"f": farmer_id})
            lot_ids = [r["id"] for r in rows]
        await lock_lots(conn, lot_ids)
        await lock_parties(conn, [farmer_id])

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        farmer_id, lot_ids = await self._subject(conn, payload)
        farmer = await _party(conn, str(farmer_id), "farmer", "farmer_id")
        fid, fref = UUID(farmer["id"]), farmer["short_ref"]
        sale_filter = "s.lot_id = ANY(:lots)"
        params: dict[str, Any] = {"lots": lot_ids}
        if payload["subject"] == "farmer_day":
            sale_filter += " AND s.effective_date = :d"
            params["d"] = date.fromisoformat(payload["business_date"])
        sales = await fetch_all(
            conn,
            f"""
            SELECT s.id, s.lot_id, l.short_ref AS lot_ref, l.crop, s.quantity, s.unit, s.rate_rupees, s.gross_paise,
                   s.farmer_fee_paise, s.deal_mode, s.effective_date, b.short_ref AS buyer_ref,
                   b.display_name AS buyer_name
            FROM sale s JOIN lot l ON l.id = s.lot_id JOIN party b ON b.id = s.buyer_id
            WHERE {sale_filter} AND s.deal_mode = 'full_settlement' AND {live("s")}
              AND NOT EXISTS (SELECT 1 FROM settlement_item i JOIN settlement st ON st.id = i.settlement_id
                              WHERE i.sale_id = s.id AND {live("st")})
            ORDER BY s.created_at, s.id
            """,
            params,
        )
        if not sales:
            raise validation({"subject": "There are no unsettled full-settlement sales to settle."})
        charges = await fetch_all(
            conn,
            f"""
            SELECT c.id, c.category, c.amount_paise FROM lot_charge c
            WHERE c.lot_id = ANY(:lots) AND c.payer = 'farmer' AND c.posted AND c.amount_paise > 0 AND {live("c")}
              AND NOT EXISTS (SELECT 1 FROM settlement_item i JOIN settlement st ON st.id = i.settlement_id
                              WHERE i.lot_charge_id = c.id AND {live("st")})
            ORDER BY c.created_at, c.id
            """,
            {"lots": list({s["lot_id"] for s in sales})},
        )
        adjustments = await fetch_all(
            conn,
            f"""
            SELECT c.id, c.amount_paise FROM commission_adjustment c
            WHERE c.lot_id = ANY(:lots) AND c.side = 'farmer' AND {live("c")}
              AND NOT EXISTS (SELECT 1 FROM settlement_item i JOIN settlement st ON st.id = i.settlement_id
                              WHERE i.commission_adjustment_id = c.id AND {live("st")})
            ORDER BY c.created_at, c.id
            """,
            {"lots": list({s["lot_id"] for s in sales})},
        )
        gross = sum(int(s["gross_paise"]) for s in sales)
        fee = sum(int(s["farmer_fee_paise"]) for s in sales) + sum(int(a["amount_paise"]) for a in adjustments)
        labour = sum(int(c["amount_paise"]) for c in charges if c["category"] == "labour")
        transport = sum(int(c["amount_paise"]) for c in charges if c["category"] == "transport")
        proceeds = gross - fee - labour - transport
        payable = await account_balance(conn, "farmer_payable", fid)
        cap = recovery_cap(proceeds, payable)
        advances = await outstanding_advances(conn, fid)
        by_id = {a["advance_id"]: a for a in advances}
        missing: list[str] = []
        warnings: list[str] = []
        selected = payload["advance_ids"]
        if selected is None:
            selected = []
            if advances:
                missing.append("advance_ids")
                warnings.append("Choose which outstanding advances to recover (or none).")
        for aid in selected:
            if aid not in by_id:
                raise validation({"advance_ids": "Choose only this farmer's outstanding advances."})
        recoveries = plan_recovery([(a, int(by_id[a]["outstanding_paise"])) for a in selected], cap)
        recovery = sum(a for _, a in recoveries)
        selected_total = sum(int(by_id[a]["outstanding_paise"]) for a in selected)
        if selected_total > recovery:
            warnings.append(
                f"{rupees(selected_total - recovery)} of the selected advance is not covered and carries forward."
            )
        if proceeds < 0:
            warnings.append(f"Costs exceed proceeds by {rupees(-proceeds)}. Shown as negative; no loan is created.")
        net = proceeds - recovery
        lines: list[Line] = []
        if recovery:
            lines = [
                Line("farmer_payable", debit_paise=recovery, party_id=fid, party_ref=fref),
                Line("farmer_advance_receivable", credit_paise=recovery, party_id=fid, party_ref=fref),
            ]
        lot_refs = sorted({s["lot_ref"] for s in sales})
        subject_label = (
            f"lot {lot_refs[0]}"
            if payload["subject"] == "lot"
            else f"{payload['business_date']} ({', '.join(lot_refs)})"
        )
        recovered_by_id = dict(recoveries)
        preview = _preview(
            f"Settlement for {farmer['display_name']} ({fref}), {subject_label}: net {rupees(net)}",
            effects=[
                f"Gross {rupees(gross)}; farmer commission {rupees(fee)}; labour {rupees(labour)}; "
                f"transport {rupees(transport)}.",
                f"Advance recovery {rupees(recovery)} (once, capped at positive available proceeds).",
                f"Net payable from this settlement {rupees(net)}.",
            ],
            journal_lines=[ln.wire() for ln in lines],
            warnings=warnings,
            missing_fields=missing,
            subject=payload["subject"],
            business_date=payload["business_date"],
            farmer=farmer,
            lots=lot_refs,
            sales=[
                {
                    "sale_id": str(s["id"]),
                    "lot_ref": s["lot_ref"],
                    "crop": s["crop"],
                    "buyer_ref": s["buyer_ref"],
                    "buyer_name": s["buyer_name"],
                    "quantity": dec_str(s["quantity"]),
                    "unit": s["unit"],
                    "rate_rupees": str(s["rate_rupees"]),
                    "gross_paise": str(s["gross_paise"]),
                    "farmer_fee_paise": str(s["farmer_fee_paise"]),
                }
                for s in sales
            ],
            gross_paise=str(gross),
            farmer_fee_paise=str(fee),
            labour_paise=str(labour),
            transport_paise=str(transport),
            proceeds_before_recovery_paise=str(proceeds),
            recovery_cap_paise=str(cap),
            outstanding_advances=advances,
            recoveries=[
                {
                    "advance_id": aid,
                    "amount_paise": str(amt),
                    "outstanding_after_paise": str(int(by_id[aid]["outstanding_paise"]) - amt),
                }
                for aid, amt in recoveries
            ],
            recovery_paise=str(recovery),
            advance_remaining_paise=str(
                sum(int(a["outstanding_paise"]) for a in advances) - sum(recovered_by_id.values())
            ),
            net_paise=str(net),
            farmer_payable_before_paise=str(payable),
            farmer_payable_after_paise=str(payable - recovery),
        )
        return Evaluation(
            preview,
            {
                "lines": lines,
                "farmer": farmer,
                "sales": sales,
                "charges": charges,
                "adjustments": adjustments,
                "recoveries": recoveries,
                "totals": (gross, fee, labour, transport, proceeds, recovery, net),
            },
        )

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        p = ev.plan
        ws = ctx.workspace_id
        farmer = p["farmer"]
        gross, fee, labour, transport, proceeds, recovery, net = p["totals"]
        sid = uuid.uuid4()
        bdate = date.fromisoformat(payload["business_date"]) if payload["business_date"] else info.effective
        await execute(
            conn,
            """
            INSERT INTO settlement (workspace_id, id, subject_type, lot_id, farmer_id, business_date, gross_paise,
                                    farmer_fee_paise, labour_paise, transport_paise, proceeds_paise, recovery_paise,
                                    net_paise, snapshot, business_event_id)
            VALUES (:ws, :id, :st, :lot, :f, :bd, :g, :fee, :lab, :tr, :pr, :rec, :net, CAST(:snap AS jsonb), :ev)
            """,
            {
                "ws": ws,
                "id": sid,
                "st": payload["subject"],
                "lot": UUID(payload["lot_id"]) if payload["lot_id"] else None,
                "f": UUID(farmer["id"]),
                "bd": bdate,
                "g": gross,
                "fee": fee,
                "lab": labour,
                "tr": transport,
                "pr": proceeds,
                "rec": recovery,
                "net": net,
                "snap": jsonb(ev.preview),
                "ev": info.event_id,
            },
        )
        for s in p["sales"]:
            await execute(
                conn,
                "INSERT INTO settlement_item (workspace_id, id, settlement_id, item_type, sale_id) "
                "VALUES (:ws, :id, :sid, 'sale', :x)",
                {"ws": ws, "id": uuid.uuid4(), "sid": sid, "x": s["id"]},
            )
        for c in p["charges"]:
            await execute(
                conn,
                "INSERT INTO settlement_item (workspace_id, id, settlement_id, item_type, lot_charge_id) "
                "VALUES (:ws, :id, :sid, 'lot_charge', :x)",
                {"ws": ws, "id": uuid.uuid4(), "sid": sid, "x": c["id"]},
            )
        for a in p["adjustments"]:
            await execute(
                conn,
                "INSERT INTO settlement_item (workspace_id, id, settlement_id, item_type, commission_adjustment_id) "
                "VALUES (:ws, :id, :sid, 'commission_adjustment', :x)",
                {"ws": ws, "id": uuid.uuid4(), "sid": sid, "x": a["id"]},
            )
        for aid, amt in p["recoveries"]:
            await execute(
                conn,
                "INSERT INTO advance_recovery (workspace_id, id, settlement_id, advance_id, amount_paise, "
                "business_event_id) VALUES (:ws, :id, :sid, :adv, :amt, :ev)",
                {"ws": ws, "id": uuid.uuid4(), "sid": sid, "adv": UUID(aid), "amt": amt, "ev": info.event_id},
            )
        await _post(conn, ctx, info, p["lines"], f"Settlement for {farmer['short_ref']}")
        result = {
            "settlement_id": str(sid),
            "subject": payload["subject"],
            "farmer_id": farmer["id"],
            "lots": ev.preview["lots"],
            "gross_paise": str(gross),
            "farmer_fee_paise": str(fee),
            "labour_paise": str(labour),
            "transport_paise": str(transport),
            "proceeds_before_recovery_paise": str(proceeds),
            "recovery_paise": str(recovery),
            "net_paise": str(net),
        }
        return f"Settlement saved for {farmer['display_name']}: net {rupees(net)}.", {"settlement": result}


# ---------------------------------------------------------------- stock return


class LotReturn(DraftKind):
    kind = "lot_return"
    KEYS: ClassVar[set[str]] = {"lot_id", "quantity", "reason"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        _unknown(raw, self.KEYS, errors)
        q = raw.get("quantity")
        if not isinstance(q, str) or not q.strip():
            errors["quantity"] = 'Enter the quantity as text, for example "5".'
        reason = raw.get("reason")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 300:
            errors["reason"] = "Say why the goods are returned (at most 300 characters)."
        out = {
            "lot_id": _uuid(raw, "lot_id", errors, "lot"),
            "quantity": q.strip() if isinstance(q, str) else None,
            "reason": reason.strip() if isinstance(reason, str) else None,
        }
        if errors:
            raise validation(errors)
        return out

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        await lock_lots(conn, [UUID(payload["lot_id"])])

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        lot = await fetch_one(conn, "SELECT * FROM lot WHERE id = :id", {"id": UUID(payload["lot_id"])})
        if lot is None:
            raise validation({"lot_id": "Choose a lot from this business."})
        try:
            q = parse_quantity(payload["quantity"], lot["unit"])
        except ValueProblem as exc:
            raise validation({"quantity": str(exc)}) from exc
        _, available = await lot_stock(conn, lot["id"])
        if q > available:
            raise validation({"quantity": f"Only {dec_str(available)} {lot['unit']} are available to return."})
        preview = _preview(
            f"Return {dec_str(q)} {lot['unit']} {lot['crop']} from lot {lot['short_ref']} to the farmer",
            effects=[
                f"Stock -{dec_str(q)} {lot['unit']} as a return: {dec_str(available)} -> {dec_str(available - q)}.",
                "Not a sale and not a payment; no money entries.",
            ],
            lot={"id": str(lot["id"]), "short_ref": lot["short_ref"], "crop": lot["crop"], "unit": lot["unit"]},
            quantity=dec_str(q),
            unit=lot["unit"],
            reason=payload["reason"],
            stock_before=dec_str(available),
            stock_after=dec_str(available - q),
        )
        return Evaluation(preview, {"lot": lot, "quantity": q})

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        lot, q = ev.plan["lot"], ev.plan["quantity"]
        rid = uuid.uuid4()
        await execute(
            conn,
            "INSERT INTO stock_return (workspace_id, id, lot_id, quantity, reason, business_event_id) "
            "VALUES (:ws, :id, :lot, :q, :reason, :ev)",
            {
                "ws": ctx.workspace_id,
                "id": rid,
                "lot": lot["id"],
                "q": q,
                "reason": payload["reason"],
                "ev": info.event_id,
            },
        )
        await execute(
            conn,
            "INSERT INTO quantity_movement (workspace_id, id, lot_id, movement_type, quantity, business_event_id) "
            "VALUES (:ws, :id, :lot, 'returned', :q, :ev)",
            {"ws": ctx.workspace_id, "id": uuid.uuid4(), "lot": lot["id"], "q": q, "ev": info.event_id},
        )
        await execute(conn, "UPDATE lot SET version = version + 1 WHERE id = :id", {"id": lot["id"]})
        result = {
            "return_id": str(rid),
            "lot_id": str(lot["id"]),
            "lot_ref": lot["short_ref"],
            "quantity": dec_str(q),
            "unit": lot["unit"],
            "stock_after": ev.preview["stock_after"],
        }
        return f"Return saved: {dec_str(q)} {lot['unit']} from {lot['short_ref']}.", {"lot_return": result}


PAYMENT_HANDLERS: tuple[DraftKind, ...] = (Collection(), Payout(), Advance(), CostPayment(), Settlement(), LotReturn())
