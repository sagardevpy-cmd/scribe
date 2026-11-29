"""Deterministic user-facing assistant text. Model free text never reaches the user as a draft summary, and any
clarification wording that claims a save/record is replaced: only a real confirmation receipt may say saved."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from app.domain.draft_kinds import rupees

NOT_SAVED_HI = "Draft taiyaar hai, abhi save nahi hua. Confirm karne par hi save hoga."
NEUTRAL_QUESTION = "Please check the details and say the entry again."

_SAVE_CLAIM = re.compile(
    r"(\b(saved|recorded|posted|confirmed|committed|done|added|noted|entered|stored|logged)\b|"
    r"record\s*(kar|kiya|ho)|save\s*(kar|kiya|ho)|entry\s*(kar|ho)|\bkar\s*(di|diya|diye|li|liya|liye)\b|"
    r"\blikh\s*(li|liya|di|diya|diye)\b|\bho\s*(gaya|gayi|gyi|gya|chuka|chuki|chuke)\b|\bdarj\b|\bpakka\b|"
    r"दर्ज|सेव|रिकॉर्ड|हो\s*गया|हो\s*गई|हो\s*चुक|सेव\s*कर|लिख\s*(ली|लिया|दी|दिया)|कर\s*(दी|दिया|ली|लिया))",
    re.IGNORECASE,
)
_MODES = {"credit": "credit (udhaar)", "cash": "cash", "upi": "UPI", "bank": "bank"}


def claims_save(text: str | None) -> bool:
    return bool(text) and bool(_SAVE_CLAIM.search(text or ""))


def guard_question(text: str | None, fallback: str) -> str:
    """Model wording is allowed only for questions, and never when it claims something was saved."""
    if not text or not text.strip() or claims_save(text):
        return fallback
    return text.strip()


def describe_proposal(kind: str, fields: dict[str, Any]) -> str:
    """Server text for a proposal not yet drafted (e.g. waiting for a new party)."""
    if kind == "lot_intake":
        return (
            (
                f"Arrival {fields.get('quantity', '?')} {fields.get('unit', '')} {fields.get('crop', '')} "
                f"from {fields.get('party_name', '')}"
            )
            .replace("  ", " ")
            .strip()
        )
    if kind in ("payout", "advance", "collection", "opening_balance"):
        amount = fields.get("amount_paise")
        money = rupees(int(amount)) if amount else "?"
        return f"{kind.replace('_', ' ').capitalize()} {money} for {fields.get('party_name', '')}".strip()
    return kind.replace("_", " ").capitalize()


def _draft_line(draft: dict[str, Any]) -> str:
    pv = draft.get("preview") or {}
    pl = draft.get("payload") or {}
    if draft.get("kind") == "amendment":
        ref = re.search(r"R-\d+", str(pv.get("summary") or ""))
        target = ref.group(0) if ref else "the saved record"
        replacement = pl.get("replacement") or {}
        labels = {"quantity": "quantity", "rate_rupees": "rate ₹", "amount_paise": "amount"}
        changes = ", ".join(
            f"{labels.get(k, k.replace('_', ' '))} {rupees(int(v)) if k.endswith('_paise') else v}"
            for k, v in replacement.items()
        )
        if pl.get("action") == "reverse" or not changes:
            return f"Cancel saved record {target}"
        return f"Correction to {target}: {changes}"
    if draft.get("kind") == "lot_intake":
        farmer = (pv.get("farmer") or {}).get("display_name") or ""
        line = f"Arrival {pl.get('quantity')} {pl.get('unit')} {pl.get('crop')} from {farmer}".strip()
        if pv.get("proposed_lot_ref"):
            line += f" (lot {pv['proposed_lot_ref']})"
        return line
    if draft.get("kind") == "sale":
        crop = (pv.get("lot") or {}).get("crop") or ""
        buyer = (pv.get("buyer") or {}).get("display_name") or ""
        unit = pv.get("unit") or ""
        price_unit = pv.get("price_unit") or unit
        parts = [f"Sale {pv.get('quantity') or pl.get('quantity')} {unit} {crop}".strip()]
        if buyer:
            parts.append(f"to {buyer}")
        if pv.get("rate_rupees"):
            parts.append(f"at ₹{pv['rate_rupees']}/{price_unit}")
        line = " ".join(parts)
        if pv.get("gross_paise") is not None:
            line += f" = {rupees(int(pv['gross_paise']))}"
        mode = pv.get("payment_mode") or pl.get("payment_mode")
        if mode:
            line += f", {_MODES.get(mode, mode)}"
        return line
    if draft.get("kind") == "party_create":
        roles = "/".join(pl.get("roles") or []) or "party"
        return f"New {roles} {pl.get('display_name', '')}".strip()
    return str(pv.get("summary") or draft.get("kind") or "Draft")


def drafts_ready_text(drafts: list[dict[str, Any]]) -> str:
    lines = "; ".join(_draft_line(d) for d in drafts)
    noun = "Draft" if len(drafts) == 1 else f"{len(drafts)} drafts"
    return f"{noun} ready (not saved yet): {lines}. Review and confirm to save. {NOT_SAVED_HI}"


def turn_reply_text(actions: list[tuple[str, dict[str, Any]]]) -> str:
    """Deterministic reply for a turn's draft outcomes: ready, updated (new revision) or cancelled."""
    parts: list[str] = []
    ready = [d for a, d in actions if a == "ready"]
    if ready:
        parts.append(drafts_ready_text(ready))
    for action, d in actions:
        if action == "updated":
            parts.append(
                f"Draft updated (not saved yet): {_draft_line(d)}. The earlier preview can no longer be confirmed. "
                f"Review and confirm to save. {NOT_SAVED_HI}"
            )
        elif action == "cancelled":
            parts.append(f"Draft cancelled: {_draft_line(d)}. Nothing was saved.")
    return " ".join(parts)


def recorded_line(draft: dict[str, Any], receipt: dict[str, Any] | None) -> str:
    """Server text for an entry that WAS recorded (only called with a real confirmation receipt)."""
    line = _draft_line(draft)
    party = ((receipt or {}).get("result") or {}).get("party") or {}
    if draft.get("kind") == "party_create" and party.get("short_ref"):
        line += f" ({party['short_ref']})"
    ref = (receipt or {}).get("short_ref")
    return f"{line}, receipt {ref}" if ref else line


def recorded_text(items: list[tuple[dict[str, Any], dict[str, Any] | None]]) -> str:
    if not items:
        return ""
    return "Recorded: " + "; ".join(recorded_line(d, r) for d, r in items) + "."


# -- D42: tool results returned to the model, and the reply grounding validator --------------------------------


def _money_view(value: Any) -> str:
    paise = int(value)
    text = rupees(abs(paise))
    return text if paise >= 0 else f"{text} (reverse direction)"


def execution_result(draft: dict[str, Any], receipt: dict[str, Any] | None) -> dict[str, Any]:
    """What a tool returns to the model after carrying out a proposal: the real outcome, amounts in rupees."""
    preview = draft.get("preview") or {}
    out: dict[str, Any] = {
        "recorded": receipt is not None,
        "kind": draft["kind"],
        "draft_id": draft["id"],
        "status": "recorded" if receipt else draft["status"],
        "summary": _draft_line(draft),
    }
    if receipt:
        out["receipt_ref"] = receipt["short_ref"]
        party = (receipt.get("result") or {}).get("party") or {}
        if party:
            out["party"] = {"id": party.get("id"), "ref": party.get("short_ref"), "name": party.get("display_name")}
        lot = (receipt.get("result") or {}).get("lot") or {}
        if lot:
            out["lot"] = {"id": lot.get("id"), "ref": lot.get("short_ref")}
    else:
        out["still_needed"] = preview.get("missing_fields") or []
    amounts = {
        k.removesuffix("_paise"): _money_view(v)
        for k, v in preview.items()
        if k.endswith("_paise") and isinstance(v, int | str) and str(v).lstrip("-").isdigit()
    }
    if amounts:
        out["amounts"] = amounts
    for key in ("quantity", "unit", "rate_rupees", "stock_after", "payment_mode"):
        if preview.get(key) is not None:
            out[key] = preview[key]
    return out


_REF = re.compile(r"\b[A-Z]{1,3}-\d+\b")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[:/.]\d{2}(?:[:/.]\d{2,4})?\b")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_MINUS = re.compile(r"(?:^|[\s(₹])[-−–]\s*₹?\s*\d|₹\s*[-−–]\s*\d")


def _canon(token: str) -> str | None:
    t = token.replace(",", "")
    try:
        d = Decimal(t)
    except Exception:
        return None
    return format(d.normalize(), "f") if d == d.to_integral_value() else format(d.quantize(Decimal("0.01")), "f")


def numbers_in(text: str) -> set[str]:
    text = _DATE.sub(" ", _REF.sub(" ", text or ""))
    out = set()
    for tok in _NUMBER.findall(text):
        c = _canon(tok)
        if c is not None:
            out.add(c)
    return out


def allowed_numbers(snapshot: str, user_text: str, results: list[dict[str, Any]]) -> set[str]:
    """Numbers the model may state: from the context snapshot, the user's own words, and this turn's tool results
    (paise values are also allowed in rupees)."""
    import json

    allowed = numbers_in(snapshot) | numbers_in(user_text)
    blob = json.dumps(results, ensure_ascii=False, default=str)
    allowed |= numbers_in(blob)
    for tok in re.findall(r'"[a-z_]*paise"\s*:\s*"?(-?\d+)"?', blob):
        paise = abs(int(tok))
        allowed.add(_canon(str(Decimal(paise) / 100)) or "")
    return {a for a in allowed if a}


def validate_reply(reply: str, allowed: set[str], committed: int) -> list[str]:
    """Grounding validator for model-written replies. Returns problems (empty = acceptable)."""
    problems: list[str] = []
    text = (reply or "").strip()
    if not text:
        return ["empty reply"]
    if _MINUS.search(text):
        problems.append("minus sign in an amount (use words like 'lena hai' / 'dena hai')")
    unknown = sorted(n for n in numbers_in(text) if n not in allowed and n not in {"0", "1"})
    if unknown:
        problems.append("numbers not found in tool results or context: " + ", ".join(unknown[:8]))
    if committed == 0 and claims_save(text) and not re.search(r"(nahi|nahin|not|नहीं)", text, re.IGNORECASE):
        problems.append("claims something was recorded but nothing was recorded in this turn")
    return problems
