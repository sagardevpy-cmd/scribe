"""D42 per-turn business snapshot for the agent: settings, parties with balances, open lots, today's activity
and this conversation's recent records. Read-only, scoped by the trusted actor; capped in size."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from app.context import workspace_transaction
from app.db import fetch_all, fetch_one
from app.domain.accounting import live
from app.domain.draft_kinds import rupees
from app.domain.values import dec_str, today_kolkata
from app.identity import Actor

MAX_CHARS = 22_000
MAX_PARTIES = 60
MAX_LOTS = 30
MAX_RECENT = 15


def _balance_words(row: dict[str, Any]) -> str:
    parts = []
    br, fp, fa, pc = (int(row[k] or 0) for k in ("br", "fp", "fa", "pc"))
    if br > 0:
        parts.append(f"owes the business {rupees(br)}")
    elif br < 0:
        parts.append(f"business owes them {rupees(-br)} (buyer credit)")
    if fp > 0:
        parts.append(f"business must pay farmer {rupees(fp)}")
    elif fp < 0:
        parts.append(f"farmer owes the business {rupees(-fp)}")
    if fa > 0:
        parts.append(f"advance outstanding {rupees(fa)}")
    if pc > 0:
        parts.append(f"unapplied credit {rupees(pc)}")
    return "; ".join(parts) or "nothing outstanding"


async def build_snapshot(engine: AsyncEngine, actor: Actor, workspace_id: UUID, conversation_id: UUID) -> str:
    today = today_kolkata()
    async with workspace_transaction(engine, actor, workspace_id) as (conn, ctx):
        ws = await fetch_one(
            conn,
            "SELECT business_name, configuration, charges, preferred_language FROM workspace WHERE id = :id",
            {"id": workspace_id},
        )
        parties = await fetch_all(
            conn,
            f"""
            SELECT p.id, p.short_ref, p.display_name, p.original_script_name, p.locality,
                   (SELECT array_agg(r.role ORDER BY r.role) FROM party_role r WHERE r.party_id = p.id) AS roles,
                   (SELECT array_agg(a.alias) FROM party_alias a WHERE a.party_id = p.id) AS aliases,
                   coalesce(sum(jl.debit_paise - jl.credit_paise)
                            FILTER (WHERE jl.account = 'buyer_receivable'), 0) AS br,
                   coalesce(sum(jl.credit_paise - jl.debit_paise)
                            FILTER (WHERE jl.account = 'farmer_payable'), 0) AS fp,
                   coalesce(sum(jl.debit_paise - jl.credit_paise)
                            FILTER (WHERE jl.account = 'farmer_advance_receivable'), 0) AS fa,
                   coalesce(sum(jl.credit_paise - jl.debit_paise) FILTER (WHERE jl.account = 'party_credit'), 0) AS pc,
                   max(j.posted_at) AS last_activity
            FROM party p LEFT JOIN journal_line jl ON jl.party_id = p.id LEFT JOIN journal j ON j.id = jl.journal_id
            WHERE NOT EXISTS (SELECT 1 FROM party_merge m WHERE m.source_party_id = p.id)
            GROUP BY p.id
            ORDER BY max(j.posted_at) DESC NULLS LAST, p.created_at DESC
            LIMIT {MAX_PARTIES}
            """,
        )
        lots = await fetch_all(
            conn,
            f"""
            SELECT l.id, l.short_ref, l.crop, l.unit, l.status, f.display_name AS farmer, f.short_ref AS farmer_ref,
                   coalesce((SELECT sum(quantity) FILTER (WHERE movement_type = 'received')
                                    - coalesce(sum(quantity) FILTER (WHERE movement_type = 'amend_out'
                                                                     AND arrival_id IS NOT NULL), 0)
                             FROM quantity_movement m WHERE m.lot_id = l.id), 0) AS received,
                   coalesce((SELECT sum(CASE WHEN movement_type IN ('received', 'amend_in') THEN quantity
                                             ELSE -quantity END)
                             FROM quantity_movement m WHERE m.lot_id = l.id), 0) AS available
            FROM lot l JOIN party f ON f.id = l.farmer_id
            WHERE l.status <> 'closed'
            ORDER BY l.created_at DESC LIMIT {MAX_LOTS}
            """,
        )
        lot_ids = [r["id"] for r in lots]
        sales = await fetch_all(
            conn,
            f"""
            SELECT s.lot_id, s.quantity, s.rate_rupees, b.display_name AS buyer,
                   EXISTS (SELECT 1 FROM settlement_item i JOIN settlement st ON st.id = i.settlement_id
                           WHERE i.sale_id = s.id AND {live("st")}) AS settled
            FROM sale s JOIN party b ON b.id = s.buyer_id
            WHERE s.lot_id = ANY(:ids) AND {live("s")} ORDER BY s.created_at
            """,
            {"ids": lot_ids},
        )
        today_sales = await fetch_one(
            conn,
            f"SELECT count(*) AS n, coalesce(sum(gross_paise), 0) AS g FROM sale s "
            f"WHERE s.effective_date = :d AND {live('s')}",
            {"d": today},
        )
        recent = await fetch_all(
            conn,
            f"""
            SELECT r.short_ref, r.kind, r.summary, r.created_at FROM confirmation_receipt r
            JOIN draft d ON d.id = r.draft_id
            WHERE d.created_by = :uid
              AND d.id IN (SELECT unnest(s.draft_ids) FROM source_message s WHERE s.conversation_id = :conv)
            ORDER BY r.created_at DESC LIMIT {MAX_RECENT}
            """,
            {"uid": actor.user_id, "conv": conversation_id},
        )
        open_drafts = await fetch_all(
            conn,
            """
            SELECT d.id, d.kind, d.status, d.payload, d.preview FROM draft d
            WHERE d.created_by = :uid AND d.status IN ('awaiting_confirmation', 'blocked')
              AND d.id IN (SELECT unnest(s.draft_ids) FROM source_message s WHERE s.conversation_id = :conv)
            ORDER BY d.created_at DESC LIMIT 10
            """,
            {"uid": actor.user_id, "conv": conversation_id},
        )
        caps = sorted(ctx.capabilities)
    by_lot: dict[Any, list[dict[str, Any]]] = {}
    for s in sales:
        by_lot.setdefault(s["lot_id"], []).append(s)
    lines = [
        "BUSINESS CONTEXT (read-only snapshot; amounts already computed by the server):",
        f"Business date (Asia/Kolkata): {today.isoformat()}. Business: {ws['business_name'] if ws else ''} "
        f"({ws['configuration'] if ws else ''}). Your permissions: {', '.join(caps)}.",
        "Charge rules: " + json.dumps((ws or {}).get("charges") or {}, ensure_ascii=False, sort_keys=True),
        "PARTIES (ref, name, roles, aliases, balance):",
    ]
    for p in parties:
        names = p["display_name"] + (f" / {p['original_script_name']}" if p["original_script_name"] else "")
        alias = f" aka {', '.join(p['aliases'])}" if p["aliases"] else ""
        loc = f", {p['locality']}" if p["locality"] else ""
        lines.append(f"- {p['short_ref']} {names}{alias} [{'/'.join(p['roles'] or [])}{loc}]: {_balance_words(p)}")
    lines.append("OPEN LOTS (ref, farmer, crop, received / available, sales so far):")
    for lot in lots:
        unit = lot["unit"]
        sold = by_lot.get(lot["id"], [])
        sale_txt = (
            "; sales: "
            + ", ".join(
                f"{dec_str(Decimal(s['quantity']))} {unit} to {s['buyer']} @ ₹{s['rate_rupees']}"
                + (" (settled)" if s["settled"] else "")
                for s in sold
            )
            if sold
            else "; no sales yet"
        )
        unsettled = any(not s["settled"] for s in sold)
        lines.append(
            f"- {lot['short_ref']} {lot['farmer']} ({lot['farmer_ref']}) {lot['crop']}: received "
            f"{dec_str(Decimal(lot['received']))} {unit}, available {dec_str(Decimal(lot['available']))} {unit}"
            f"{sale_txt}{'; has unsettled sales' if unsettled else ''}"
        )
    n, g = (today_sales["n"], int(today_sales["g"])) if today_sales else (0, 0)
    lines.append(f"TODAY: {n} confirmed sale(s), total {rupees(g)}.")
    lines.append(
        "OPEN DRAFTS IN THIS CONVERSATION (not recorded yet; if the user is now giving the missing detail, "
        "complete it with patch_draft instead of proposing the same entry again):"
    )
    for d in open_drafts:
        missing = ", ".join(((d["preview"] or {}).get("missing_fields")) or []) or "none"
        brief = {k: v for k, v in (d["payload"] or {}).items() if v not in (None, "") and not k.endswith("_id")}
        lines.append(
            f"- draft {str(d['id'])[:8]} {d['kind']} ({d['status']}), missing: {missing}; "
            f"{json.dumps(brief, ensure_ascii=False)}"
        )
    if not open_drafts:
        lines.append("- none")
    lines.append("RECENT RECORDS IN THIS CONVERSATION (newest first):")
    for r in recent:
        lines.append(f"- {r['short_ref']} {r['kind']}: {r['summary']}")
    text = "\n".join(lines)
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + "\n(snapshot truncated)"
