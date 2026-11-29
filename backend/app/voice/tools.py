"""Typed interpretation tools. Every lookup runs under the trusted actor/workspace captured at construction;
model-supplied identifiers, workspaces, totals or authority fields are never accepted. Tools only record
proposals; drafts are created afterwards through the shared draft service."""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from app.context import workspace_transaction
from app.dayclose.merge import merged_away_ids
from app.db import fetch_all, fetch_one, jsonb
from app.domain.accounting import live
from app.domain.draft_kinds import rupees
from app.domain.lots import load_lots
from app.domain.normalize import normalize_text
from app.domain.parties import party_balances, search_parties
from app.domain.values import UNITS, today_kolkata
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
    "टमाटर": "tomato",
    "टोमेटो": "tomato",
    "टोमाटो": "tomato",
    "tamatar ": "tomato",
    "आलू": "potato",
    "प्याज": "onion",
    "प्याज़": "onion",
}
REPEAT_WORDS = re.compile(
    r"(do\s*baar|dobara|teen\s*baar|\bek\s*aur\b|\baur\s+\d+|another|twice|one\s*more|दो\s*बार|दोबारा|एक\s*और|और\s*\d+)",
    re.IGNORECASE,
)
_PATTI = re.compile(r"(पट्टी|पत्ती|\bpatti\b|\bpatty\b)", re.IGNORECASE)
_ALL_WORDS = {"all", "pura", "poora", "puura", "sab", "sabhi", "full", "whole", "पूरा", "पुरा", "सब", "सारा"}
_NUM = re.compile(r"^\d+(\.\d+)?$")
_WESTERN_GROUPED = re.compile(r"^\d{1,3}(,\d{3})+(\.\d+)?$")
_INDIAN_GROUPED = re.compile(r"^\d{1,2}(,\d{2})*,\d{3}(\.\d+)?$")


def _party_brief(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "ref": p["short_ref"],
        "name": p["display_name"],
        "original_script_name": p.get("original_script_name"),
        "locality": p.get("locality"),
        "roles": p["roles"],
    }


def _same_name(p: dict[str, Any], name: str) -> bool:
    want = normalize_text(name)
    names = [p.get("display_name"), p.get("original_script_name"), *(p.get("aliases") or [])]
    return bool(want) and any(n and normalize_text(n) == want for n in names)


def _crop_name(crop: str | None) -> str | None:
    if not crop:
        return None
    c = crop.strip()
    mapped = _CROP_ALIASES.get(c.lower()) or _CROP_ALIASES.get(c)
    return (mapped or c).strip().title()[:60] or None


def _paise(rupees: Any) -> str | None:
    if re.fullmatch(r"0+(\.0{1,2})?", str(rupees).strip()):
        return "0"
    amt = _exact_number(rupees)
    if amt is None:
        return None
    exponent = Decimal(amt).as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -2:
        return None
    return str(int(Decimal(amt) * 100))


def _lot_brief(lot: dict[str, Any]) -> dict[str, Any]:
    return {
        "ref": lot["short_ref"],
        "farmer": lot["farmer"]["display_name"],
        "farmer_ref": lot["farmer"]["short_ref"],
        "crop": lot["crop"],
        "unit": lot["unit"],
        "available_quantity": lot["available_quantity"],
    }


_ECHO_SAFE = re.compile(r"^[\d.,\s]{1,20}$")


def _unreadable(label: str, value: Any) -> str:
    """Server template; the raw value is echoed only when it is plainly a number-like string."""
    shown = str(value).strip()
    quoted = f' "{shown}"' if _ECHO_SAFE.match(shown) else ""
    return f"I could not read the {label}{quoted} exactly. Please say it again."


def _exact_number(value: Any) -> str | None:
    """Exact positive decimal. Commas are accepted only as Western (1,200,000) or Indian (12,00,000) thousands
    grouping; anything else (for example "12,5") is ambiguous and rejected rather than guessed."""
    if value is None:
        return None
    s = str(value).strip()
    if "," in s:
        if not (_WESTERN_GROUPED.match(s) or _INDIAN_GROUPED.match(s)):
            return None
        s = s.replace(",", "")
    if not _NUM.match(s):
        return None
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    return s if d > 0 else None


_UUID_IN_TEXT = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
OPEN_DRAFT_STATUSES = ("awaiting_confirmation", "blocked")


def _draft_brief(d: dict[str, Any]) -> dict[str, Any]:
    return {
        "ref": str(d["id"]),
        "kind": d["kind"],
        "status": d["status"],
        "summary": (d["preview"] or {}).get("summary"),
        "payload": d["payload"],
    }


_DEVANAGARI = {
    "क": "k",
    "ख": "kh",
    "ग": "g",
    "घ": "gh",
    "ङ": "n",
    "च": "ch",
    "छ": "chh",
    "ज": "j",
    "झ": "jh",
    "ञ": "n",
    "ट": "t",
    "ठ": "th",
    "ड": "d",
    "ढ": "dh",
    "ण": "n",
    "त": "t",
    "थ": "th",
    "द": "d",
    "ध": "dh",
    "न": "n",
    "प": "p",
    "फ": "ph",
    "ब": "b",
    "भ": "bh",
    "म": "m",
    "य": "y",
    "र": "r",
    "ल": "l",
    "व": "v",
    "श": "sh",
    "ष": "sh",
    "स": "s",
    "ह": "h",
    "ळ": "l",
    "क़": "k",
    "ख़": "kh",
    "ग़": "g",
    "ज़": "z",
    "फ़": "f",
    "ड़": "r",
    "ढ़": "rh",
    "अ": "a",
    "आ": "a",
    "इ": "i",
    "ई": "i",
    "उ": "u",
    "ऊ": "u",
    "ए": "e",
    "ऐ": "ai",
    "ओ": "o",
    "औ": "au",
    "ा": "a",
    "ि": "i",
    "ी": "i",
    "ु": "u",
    "ू": "u",
    "े": "e",
    "ै": "ai",
    "ो": "o",
    "ौ": "au",
    "ं": "n",
    "ँ": "n",
    "ृ": "ri",
    "्": "",
    "़": "",
}


def name_skeleton(text: str) -> str:
    """Script-insensitive consonant skeleton (विघ्नेश ~ Vighnesh ~ Vignesh) for matching names within one note."""
    roman = "".join(_DEVANAGARI.get(ch, ch) for ch in (text or "").lower())
    roman = re.sub(r"[^a-z]", "", roman)
    roman = roman.replace("w", "v").replace("ph", "f").replace("sh", "s").replace("ee", "i").replace("oo", "u")
    roman = re.sub(r"h", "", roman)
    skeleton = re.sub(r"[aeiouy]", "", roman)
    return re.sub(r"(.)\1+", r"\1", skeleton)


def new_party_index(proposals: list[dict[str, Any]], query: str | None, role: str) -> int | None:
    """The party proposed in this note (not yet confirmed) that a mention refers to, matched on display or
    original-script name. Tool calls may run concurrently, so the pipeline re-checks this after the turn."""
    want = normalize_text(query or "")
    hits = []
    for i, p in enumerate(proposals):
        if p["intent"] != "party_create" or role not in p["fields"].get("roles", []):
            continue
        names = [normalize_text(p["fields"].get(k) or "") for k in ("display_name", "original_script_name")]
        if want and any(n and (want == n or want in n or n in want) for n in names):
            hits.append(i)
    if not hits and query:
        sk = name_skeleton(query)
        for i, p in enumerate(proposals):
            if p["intent"] != "party_create" or role not in p["fields"].get("roles", []):
                continue
            cands = [name_skeleton(p["fields"].get(k) or "") for k in ("display_name", "original_script_name")]
            if sk and any(c and c == sk for c in cands):
                hits.append(i)
    return hits[0] if len(hits) == 1 else None


_CALC_OK = re.compile(r"^[\d\s.+\-*/()%]+$")


def safe_calculate(expression: str) -> str:
    """Evaluate + - * / with parentheses and 'n%' (= n/100) exactly; round to 2 decimals ROUND_HALF_UP."""
    import ast
    from decimal import ROUND_HALF_UP

    expr = (expression or "").replace(",", "").replace("×", "*").replace("x", "*").replace("÷", "/").strip()
    if not expr or len(expr) > 200 or not _CALC_OK.match(expr):
        raise ValueError("Use only numbers and + - * / % ( ).")
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", expr)
    tree = ast.parse(expr, mode="eval")

    def ev(node: ast.AST) -> Decimal:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
            return Decimal(str(node.value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Sub | ast.Mult | ast.Div):
            a, b = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Add):
                return a + b
            if isinstance(node.op, ast.Sub):
                return a - b
            if isinstance(node.op, ast.Mult):
                return a * b
            if b == 0:
                raise ValueError("Division by zero.")
            return a / b
        raise ValueError("Unsupported expression.")

    value = ev(tree).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return format(value, "f")


class ToolScope:
    def __init__(
        self,
        engine: AsyncEngine,
        actor: Actor,
        workspace_id: UUID,
        *,
        conversation_id: UUID | None = None,
        reply_to_draft_id: UUID | None = None,
        turn_text: str = "",
    ):
        self._engine = engine
        self._actor = actor
        self._workspace_id = workspace_id
        self._conversation_id = conversation_id
        self._reply_to_draft_id = reply_to_draft_id
        self._turn_text = turn_text
        # D42: when set, a complete proposal is executed (drafted and, under D41, recorded) inside the tool call and
        # the receipt is returned to the model, so the next call sees the real result.
        self.executor: Any = None
        self.results: list[dict[str, Any]] = []
        self.proposals: list[dict[str, Any]] = []
        self.clarifications: list[dict[str, Any]] = []
        self.rejected_fields: list[str] = []
        self.calls = 0

    async def _execute(self, index: int, base: dict[str, Any]) -> dict[str, Any]:
        proposal = self.proposals[index]
        if self.executor is None or proposal.get("superseded"):
            self.results.append(base)
            return base
        repeat = REPEAT_WORDS.search(self._turn_text or "")
        if not repeat:
            key = jsonb({"intent": proposal["intent"], "fields": proposal.get("fields")})
            for q in self.proposals[:index]:
                if q.get("executed") and jsonb({"intent": q["intent"], "fields": q.get("fields")}) == key:
                    proposal["superseded"] = True
                    out = {**base, **(q.get("execution") or {}), "note": "Same entry already handled in this note."}
                    self.results.append(out)
                    return out
        execution = await self.executor(index)
        if execution:
            proposal["execution"] = execution
        out = {**base, **(execution or {})}
        self.results.append(out)
        return out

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
            found = await search_parties(conn, query, role, limit=20)
            merged = await merged_away_ids(conn)
        return [p for p in found if p["id"] not in merged][:10]

    async def _open_lots(
        self, farmer_query: str | None, crop: str | None, include_empty: bool = False
    ) -> list[dict[str, Any]]:
        async with workspace_transaction(self._engine, self._actor, self._workspace_id) as (conn, _):
            lots = await load_lots(conn, status="open", q=farmer_query or None, limit=50)
        if crop:
            want = normalize_text(_CROP_ALIASES.get(crop.strip().lower(), crop))
            filtered = [lot for lot in lots if want and want in normalize_text(lot["crop"])]
            lots = filtered or lots
        return lots if include_empty else [lot for lot in lots if Decimal(lot["available_quantity"]) > 0]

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
            problems["lot"] = "No open lot matches that farmer and crop. Say the farmer and crop again."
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
                    "No buyer with that name was found. Say the name again or confirm creating a new buyer."
                )
            else:
                ambiguities["buyer"] = [_party_brief(b) for b in buyers]
        if buyer:
            fields["buyer_id"] = buyer["id"]
            fields["buyer_ref"] = buyer["short_ref"]

        if quantity is not None and str(quantity).strip().lower() in _ALL_WORDS:
            quantity = lot["available_quantity"] if lot is not None else None
        q = _exact_number(quantity)
        if quantity is None:
            missing.append("quantity")
        elif q is None:
            problems["quantity"] = _unreadable("quantity", quantity)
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
            problems["rate_rupees"] = _unreadable("rate", rate_rupees)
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
        return await self._execute(
            len(self.proposals) - 1,
            {
                "proposal_index": len(self.proposals) - 1,
                "status": status,
                "missing_fields": missing,
                "ambiguities": ambiguities,
                "problems": problems,
                "resolved": {k: v for k, v in fields.items() if not k.endswith("_id")},
            },
        )

    async def propose_party(
        self,
        display_name: str,
        role: str,
        locality: str | None = None,
        original_script_name: str | None = None,
        is_new: bool = False,
        **extra: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        problems: dict[str, str] = {}
        name = (display_name or "").strip()
        if name and role in ("farmer", "buyer") and not is_new:
            exact = [p for p in await self._parties(name, role) if _same_name(p, name)]
            if len(exact) == 1:
                self.proposals.append(
                    {
                        "intent": "party_match",
                        "status": "matched",
                        "fields": {"party_id": exact[0]["id"]},
                        "matched": _party_brief(exact[0]),
                        "role": role,
                        "name": name,
                        "missing_fields": [],
                        "ambiguities": {},
                        "problems": {},
                    }
                )
                return {
                    "status": "existing",
                    "party": _party_brief(exact[0]),
                    "note": "This party already exists; use it. Pass is_new only if the user says it is new.",
                }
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
        # A retried or concurrent call for the same new person in this note reuses the first proposal
        # (checked after the last await, so concurrent calls cannot both append).
        sk = name_skeleton(name)
        for i, p in enumerate(self.proposals):
            if (
                p["intent"] == "party_create"
                and fields["roles"]
                and fields["roles"][0] in p["fields"].get("roles", [])
                and sk
                and sk
                in (
                    name_skeleton(p["fields"].get("display_name", "")),
                    name_skeleton(p["fields"].get("original_script_name") or ""),
                )
            ):
                return {
                    "proposal_index": i,
                    "status": p["status"],
                    "note": "Already proposed in this note.",
                    **(p.get("execution") or {}),
                }
        self.proposals.append(proposal)
        return await self._execute(
            len(self.proposals) - 1,
            {
                "proposal_index": len(self.proposals) - 1,
                "status": proposal["status"],
                "existing_similar": [_party_brief(p) for p in existing],
                "problems": problems,
            },
        )

    # -- generic proposals ---------------------------------------------------------------------------------

    def _new_party_index(self, query: str | None, role: str) -> int | None:
        return new_party_index(self.proposals, query, role)

    async def _party_ref(self, query: str | None, role: str) -> dict[str, Any]:
        if not query:
            return {"missing": True}
        for p in self.proposals:
            if (
                p["intent"] == "party_match"
                and p["role"] == role
                and (
                    normalize_text(p["name"]) == normalize_text(query)
                    or name_skeleton(p["name"]) == name_skeleton(query)
                )
            ):
                return {"id": p["fields"]["party_id"], "ref": p["matched"]["ref"]}
        found = await self._parties(query, role)
        exact = [p for p in found if _same_name(p, query)]
        pool = exact or found
        if len(pool) == 1:
            return {"id": pool[0]["id"], "ref": pool[0]["short_ref"]}
        new = self._new_party_index(query, role)
        if not pool and new is not None:
            return {"depends_on": new}
        if pool:
            return {"ambiguous": [_party_brief(p) for p in pool]}
        return {"unknown": True}

    async def _lot_ref(self, farmer_query: str | None, crop: str | None, lot_ref: str | None) -> dict[str, Any]:
        if not (farmer_query or crop or lot_ref):
            return {"missing": True}
        lots = await self._open_lots(lot_ref or farmer_query, None if lot_ref else crop, include_empty=True)
        if lot_ref:
            lots = [x for x in lots if x["short_ref"].lower() == lot_ref.strip().lower()]
        if len(lots) == 1:
            return {"id": lots[0]["id"], "lot": lots[0]}
        if lots:
            return {"ambiguous": [_lot_brief(x) for x in lots[:10]]}
        return {"unknown": True}

    async def _record(
        self,
        kind: str,
        fields: dict[str, Any],
        *,
        missing: list[str] | None = None,
        ambiguities: dict[str, Any] | None = None,
        problems: dict[str, str] | None = None,
        depends_on: int | None = None,
        party_field: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        missing, ambiguities, problems = missing or [], ambiguities or {}, problems or {}
        status = "ready" if not (missing or ambiguities or problems) else "incomplete"
        proposal = {
            "intent": kind,
            "status": status,
            "fields": fields,
            "missing_fields": missing,
            "ambiguities": ambiguities,
            "problems": problems,
            **(extra or {}),
        }
        if depends_on is not None:
            proposal["depends_on"] = depends_on
        if party_field is not None:
            proposal["party_field"] = party_field
        self.proposals.append(proposal)
        return await self._execute(
            len(self.proposals) - 1,
            {
                "proposal_index": len(self.proposals) - 1,
                "status": status,
                "missing_fields": missing,
                "ambiguities": ambiguities,
                "problems": problems,
                "waits_for_new_party": depends_on is not None,
            },
        )

    def _apply_party(
        self,
        ref: dict[str, Any],
        field: str,
        label: str,
        fields: dict[str, Any],
        missing: list[str],
        ambiguities: dict[str, Any],
        problems: dict[str, str],
    ) -> int | None:
        if "id" in ref:
            fields[field] = ref["id"]
        elif "depends_on" in ref:
            return ref["depends_on"]
        elif ref.get("missing"):
            missing.append(label)
        elif "ambiguous" in ref:
            ambiguities[label] = ref["ambiguous"]
        else:
            problems[label] = f"No {label} with that name was found. Say the name again or ask to add a new {label}."
        return None

    def _apply_lot(
        self,
        ref: dict[str, Any],
        fields: dict[str, Any],
        missing: list[str],
        ambiguities: dict[str, Any],
        problems: dict[str, str],
    ) -> dict[str, Any] | None:
        if "id" in ref:
            fields["lot_id"] = ref["id"]
            return ref["lot"]
        if ref.get("missing"):
            missing.append("lot")
        elif "ambiguous" in ref:
            ambiguities["lot"] = ref["ambiguous"]
        else:
            problems["lot"] = "No open lot matches that farmer and crop. Say the farmer and crop again."
        return None

    def _money(
        self,
        key: str,
        rupees: Any,
        fields: dict[str, Any],
        missing: list[str],
        problems: dict[str, str],
        *,
        required: bool = True,
        out: str = "amount_paise",
    ) -> None:
        if rupees is None:
            if required:
                missing.append(key)
            return
        paise = _paise(rupees)
        if paise is None or (required and int(paise) <= 0):
            problems[key] = _unreadable("amount", rupees)
        else:
            fields[out] = paise

    @staticmethod
    def _mode(
        mode: str | None, fields: dict[str, Any], missing: list[str], problems: dict[str, str], key: str = "mode"
    ) -> None:
        if mode is None:
            missing.append("mode")
            return
        m = _PAYMENT_ALIASES.get(mode.strip().lower())
        if m not in ("cash", "upi", "bank"):
            problems["mode"] = "Use cash, UPI or bank."
        else:
            fields[key] = m

    async def propose_arrival(
        self,
        farmer_query: str | None = None,
        crop: str | None = None,
        quantity: str | None = None,
        unit: str | None = None,
        advance_kind: str | None = None,
        advance_amount_rupees: str | None = None,
        transport_rupees: str | None = None,
        labour_rupees: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        fields: dict[str, Any] = {}
        missing: list[str] = []
        ambiguities: dict[str, Any] = {}
        problems: dict[str, str] = {}
        dep = self._apply_party(
            await self._party_ref(farmer_query, "farmer"), "farmer_id", "farmer", fields, missing, ambiguities, problems
        )
        fields["crop"] = _crop_name(crop)
        if not fields["crop"]:
            missing.append("crop")
            fields.pop("crop")
        q = _exact_number(quantity)
        if quantity is None:
            missing.append("quantity")
        elif q is None:
            problems["quantity"] = _unreadable("quantity", quantity)
        else:
            fields["quantity"] = q
        u = _UNIT_ALIASES.get((unit or "").strip().lower()) or _UNIT_ALIASES.get((unit or "").strip().rstrip("s"))
        if unit is None:
            missing.append("unit")
        elif u not in UNITS:
            problems["unit"] = "Use crate, peti, bag, kg or quintal."
        else:
            fields["unit"] = u
        adv = (advance_kind or "none").strip().lower()
        if adv not in ("none", "existing", "new_cash"):
            problems["advance"] = "Say whether an advance was given now, earlier, or not at all."
            adv = "none"
        advance: dict[str, Any] = {"kind": adv}
        if adv == "new_cash":
            paise = _paise(advance_amount_rupees) if advance_amount_rupees is not None else None
            if advance_amount_rupees is None:
                missing.append("advance_amount")
            elif paise is None:
                problems["advance_amount"] = _unreadable("advance amount", advance_amount_rupees)
            else:
                advance["amount_paise"] = paise
        fields["advance_context"] = advance
        self._money("transport", transport_rupees, fields, missing, problems, required=False, out="transport_paise")
        self._money("labour", labour_rupees, fields, missing, problems, required=False, out="labour_flat_paise")
        return await self._record(
            "lot_intake",
            fields,
            missing=missing,
            ambiguities=ambiguities,
            problems=problems,
            depends_on=dep,
            party_field="farmer_id",
            extra={"party_mention": farmer_query, "party_role": "farmer"},
        )

    async def propose_additional_arrival(
        self,
        farmer_query: str | None = None,
        crop: str | None = None,
        lot_ref: str | None = None,
        quantity: str | None = None,
        transport_rupees: str | None = None,
        labour_rupees: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        fields: dict[str, Any] = {}
        missing: list[str] = []
        ambiguities: dict[str, Any] = {}
        problems: dict[str, str] = {}
        self._apply_lot(await self._lot_ref(farmer_query, crop, lot_ref), fields, missing, ambiguities, problems)
        q = _exact_number(quantity)
        if quantity is None:
            missing.append("quantity")
        elif q is None:
            problems["quantity"] = _unreadable("quantity", quantity)
        else:
            fields["quantity"] = q
        self._money("transport", transport_rupees, fields, missing, problems, required=False, out="transport_paise")
        self._money("labour", labour_rupees, fields, missing, problems, required=False, out="labour_flat_paise")
        return await self._record("lot_arrival", fields, missing=missing, ambiguities=ambiguities, problems=problems)

    async def _party_money(
        self,
        kind: str,
        role: str,
        party_query: str | None,
        field: str,
        amount_rupees: Any,
        mode: str | None,
        extra_fields: dict[str, Any] | None = None,
        *,
        with_mode: bool = True,
    ) -> dict[str, Any]:
        fields: dict[str, Any] = dict(extra_fields or {})
        missing: list[str] = []
        ambiguities: dict[str, Any] = {}
        problems: dict[str, str] = {}
        dep = self._apply_party(
            await self._party_ref(party_query, role), field, role, fields, missing, ambiguities, problems
        )
        self._money("amount", amount_rupees, fields, missing, problems)
        if with_mode:
            self._mode(mode, fields, missing, problems)
        return await self._record(
            kind,
            fields,
            missing=missing,
            ambiguities=ambiguities,
            problems=problems,
            depends_on=dep,
            party_field=field,
            extra={"party_mention": party_query, "party_role": role},
        )

    async def propose_collection(
        self, buyer_query: str | None = None, amount_rupees: str | None = None, mode: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        return await self._party_money("collection", "buyer", buyer_query, "party_id", amount_rupees, mode)

    async def propose_payout(
        self,
        farmer_query: str | None = None,
        amount_rupees: str | None = None,
        mode: str | None = None,
        excess_as_advance: bool | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        more = {"excess_as_advance": bool(excess_as_advance)} if excess_as_advance is not None else None
        return await self._party_money("payout", "farmer", farmer_query, "farmer_id", amount_rupees, mode, more)

    async def propose_advance(
        self, farmer_query: str | None = None, amount_rupees: str | None = None, mode: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        return await self._party_money("advance", "farmer", farmer_query, "farmer_id", amount_rupees, mode)

    async def propose_cost_payment(
        self, category: str | None = None, amount_rupees: str | None = None, mode: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        fields: dict[str, Any] = {}
        missing: list[str] = []
        problems: dict[str, str] = {}
        cat = {
            "labour": "labour",
            "hamali": "labour",
            "majdoori": "labour",
            "transport": "transport",
            "bhada": "transport",
            "gaadi": "transport",
        }.get((category or "").strip().lower())
        if category is None:
            missing.append("category")
        elif cat is None:
            problems["category"] = "Say labour or transport."
        else:
            fields["category"] = cat
        self._money("amount", amount_rupees, fields, missing, problems)
        self._mode(mode, fields, missing, problems)
        return await self._record("cost_payment", fields, missing=missing, problems=problems)

    async def propose_settlement(
        self,
        farmer_query: str | None = None,
        crop: str | None = None,
        lot_ref: str | None = None,
        subject: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        fields: dict[str, Any] = {}
        missing: list[str] = []
        ambiguities: dict[str, Any] = {}
        problems: dict[str, str] = {}
        subj = "lot" if (subject or ("lot" if (lot_ref or crop) else "farmer_day")) == "lot" else "farmer_day"
        fields["subject"] = subj
        if subj == "lot":
            self._apply_lot(await self._lot_ref(farmer_query, crop, lot_ref), fields, missing, ambiguities, problems)
        else:
            self._apply_party(
                await self._party_ref(farmer_query, "farmer"),
                "farmer_id",
                "farmer",
                fields,
                missing,
                ambiguities,
                problems,
            )
        return await self._record("settlement", fields, missing=missing, ambiguities=ambiguities, problems=problems)

    async def _lot_action(
        self,
        kind: str,
        farmer_query: str | None,
        crop: str | None,
        lot_ref: str | None,
        more: dict[str, Any] | None = None,
        quantity: str | None = None,
        need_quantity: bool = False,
    ) -> dict[str, Any]:
        fields: dict[str, Any] = dict(more or {})
        missing: list[str] = []
        ambiguities: dict[str, Any] = {}
        problems: dict[str, str] = {}
        self._apply_lot(await self._lot_ref(farmer_query, crop, lot_ref), fields, missing, ambiguities, problems)
        if need_quantity:
            q = _exact_number(quantity)
            if quantity is None:
                missing.append("quantity")
            elif q is None:
                problems["quantity"] = _unreadable("quantity", quantity)
            else:
                fields["quantity"] = q
        return await self._record(kind, fields, missing=missing, ambiguities=ambiguities, problems=problems)

    async def propose_return(
        self,
        farmer_query: str | None = None,
        crop: str | None = None,
        lot_ref: str | None = None,
        quantity: str | None = None,
        reason: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        more = {"reason": (reason or "Returned to farmer").strip()[:200]}
        return await self._lot_action("lot_return", farmer_query, crop, lot_ref, more, quantity, need_quantity=True)

    async def propose_carry(
        self, farmer_query: str | None = None, crop: str | None = None, lot_ref: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        return await self._lot_action("lot_carry", farmer_query, crop, lot_ref)

    async def propose_lot_close(
        self, farmer_query: str | None = None, crop: str | None = None, lot_ref: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        return await self._lot_action("lot_close", farmer_query, crop, lot_ref)

    async def propose_opening_balance(
        self,
        party_query: str | None = None,
        role: str | None = None,
        kind: str | None = None,
        amount_rupees: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        role = role if role in ("farmer", "buyer") else "buyer"
        ob_kind = (
            kind
            if kind in ("buyer_receivable", "farmer_advance", "farmer_payable")
            else ("buyer_receivable" if role == "buyer" else None)
        )
        more: dict[str, Any] = {"effective_date": today_kolkata().isoformat(), "source_note": "Stated by voice note"}
        result_missing = [] if ob_kind else ["opening_kind"]
        if ob_kind:
            more["kind"] = ob_kind
        out = await self._party_money(
            "opening_balance", role, party_query, "party_id", amount_rupees, None, more, with_mode=False
        )
        if result_missing:
            self.proposals[-1]["missing_fields"] += result_missing
            self.proposals[-1]["status"] = "incomplete"
            out["status"] = "incomplete"
        return out

    async def issue_statement(
        self,
        document: str | None = None,
        party_query: str | None = None,
        farmer_query: str | None = None,
        crop: str | None = None,
        lot_ref: str | None = None,
        language: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        doc = {
            "lot_patti": "lot_patti",
            "patti": "lot_patti",
            "daily_patti": "farmer_daily_patti",
            "farmer_daily_patti": "farmer_daily_patti",
            "buyer_statement": "buyer_statement",
            "statement": "buyer_statement",
        }.get((document or "").strip().lower())
        fields: dict[str, Any] = {}
        missing: list[str] = []
        ambiguities: dict[str, Any] = {}
        problems: dict[str, str] = {}
        if doc is None:
            missing.append("document")
        elif doc == "lot_patti":
            if self._apply_lot(
                await self._lot_ref(farmer_query or party_query, crop, lot_ref), fields, missing, ambiguities, problems
            ):
                fields["subject_id"] = fields.pop("lot_id")
        else:
            role = "farmer" if doc == "farmer_daily_patti" else "buyer"
            self._apply_party(
                await self._party_ref(farmer_query or party_query, role),
                "subject_id",
                role,
                fields,
                missing,
                ambiguities,
                problems,
            )
        if doc != "lot_patti" and _PATTI.search(self._turn_text or ""):
            # "patti" is the farmer's lot patti: use the lot sold in this note when the model picked another doc
            sold = [p for p in self.proposals if p["intent"] == "sale" and (p.get("fields") or {}).get("lot_id")]
            if sold:
                doc = "lot_patti"
                fields = {"subject_id": sold[-1]["fields"]["lot_id"]}
                missing, ambiguities, problems = [], {}, {}
        if doc:
            fields["type"] = doc
        if language in ("hi", "en", "te", "ta", "mr", "pa", "bn"):
            fields["language"] = language
        return await self._record("statement", fields, missing=missing, ambiguities=ambiguities, problems=problems)

    async def undo_last(self, **extra: Any) -> dict[str, Any]:
        """Undo the user's most recent recorded entry in this conversation (server picks it; original kept)."""
        self.calls += 1
        self._note_extra(extra)
        if any(p["intent"] == "undo" for p in self.proposals):
            return {"status": "ready"}
        return await self._record("undo", {})

    async def request_day_close(self, **extra: Any) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        return await self._record("day_close", {"business_date": today_kolkata().isoformat()})

    # -- read-only queries (deterministic server answers) ---------------------------------------------------

    def _answer(self, text: str) -> dict[str, Any]:
        self.proposals.append(
            {
                "intent": "query",
                "status": "answered",
                "answer": text,
                "fields": {},
                "missing_fields": [],
                "ambiguities": {},
                "problems": {},
            }
        )
        return {"answer": text}

    async def query_balance(
        self, party_query: str | None = None, role: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        found = [p for p in await self._parties(party_query or "", role if role in ("farmer", "buyer") else None)]
        exact = [p for p in found if _same_name(p, party_query or "")] or found
        if len(exact) != 1:
            names = ", ".join(f"{p['display_name']} ({p['short_ref']})" for p in exact[:5])
            return self._answer(f"Which party do you mean? {names}" if exact else "I could not find that party.")
        party = exact[0]
        async with workspace_transaction(self._engine, self._actor, self._workspace_id) as (conn, _):
            bal = (await party_balances(conn, UUID(party["id"])))["balances"]
        parts = []
        if int(bal["buyer_receivable_paise"]):
            parts.append(f"buyer dues {rupees(int(bal['buyer_receivable_paise']))}")
        if int(bal["farmer_payable_paise"]):
            parts.append(f"payable to farmer {rupees(int(bal['farmer_payable_paise']))}")
        if int(bal["farmer_advance_paise"]):
            parts.append(f"advance outstanding {rupees(int(bal['farmer_advance_paise']))}")
        if int(bal["party_credit_paise"]):
            parts.append(f"unapplied credit {rupees(int(bal['party_credit_paise']))}")
        summary = "; ".join(parts) or "nothing outstanding"
        return self._answer(f"{party['display_name']} ({party['short_ref']}): {summary}.")

    async def query_stock(
        self, farmer_query: str | None = None, crop: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        lots = await self._open_lots(farmer_query, crop)
        if not lots:
            return self._answer("No open stock matches that.")
        lines = [
            f"{x['short_ref']} {x['farmer']['display_name']} {x['crop']}: {x['available_quantity']} {x['unit']}"
            for x in lots[:10]
        ]
        return self._answer("Stock on hand: " + "; ".join(lines) + ".")

    async def query_today_sales(self, **extra: Any) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        async with workspace_transaction(self._engine, self._actor, self._workspace_id) as (conn, _):
            row = await fetch_one(
                conn,
                # Same basis as the day report (accounting.day_summary): business date, amended-away sales excluded.
                "SELECT count(*) AS n, coalesce(sum(gross_paise), 0) AS gross FROM sale s "
                "WHERE s.effective_date = :d AND " + live("s"),
                {"d": today_kolkata()},
            )
        n, gross = (row["n"], int(row["gross"])) if row else (0, 0)
        return self._answer(f"Today's confirmed sales: {n}, total {rupees(gross)}.")

    async def propose_party_merge(
        self, keep_query: str | None = None, duplicate_query: str | None = None, role: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        self.calls += 1
        self._note_extra(extra)
        role = role if role in ("farmer", "buyer") else None
        fields: dict[str, Any] = {}
        missing: list[str] = []
        ambiguities: dict[str, Any] = {}
        problems: dict[str, str] = {}
        for label, query, field in (
            ("party_to_keep", keep_query, "target_party_id"),
            ("duplicate_party", duplicate_query, "source_party_id"),
        ):
            if not query:
                missing.append(label)
                continue
            found = await self._parties(query, role)
            exact = [p for p in found if _same_name(p, query)] or found
            if len(exact) == 1:
                fields[field] = exact[0]["id"]
            elif exact:
                ambiguities[label] = [_party_brief(p) for p in exact]
            else:
                problems[label] = "No party with that name was found. Say the name again."
        if fields.get("target_party_id") and fields.get("target_party_id") == fields.get("source_party_id"):
            problems["duplicate_party"] = "Both names point to the same record; say the two different names."
        return await self._record("party_merge", fields, missing=missing, ambiguities=ambiguities, problems=problems)

    async def propose_correction(
        self,
        record: str | None = None,
        party_query: str | None = None,
        crop: str | None = None,
        day: str | None = None,
        quantity: str | None = None,
        rate_rupees: str | None = None,
        amount_rupees: str | None = None,
        cancel_record: bool = False,
        **extra: Any,
    ) -> dict[str, Any]:
        """Correct a saved record: the target is resolved here from recent receipts, never from model ids."""
        self.calls += 1
        self._note_extra(extra)
        kinds = {
            "sale": ("sale",),
            "bikri": ("sale",),
            "arrival": ("lot_intake", "lot_arrival"),
            "aamad": ("lot_intake", "lot_arrival"),
            "collection": ("collection",),
            "payout": ("payout",),
            "advance": ("advance",),
            "cost": ("cost_payment",),
            "opening": ("opening_balance",),
        }.get((record or "").strip().lower())
        missing: list[str] = []
        problems: dict[str, str] = {}
        ambiguities: dict[str, Any] = {}
        fields: dict[str, Any] = {"reason": "Correction requested by voice note"}
        if kinds is None:
            missing.append("record")
            return await self._record("amendment", fields, missing=missing)
        replacement: dict[str, Any] = {}
        for key, raw in (("quantity", quantity), ("rate_rupees", rate_rupees)):
            if raw is not None:
                v = _exact_number(raw)
                if v is None:
                    problems[key] = _unreadable("rate" if key == "rate_rupees" else key, raw)
                else:
                    replacement[key] = v
        if amount_rupees is not None:
            paise = _paise(amount_rupees)
            if paise is None or paise == "0":
                problems["amount"] = _unreadable("amount", amount_rupees)
            else:
                replacement["amount_paise"] = paise
        if not cancel_record and not replacement and not problems:
            missing.append("correction")
        fields["action"] = "reverse" if cancel_record else "replace"
        if replacement and not cancel_record:
            fields["replacement"] = replacement
        party = None
        if party_query:
            found = await self._parties(party_query, None)
            exact = [p for p in found if _same_name(p, party_query)] or found
            if len(exact) == 1:
                party = exact[0]
            elif exact:
                ambiguities["party"] = [_party_brief(p) for p in exact]
            else:
                problems["party"] = "No party with that name was found. Say the name again."
        if ambiguities or problems:
            return await self._record("amendment", fields, missing=missing, ambiguities=ambiguities, problems=problems)
        since = today_kolkata() - timedelta(days=1 if (day or "").lower() in ("kal", "yesterday") else 7)
        async with workspace_transaction(self._engine, self._actor, self._workspace_id) as (conn, _):
            rows = await fetch_all(
                conn,
                """
                SELECT r.id, r.short_ref, r.summary, r.kind, e.effective_date, r.result::text AS result_text
                FROM confirmation_receipt r
                JOIN business_event e ON e.id = r.business_event_id
                WHERE r.kind = ANY(:kinds) AND e.effective_date >= :since
                  AND (CAST(:party AS text) IS NULL OR r.result::text LIKE '%' || CAST(:party AS text) || '%')
                  AND (CAST(:crop AS text) IS NULL
                       OR lower(r.result::text) LIKE '%' || lower(CAST(:crop AS text)) || '%')
                  AND NOT EXISTS (SELECT 1 FROM draft d WHERE d.kind = 'amendment' AND d.status = 'committed'
                                  AND d.payload->>'target_id' = CAST(r.id AS text))
                ORDER BY r.created_at DESC LIMIT 50
                """,
                {
                    "kinds": list(kinds),
                    "since": since,
                    "party": party["id"] if party else None,
                    "crop": _crop_name(crop or self._crop_in_text()),
                },
            )
        mentioned = await self._parties_in_text()
        narrowed = [r for r in rows if all(pid in r["result_text"] for pid in mentioned)]
        rows = (narrowed or rows)[:10]
        if len(rows) == 1:
            fields["target_id"] = str(rows[0]["id"])
            fields["target_kind"] = rows[0]["kind"]
        elif rows:
            ambiguities["record"] = [{"ref": r["short_ref"], "name": r["summary"]} for r in rows]
        else:
            problems["record"] = "I could not find a recent saved record matching that. Say the party and day again."
        return await self._record("amendment", fields, missing=missing, ambiguities=ambiguities, problems=problems)

    def _crop_in_text(self) -> str | None:
        text = normalize_text(self._turn_text or "")
        for alias in _CROP_ALIASES:
            if normalize_text(alias) and normalize_text(alias) in text.split():
                return alias
        return None

    async def _parties_in_text(self) -> list[str]:
        """Parties named in the user's own words (any script), used only to narrow a correction's target."""
        tokens = [name_skeleton(t) for t in re.split(r"[\s,.;:!?।]+", self._turn_text or "") if t]
        tokens = [t for t in tokens if t]
        if not tokens:
            return []
        async with workspace_transaction(self._engine, self._actor, self._workspace_id) as (conn, _):
            parties = await search_parties(conn, None, None, limit=500)
            merged = await merged_away_ids(conn)
        found: list[str] = []
        for p in parties:
            if p["id"] in merged:
                continue
            for name in (p["display_name"], p.get("original_script_name")):
                parts = [name_skeleton(t) for t in (name or "").split()]
                parts = [x for x in parts if x]
                if parts and any(tokens[i : i + len(parts)] == parts for i in range(len(tokens))):
                    found.append(p["id"])
                    break
        return found

    async def answer_transport(
        self,
        all_rupees: str | None = None,
        farmer_query: str | None = None,
        farmer_rupees: str | None = None,
        others_rupees: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        """One answer for the note's pending transport question: same amount for all lots, a farmer's amount,
        and/or an amount for the rest. Applied by the server to this conversation's blocked lot drafts."""
        self.calls += 1
        self._note_extra(extra)
        problems: dict[str, str] = {}
        answer: dict[str, Any] = {"assignments": [], "others": None}
        for raw in (all_rupees, others_rupees):
            if raw is not None:
                paise = _paise(raw)
                if paise is None:
                    problems["transport"] = _unreadable("transport charge", raw)
                else:
                    answer["others"] = paise
        if farmer_query and farmer_rupees is not None:
            paise = _paise(farmer_rupees)
            if paise is None:
                problems["transport"] = _unreadable("transport charge", farmer_rupees)
            else:
                answer["assignments"].append({"farmer": farmer_query, "paise": paise})
        if not answer["assignments"] and answer["others"] is None and not problems:
            problems["transport"] = "Say the transport amount (₹ each, or 0)."
        # several calls in one note merge into a single answer
        for p in self.proposals:
            if p["intent"] == "transport_answer" and not problems:
                p["fields"]["assignments"] += answer["assignments"]
                if answer["others"] is not None:
                    p["fields"]["others"] = answer["others"]
                return {"status": "ready", "answer": p["fields"]}
        return await self._record("transport_answer", answer, problems=problems)

    # -- D42: exact arithmetic and server-computed answers ---------------------------------------------------

    async def calculate(self, expression: str, **extra: Any) -> dict[str, Any]:
        """Exact Decimal arithmetic (+ - * / and percent); money rounds ROUND_HALF_UP to the paisa."""
        self.calls += 1
        self._note_extra(extra)
        try:
            value = safe_calculate(expression)
        except ValueError as exc:
            out = {"error": str(exc)}
        else:
            out = {"expression": expression, "result": value}
        self.results.append(out)
        return out

    def _lang_hi(self) -> bool:
        text = self._turn_text or ""
        if any("\u0900" <= ch <= "\u097f" for ch in text):
            return True
        words = set(re.findall(r"[a-z]+", text.lower()))
        return bool(words & {"ka", "ki", "ko", "kitna", "hai", "baaki", "dena", "lena", "aaj", "hisaab", "batao"})

    def _answered(self, out: dict[str, Any]) -> dict[str, Any]:
        text = out.get("text_hi") if self._lang_hi() else out.get("text_en")
        self.proposals.append(
            {
                "intent": "query",
                "status": "answered",
                "answer": text or "",
                "fields": {},
                "missing_fields": [],
                "ambiguities": {},
                "problems": {},
                "data": out.get("data"),
            }
        )
        result = {"answer": text, "data": out.get("data")}
        self.results.append(result)
        return result

    async def _need(self, ref: dict[str, Any], label: str) -> dict[str, Any] | None:
        if "id" in ref:
            return None
        if "ambiguous" in ref:
            out = {"needs": label, "candidates": ref["ambiguous"]}
        elif ref.get("missing"):
            out = {"needs": label}
        else:
            out = {"needs": label, "problem": f"No {label} with that name was found."}
        self.results.append(out)
        return out

    async def answer_farmer_payable(
        self, farmer_query: str | None = None, crop: str | None = None, lot_ref: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        from app.voice import answers

        self.calls += 1
        self._note_extra(extra)
        ref = await self._party_ref(farmer_query, "farmer")
        if need := await self._need(ref, "farmer"):
            return need
        lot_id = None
        if crop or lot_ref:
            lots = await answers.find_lots(
                self._engine,
                self._actor,
                self._workspace_id,
                farmer_query=farmer_query,
                crop=_crop_name(crop),
                lot_ref=lot_ref,
            )
            if len(lots) == 1:
                lot_id = lots[0]["id"]
        out = await answers.farmer_payable(self._engine, self._actor, self._workspace_id, ref["id"], lot_id)
        return self._answered(out)

    async def answer_buyer_due(self, buyer_query: str | None = None, **extra: Any) -> dict[str, Any]:
        from app.voice import answers

        self.calls += 1
        self._note_extra(extra)
        ref = await self._party_ref(buyer_query, "buyer")
        if need := await self._need(ref, "buyer"):
            return need
        return self._answered(await answers.buyer_due(self._engine, self._actor, self._workspace_id, ref["id"]))

    async def answer_lot_status(
        self, farmer_query: str | None = None, crop: str | None = None, lot_ref: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        from app.voice import answers

        self.calls += 1
        self._note_extra(extra)
        lots = await answers.find_lots(
            self._engine,
            self._actor,
            self._workspace_id,
            farmer_query=farmer_query,
            crop=_crop_name(crop),
            lot_ref=lot_ref,
        )
        if len(lots) != 1:
            out = {"needs": "lot", "candidates": lots[:10]} if lots else {"needs": "lot", "problem": "No such lot."}
            self.results.append(out)
            return out
        return self._answered(await answers.lot_status(self._engine, self._actor, self._workspace_id, lots[0]["id"]))

    async def answer_day_summary(self, business_date: str | None = None, **extra: Any) -> dict[str, Any]:
        from datetime import date as _date

        from app.voice import answers

        self.calls += 1
        self._note_extra(extra)
        day = None
        if business_date:
            try:
                day = _date.fromisoformat(business_date)
            except ValueError:
                day = None
        return self._answered(await answers.day_summary(self._engine, self._actor, self._workspace_id, day))

    async def answer_commission(self, period: str | None = None, **extra: Any) -> dict[str, Any]:
        from app.voice import answers

        self.calls += 1
        self._note_extra(extra)
        period = period if period in ("today", "week", "month") else "today"
        return self._answered(await answers.commission(self._engine, self._actor, self._workspace_id, period))

    async def answer_cash_position(self, **extra: Any) -> dict[str, Any]:
        from app.voice import answers

        self.calls += 1
        self._note_extra(extra)
        return self._answered(await answers.cash_position(self._engine, self._actor, self._workspace_id))

    async def answer_party_statement(
        self, party_query: str | None = None, days: int | None = None, **extra: Any
    ) -> dict[str, Any]:
        from app.voice import answers

        self.calls += 1
        self._note_extra(extra)
        found = await self._parties(party_query or "", None)
        exact = [p for p in found if _same_name(p, party_query or "")] or found
        if len(exact) != 1:
            out = {"needs": "party", "candidates": [_party_brief(p) for p in exact[:10]]}
            self.results.append(out)
            return out
        n = days if isinstance(days, int) and 1 <= days <= 90 else 7
        return self._answered(
            await answers.party_statement_summary(self._engine, self._actor, self._workspace_id, exact[0]["id"], n)
        )

    async def _open_drafts(self, ids: list[UUID] | None = None) -> list[dict[str, Any]]:
        """The actor's own open, unexpired drafts: by explicit ids, else those produced in this conversation."""
        async with workspace_transaction(self._engine, self._actor, self._workspace_id) as (conn, _):
            if ids is not None:
                where, params = "d.id = ANY(:ids)", {"ids": ids}
            else:
                where = "d.id IN (SELECT unnest(s.draft_ids) FROM source_message s WHERE s.conversation_id = :conv)"
                params = {"conv": self._conversation_id}
            return await fetch_all(
                conn,
                f"SELECT d.id, d.kind, d.status, d.revision, d.payload, d.preview FROM draft d "
                f"WHERE {where} AND d.created_by = :uid AND d.status IN ('awaiting_confirmation', 'blocked') "
                f"AND d.expires_at > now() ORDER BY d.created_at",
                {**params, "uid": self._actor.user_id},
            )

    async def resolve_target(self) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """Explicit draft id in the user's words -> reply target -> the unique open draft in this conversation.

        Model-supplied ids are never accepted; anything else is a clarification listing the candidates.
        """
        explicit = [UUID(m) for m in _UUID_IN_TEXT.findall(self._turn_text or "")]
        if explicit:
            found = await self._open_drafts(explicit)
            return (found[0], []) if len(found) == 1 else (None, found)
        if self._reply_to_draft_id is not None:
            found = await self._open_drafts([self._reply_to_draft_id])
            if found:
                return found[0], []
        if self._conversation_id is None:
            return None, []
        pending = await self._open_drafts()
        return (pending[0], []) if len(pending) == 1 else (None, pending)

    async def _targeted(self, intent: str, extra: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        self.calls += 1
        self._note_extra(extra)
        target, candidates = await self.resolve_target()
        if target is None:
            proposal = {
                "intent": intent,
                "status": "incomplete",
                "fields": {},
                "missing_fields": ["draft"],
                "ambiguities": {"draft": [_draft_brief(c) for c in candidates]} if candidates else {},
                "problems": {} if candidates else {"draft": "There is no open draft to change."},
            }
            self.proposals.append(proposal)
        return target, (proposal if target is None else {})

    async def patch_draft(
        self,
        rate_rupees: str | None = None,
        quantity: str | None = None,
        payment_mode: str | None = None,
        amount_received_rupees: str | None = None,
        price_unit: str | None = None,
        party_query: str | None = None,
        crop: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        candidate, others = await self.resolve_target()
        if candidate is None and not others and (rate_rupees is not None or quantity is not None):
            # No open draft to change: the user is correcting a saved record.
            return await self.propose_correction(
                record="sale",
                party_query=party_query,
                crop=crop,
                quantity=quantity,
                rate_rupees=rate_rupees,
                **extra,
            )
        target, pending = await self._targeted("patch", extra)
        if target is None:
            return {"status": "incomplete", "ambiguities": pending["ambiguities"], "problems": pending["problems"]}
        patch: dict[str, Any] = {}
        problems: dict[str, str] = {}
        if target["kind"] != "sale":
            problems["draft"] = "Only sale drafts can be changed by voice."
        for key, raw in (("rate_rupees", rate_rupees), ("quantity", quantity)):
            if raw is not None:
                value = _exact_number(raw)
                if value is None:
                    problems[key] = _unreadable("rate" if key == "rate_rupees" else key, raw)
                else:
                    patch[key] = value
        if payment_mode is not None:
            mode = _PAYMENT_ALIASES.get(payment_mode.strip().lower())
            if mode is None:
                problems["payment_mode"] = "Use credit, cash, UPI or bank."
            else:
                patch["payment_mode"] = mode
        if price_unit is not None:
            pu = _UNIT_ALIASES.get(price_unit.strip().lower())
            if pu is None:
                problems["price_unit"] = "Unknown price unit."
            else:
                patch["price_unit"] = pu
        if amount_received_rupees is not None:
            amt = _exact_number(amount_received_rupees)
            exponent = Decimal(amt).as_tuple().exponent if amt is not None else 0
            if amt is None or not isinstance(exponent, int) or exponent < -2:
                problems["amount_received_rupees"] = "Amount received must be in rupees and paise."
            else:
                patch["amount_received_paise"] = str(int(Decimal(amt) * 100))
        if not patch and not problems:
            problems["patch"] = "Say which detail to change."
        proposal = {
            "intent": "patch",
            "status": "ready" if not problems else "incomplete",
            "draft_id": str(target["id"]),
            "expected_revision": target["revision"],
            "fields": patch,
            "missing_fields": [],
            "ambiguities": {},
            "problems": problems,
        }
        self.proposals.append(proposal)
        return {
            "status": proposal["status"],
            "target_draft": _draft_brief(target),
            "changes": patch,
            "problems": problems,
        }

    async def cancel_draft(self, **extra: Any) -> dict[str, Any]:
        candidate, others = await self.resolve_target()
        if candidate is None and not others:
            # Nothing open: the entry was already recorded, so "cancel" means undo it.
            return await self.undo_last(**extra)
        target, pending = await self._targeted("cancel", extra)
        if target is None:
            return {"status": "incomplete", "ambiguities": pending["ambiguities"], "problems": pending["problems"]}
        self.proposals.append(
            {
                "intent": "cancel",
                "status": "ready",
                "draft_id": str(target["id"]),
                "fields": {},
                "missing_fields": [],
                "ambiguities": {},
                "problems": {},
            }
        )
        return {"status": "ready", "target_draft": _draft_brief(target)}

    async def ask_clarification(self, question: str, missing_fields: list[str] | None = None, **extra: Any) -> dict:
        self.calls += 1
        self._note_extra(extra)
        self.clarifications.append(
            {"question": (question or "").strip()[:500], "missing_fields": [str(f)[:40] for f in missing_fields or []]}
        )
        return {"recorded": True}
