"""Typed interpretation tools. Every lookup runs under the trusted actor/workspace captured at construction;
model-supplied identifiers, workspaces, totals or authority fields are never accepted. Tools only record
proposals; drafts are created afterwards through the shared draft service."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from app.context import workspace_transaction
from app.domain.lots import load_lots
from app.domain.normalize import normalize_text
from app.domain.parties import search_parties
from app.domain.values import UNITS
from app.identity import Actor

MAX_INSTRUCTIONS = 10
PAYMENT_MODES = ("credit", "cash", "upi", "bank")
_PAYMENT_ALIASES = {
    "udhaar": "credit",
    "udhar": "credit",
    "credit": "credit",
    "baaki": "credit",
    "cash": "cash",
    "nakad": "cash",
    "naqad": "cash",
    "upi": "upi",
    "bank": "bank",
}
_UNIT_ALIASES = {
    "crates": "crate",
    "crate": "crate",
    "karat": "crate",
    "peti": "peti",
    "petis": "peti",
    "bag": "bag",
    "bags": "bag",
    "bori": "bag",
    "kg": "kg",
    "kilo": "kg",
    "quintal": "quintal",
}
_CROP_ALIASES = {
    "tamatar": "tomato",
    "tamaatar": "tomato",
    "aloo": "potato",
    "alu": "potato",
    "pyaz": "onion",
    "pyaaz": "onion",
    "kanda": "onion",
    "gobhi": "cauliflower",
    "bhindi": "okra",
    "mirch": "chilli",
}
_NUM = re.compile(r"^\d+(\.\d+)?$")


def _party_brief(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "ref": p["short_ref"],
        "name": p["display_name"],
        "original_script_name": p.get("original_script_name"),
        "locality": p.get("locality"),
        "roles": p["roles"],
    }


def _lot_brief(lot: dict[str, Any]) -> dict[str, Any]:
    return {
        "ref": lot["short_ref"],
        "farmer": lot["farmer"]["display_name"],
        "farmer_ref": lot["farmer"]["short_ref"],
        "crop": lot["crop"],
        "unit": lot["unit"],
        "available_quantity": lot["available_quantity"],
    }


def _exact_number(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip().replace(",", "")
    if not _NUM.match(s):
        return None
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    return s if d > 0 else None


class ToolScope:
    def __init__(self, engine: AsyncEngine, actor: Actor, workspace_id: UUID):
        self._engine = engine
        self._actor = actor
        self._workspace_id = workspace_id
        self.proposals: list[dict[str, Any]] = []
        self.clarifications: list[dict[str, Any]] = []
        self.rejected_fields: list[str] = []
        self.calls = 0

    @property
    def instruction_count(self) -> int:
        return len(self.active_proposals())

    def active_proposals(self) -> list[dict[str, Any]]:
        return [p for p in self.proposals if not p.get("superseded")]

    def _supersede(self, index: int | None, new_status: str) -> None:
        """A retry replaces an earlier sale proposal: explicitly by index, or implicitly when the previous call
        was an unresolved sale and this one resolved."""
        target = None
        if isinstance(index, int) and 0 <= index < len(self.proposals):
            target = self.proposals[index]
        elif new_status == "ready" and self.proposals:
            last = self.proposals[-1]
            if last["intent"] == "sale" and last["status"] != "ready" and (last["problems"] or last["ambiguities"]):
                target = last
        if target is not None and target["intent"] == "sale":
            target["superseded"] = True

    def _note_extra(self, extra: dict[str, Any]) -> None:
        for key in extra:
            if key not in self.rejected_fields:
                self.rejected_fields.append(key)

    async def _parties(self, query: str, role: str | None) -> list[dict[str, Any]]:
        async with workspace_transaction(self._engine, self._actor, self._workspace_id) as (conn, _):
            return await search_parties(conn, query, role, limit=10)

    async def _open_lots(self, farmer_query: str | None, crop: str | None) -> list[dict[str, Any]]:
        async with workspace_transaction(self._engine, self._actor, self._workspace_id) as (conn, _):
            lots = await load_lots(conn, status="open", q=farmer_query or None, limit=50)
        if crop:
            want = normalize_text(_CROP_ALIASES.get(crop.strip().lower(), crop))
            filtered = [lot for lot in lots if want and want in normalize_text(lot["crop"])]
            lots = filtered or lots
        return [lot for lot in lots if Decimal(lot["available_quantity"]) > 0]

    async def find_parties(self, query: str, role: str | None = None, **extra: Any) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        if role not in (None, "farmer", "buyer"):
            role = None
        found = await self._parties(query, role)
        return {"parties": [_party_brief(p) for p in found]}

    async def find_open_lots(
        self, farmer_query: str | None = None, crop: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        lots = await self._open_lots(farmer_query, crop)
        return {"lots": [_lot_brief(lot) for lot in lots[:10]]}

    async def propose_sale(
        self,
        farmer_query: str | None = None,
        crop: str | None = None,
        buyer_query: str | None = None,
        quantity: str | None = None,
        unit: str | None = None,
        rate_rupees: str | None = None,
        price_unit: str | None = None,
        payment_mode: str | None = None,
        amount_received_rupees: str | None = None,
        lot_ref: str | None = None,
        buyer_ref: str | None = None,
        evidence: str | None = None,
        replaces_proposal_index: int | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        missing: list[str] = []
        ambiguities: dict[str, list[dict[str, Any]]] = {}
        problems: dict[str, str] = {}
        fields: dict[str, Any] = {}

        lots = await self._open_lots(lot_ref or farmer_query, None if lot_ref else crop)
        if lot_ref:
            lots = [lot for lot in lots if lot["short_ref"].lower() == lot_ref.strip().lower()]
        lot = None
        if not (lot_ref or farmer_query or crop):
            missing.append("lot")
        elif len(lots) == 1:
            lot = lots[0]
        elif not lots:
            problems["lot"] = f"No open lot matches {lot_ref or farmer_query or ''} {crop or ''}".strip() + "."
        else:
            ambiguities["lot"] = [_lot_brief(x) for x in lots[:10]]
        if lot:
            fields["lot_id"] = lot["id"]
            fields["lot_ref"] = lot["short_ref"]

        buyer = None
        if not (buyer_ref or buyer_query):
            missing.append("buyer")
        else:
            buyers = await self._parties(buyer_ref or buyer_query or "", "buyer")
            if buyer_ref:
                buyers = [b for b in buyers if b["short_ref"].lower() == buyer_ref.strip().lower()]
            if len(buyers) == 1:
                buyer = buyers[0]
            elif not buyers:
                problems["buyer"] = (
                    f"No buyer named {buyer_ref or buyer_query} was found. Say the name again or confirm creating "
                    "a new buyer."
                )
            else:
                ambiguities["buyer"] = [_party_brief(b) for b in buyers]
        if buyer:
            fields["buyer_id"] = buyer["id"]
            fields["buyer_ref"] = buyer["short_ref"]

        q = _exact_number(quantity)
        if quantity is None:
            missing.append("quantity")
        elif q is None:
            problems["quantity"] = "Quantity must be a positive number."
        else:
            fields["quantity"] = q
        u = _UNIT_ALIASES.get((unit or "").strip().lower()) if unit else None
        if unit and u not in UNITS:
            problems["unit"] = "Unknown unit."
        if lot and u and u != lot["unit"]:
            problems["unit"] = f"The lot is recorded in {lot['unit']}; no conversion is assumed."
        fields["unit"] = u or (lot["unit"] if lot else None)

        r = _exact_number(rate_rupees)
        if rate_rupees is None:
            missing.append("rate_rupees")
        elif r is None:
            problems["rate_rupees"] = "Rate must be a positive number of rupees."
        else:
            fields["rate_rupees"] = r
        pu = _UNIT_ALIASES.get((price_unit or "").strip().lower()) if price_unit else None
        if price_unit and pu not in UNITS:
            problems["price_unit"] = "Unknown price unit."
        fields["price_unit"] = pu or fields["unit"]

        mode = _PAYMENT_ALIASES.get((payment_mode or "").strip().lower()) if payment_mode else None
        if payment_mode is None:
            missing.append("payment_mode")
        elif mode not in PAYMENT_MODES:
            problems["payment_mode"] = "Use credit, cash, UPI or bank."
        else:
            fields["payment_mode"] = mode
        if amount_received_rupees is not None:
            amt = _exact_number(amount_received_rupees)
            exponent = Decimal(amt).as_tuple().exponent if amt is not None else 0
            if amt is None or not isinstance(exponent, int) or exponent < -2:
                problems["amount_received_rupees"] = "Amount received must be a positive amount in rupees and paise."
            else:
                fields["amount_received_paise"] = str(int(Decimal(amt) * 100))

        status = "ready" if not (missing or ambiguities or problems) else "incomplete"
        proposal = {
            "intent": "sale",
            "status": status,
            "fields": fields,
            "missing_fields": missing,
            "ambiguities": ambiguities,
            "problems": problems,
            "mentions": {"farmer": farmer_query, "crop": crop, "buyer": buyer_query},
            "evidence": evidence,
        }
        self._supersede(replaces_proposal_index, status)
        self.proposals.append(proposal)
        return {
            "proposal_index": len(self.proposals) - 1,
            "status": status,
            "missing_fields": missing,
            "ambiguities": ambiguities,
            "problems": problems,
            "resolved": {k: v for k, v in fields.items() if not k.endswith("_id")},
        }

    async def propose_party(
        self,
        display_name: str,
        role: str,
        locality: str | None = None,
        original_script_name: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        problems: dict[str, str] = {}
        name = (display_name or "").strip()
        if not name or len(name) > 120:
            problems["display_name"] = "Name is required (at most 120 characters)."
        if role not in ("farmer", "buyer"):
            problems["role"] = "Role must be farmer or buyer."
        existing = await self._parties(name, role if role in ("farmer", "buyer") else None) if name else []
        fields: dict[str, Any] = {"display_name": name, "roles": [role] if role in ("farmer", "buyer") else []}
        if locality:
            fields["locality"] = locality.strip()[:120]
        if original_script_name:
            fields["original_script_name"] = original_script_name.strip()[:120]
        proposal = {
            "intent": "party_create",
            "status": "ready" if not problems else "incomplete",
            "fields": fields,
            "missing_fields": [],
            "ambiguities": {"existing": [_party_brief(p) for p in existing]} if existing else {},
            "problems": problems,
        }
        self.proposals.append(proposal)
        return {
            "proposal_index": len(self.proposals) - 1,
            "status": proposal["status"],
            "existing_similar": [_party_brief(p) for p in existing],
            "problems": problems,
        }

    async def ask_clarification(self, question: str, missing_fields: list[str] | None = None, **extra: Any) -> dict:
        self.calls += 1
        self._note_extra(extra)
        self.clarifications.append(
            {"question": (question or "").strip()[:500], "missing_fields": [str(f)[:40] for f in missing_fields or []]}
        )
        return {"recorded": True}
