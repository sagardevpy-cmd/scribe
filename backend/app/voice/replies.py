"""Deterministic user-facing assistant text. Model free text never reaches the user as a draft summary, and any
clarification wording that claims a save/record is replaced: only a real confirmation receipt may say saved."""

from __future__ import annotations

import re
from typing import Any

from app.domain.draft_kinds import rupees

NOT_SAVED_HI = "Draft taiyaar hai, abhi save nahi hua. Confirm karne par hi save hoga."
NEUTRAL_QUESTION = "Please check the details and say the entry again."

_SAVE_CLAIM = re.compile(
    r"(\b(saved|recorded|posted|confirmed|committed|done)\b|record\s*(kar|kiya|ho)|save\s*(kar|kiya|ho)|"
    r"\bho\s*(gaya|gayi|gyi|gya)\b|\bdarj\b|\bpakka\b|दर्ज|सेव|रिकॉर्ड|हो\s*गया|हो\s*गई|सेव\s*कर)",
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
