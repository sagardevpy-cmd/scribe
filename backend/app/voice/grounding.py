"""Reply grounding check for the agentic voice assistant (D42).

The model writes the final reply itself. Before it is shown, every money amount,
quantity and large bare number in it must appear in this turn's tool results, the
business snapshot or the user's own words; it must not show negative amounts; and it
must not claim a record that was not committed. Pure, deterministic, no I/O.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_DEV = "ऀ-ॿ"

_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_MONTHS = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
    r"|जनवरी|फ़रवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|सितम्बर|अक्टूबर|अक्तूबर|नवंबर|नवम्बर|दिसंबर|दिसम्बर"
)
_DATE_TIME_RE = re.compile(
    rf"""
    \d{{4}}-\d{{1,2}}-\d{{1,2}}(?:[T\s]\d{{1,2}}:\d{{2}}(?::\d{{2}}(?:\.\d+)?)?(?:Z|[+-]\d{{2}}:?\d{{2}})?)?
    | \d{{1,2}}[/.-]\d{{1,2}}[/.-]\d{{2,4}}
    | \d{{1,2}}:\d{{2}}(?::\d{{2}})?(?:\s*(?:am|pm|बजे|baje))?
    | \d{{1,2}}\s*(?:am|pm|बजे|baje)(?![a-z{_DEV}])
    | \d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MONTHS})(?![a-z{_DEV}])(?:,?\s+\d{{4}})?
    | (?<![a-z])(?:{_MONTHS})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?
    """,
    re.I | re.X,
)
_REF_RE = re.compile(r"(?<![A-Za-z0-9])(?!(?:RS|INR)-)([A-Z]{1,3})-(\d{1,8})(?![\d])", re.I)

_NUM = r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_NUM_RE = re.compile(rf"(?<![A-Za-z\d_.])(?:{_NUM})(?!\d)")
_SIGN = "-−–‐‑"
_CURRENCY_PREFIX = r"₹|(?<![a-z])rs\.?|(?<![a-z])inr|रु\.?|रू\.?"
_PREFIX_SPACER = re.compile(rf"({_CURRENCY_PREFIX})(?=[{_SIGN}]?\d)", re.I)
_PREFIX_AT_END = re.compile(rf"(?:{_CURRENCY_PREFIX})\s*(?P<sign>[{_SIGN}]\s*)?$", re.I)

_MULTIPLIERS = {
    "lakh": 100_000,
    "lakhs": 100_000,
    "lac": 100_000,
    "lacs": 100_000,
    "लाख": 100_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
    "करोड़": 10_000_000,
    "hazar": 1_000,
    "hazaar": 1_000,
    "hajar": 1_000,
    "thousand": 1_000,
    "हज़ार": 1_000,
    "हजार": 1_000,
}
_END = rf"(?![a-z{_DEV}])"
_MULT_RE = re.compile(
    r"\s*(" + "|".join(sorted(map(re.escape, _MULTIPLIERS), key=len, reverse=True)) + ")" + _END, re.I
)
_CURRENCY_SUFFIX_RE = re.compile(
    r"\s*(?:/-|(?:rupees?|rupaye|rupaiye|rupay|rupiya|rupaiya|rs\.?|inr|रुपये|रुपए|रुपया|रुपयों|रुपयो|रुपैया|रु\.?)" + _END + ")",
    re.I,
)
_QUANTITY_SUFFIX_RE = re.compile(
    r"\s*(?:crates?|karet|kret|carats?|kgs?|kilos?|kilograms?|quintals?|qtls?|kuntal|tons?|tonnes?|grams?|gms?|gm"
    r"|bags?|bori|bora|boriyan|boxes|box|petis?|peti|dozens?|darjan|nag|pieces?|pcs|bundles?|sacks?|cartons?"
    r"|katta|katte|dibba|dibbe"
    r"|क्रेट|कैरेट|किलोग्राम|किलो|केजी|क्विंटल|कुंतल|टन|ग्राम|बोरियां|बोरियाँ|बोरी|बोरा|बोरे|पेटियां|पेटियाँ|पेटी"
    r"|दर्जन|नग|पीस|बंडल|डिब्बा|डिब्बे|कट्टा|कट्टे)" + _END,
    re.I,
)
_PERCENT_RE = re.compile(r"\s*(?:%|percent|pratishat|प्रतिशत)", re.I)

_SENTENCE_RE = re.compile(r"(?:[^।!?\n.|]|(?<=\d)\.(?=\d)|(?<=rs)\.|(?<=Rs)\.|(?<=RS)\.)+[।!?\n.|]?")
_NEGATION_AFTER = re.compile(r"^\W{0,3}(?:\S+\s+){0,2}?(?:नहीं|नही|nahi|nahin|nhi|not|na\b)", re.I)
_NEGATION_BEFORE = re.compile(
    r"(?:\b(?:not|never|will|would|can|could|should|shall|to|must|may)\s+(?:be\s+|have\s+been\s+)?|n't\s+(?:be\s+|been\s+)?)$",
    re.I,
)
_FUTURE_AFTER = re.compile(
    r"^\s*(?:कर(?:ूँ|ूं|ू|ें|े|ना|ेंगे|ूंगा|ूँगा|ेगा|ेगी)|karun|karoon|karu|karein|karen|karna|karenge|karunga|kar\s*d[ou]{1,2}n|kare\b)",
    re.I,
)
_CLAIM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:recorded|saved|logged|entered|posted)\b", re.I),
    re.compile(
        r"\b(?:record|save|darj|post|log|note|add|enter|entry|likh)\s*"
        r"(?:ho\s*(?:gay[aie]|gai|gaye|chuk[ai])|kar\s*(?:diy[aie]|di|diye|liy[aie]|li|liye)|kiy[aie]|hu[aie]|ki\s*gay[aie]"
        r"|bana\s*(?:di|diya|li|liya))\b",
        re.I,
    ),
    re.compile(r"\bdarj\b", re.I),
    re.compile(
        r"(?:रिकॉर्ड|रिकार्ड|दर्ज|सेव|एंट्री|एन्ट्री|नोट|जोड़|जोड़|जोड|लिख|पोस्ट)\s*"
        r"(?:कर\s*(?:दी|दिया|दिए|ली|लिया|लिए)|हो\s*(?:गया|गई|गयी|गए|चुका|चुकी)|हुआ|हुई|हुए|की\s*(?:गई|गयी)|किया\s*गया|किए\s*गए"
        r"|बना\s*(?:दी|दिया))"
    ),
    re.compile(r"(?:दर्ज|रिकॉर्ड|रिकार्ड|सेव)"),
)
_GENERIC_DONE_RE = re.compile(
    r"हो\s*(?:गया|गई|गयी|गए)|\bho\s*(?:gaya|gayi|gai|gaye)\b|\bdone\b|कर\s*(?:दिया|दी|दिए)|\bkar\s*(?:diya|di|diye)\b"
    r"|\badded\b",
    re.I,
)
_ENTRY_WORD_RE = re.compile(
    r"एंट्री|एन्ट्री|रसीद|बिक्री|भुगतान|जमा|\bentry\b|\bentries\b|\breceipt\b|\bsale\b|\bbikri\b|\bpayment\b|\bjama\b"
    r"|\bledger\b|\bkhata\b|खाता|खाते",
    re.I,
)


@dataclass(frozen=True)
class GroundingResult:
    ok: bool
    problems: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Found:
    kind: str  # "money" | "quantity" | "number"
    value: Decimal
    negative: bool
    grouped: bool


def _normalise(text: str) -> str:
    return text.translate(_DEVANAGARI_DIGITS)


def _to_decimal(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None


def _fmt(value: Decimal) -> str:
    if value == value.to_integral_value():
        return str(int(value))
    return format(value.normalize(), "f")


def _strip_noise(text: str, refs: list[str] | None = None) -> str:
    text = _UUID_RE.sub(" ", text)
    text = _DATE_TIME_RE.sub(" ", text)

    def ref_sub(m: re.Match[str]) -> str:
        if refs is not None:
            refs.append(f"{m.group(1).upper()}-{m.group(2)}")
        return " "

    return _REF_RE.sub(ref_sub, text)


def _sign_is_negative(before: str) -> bool:
    """True when `before` ends with a minus sign that reads as a negative sign on what follows.

    A sign glued to a preceding letter or digit is a hyphen or range ("400-500"). A spaced sign
    between two values is a binary minus or a dash separator, unless it opens the text or follows
    "=", ":" or an opening bracket.
    """
    s = before.rstrip()
    gap_after = len(s) < len(before)
    if not s or s[-1] not in _SIGN:
        return False
    head = s[:-1]
    h = head.rstrip()
    gap_before = len(h) < len(head)
    lead = h[-1] if h else ""
    if lead and not gap_before and lead.isalnum():
        return False
    if not gap_after:
        return True
    return lead == "" or lead in "=:([{;,"


def _extract(text: str) -> Iterator[_Found]:
    text = _PREFIX_SPACER.sub(r"\1 ", text)
    for m in _NUM_RE.finditer(text):
        raw = m.group(0)
        value = _to_decimal(raw)
        if value is None:
            continue
        before, after = text[: m.start()], text[m.end() :]
        negative = False
        money = False
        pre = _PREFIX_AT_END.search(before)
        if pre:
            money = True
            negative = bool(pre.group("sign")) or _sign_is_negative(before[: pre.start()])
        mult = _MULT_RE.match(after)
        if mult:
            value *= _MULTIPLIERS[mult.group(1).lower()]
            after = after[mult.end() :]
        if _PERCENT_RE.match(after):
            continue
        kind = "number"
        if money or _CURRENCY_SUFFIX_RE.match(after):
            if not money:
                negative = _sign_is_negative(before)
            kind = "money"
        elif _QUANTITY_SUFFIX_RE.match(after):
            kind = "quantity"
        yield _Found(kind, value, negative, "," in raw)


def _walk(value: Any) -> Iterator[Any]:
    if isinstance(value, dict):
        for v in value.values():
            yield from _walk(v)
    elif isinstance(value, list | tuple | set | frozenset):
        for v in value:
            yield from _walk(v)
    elif hasattr(value, "model_dump"):
        yield from _walk(value.model_dump())
    else:
        yield value


def _scalar_numbers(value: Any, refs: list[str]) -> Iterator[tuple[Decimal, bool]]:
    """Yield (number, is_integer_literal) pairs from one JSON-like leaf."""
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, int):
        yield Decimal(value), True
    elif isinstance(value, float):
        yield Decimal(repr(value)), value.is_integer()
    elif isinstance(value, Decimal):
        yield value, value == value.to_integral_value() and value.as_tuple().exponent == 0
    elif isinstance(value, str):
        text = _strip_noise(_normalise(value), refs)
        for m in _NUM_RE.finditer(text):
            d = _to_decimal(m.group(0))
            if d is None:
                continue
            yield d, "." not in m.group(0)
            mult = _MULT_RE.match(text, m.end())
            if mult:
                yield d * _MULTIPLIERS[mult.group(1).lower()], False


def _checked_bare(found: _Found) -> bool:
    """Bare numbers are checked when grouped or >= 100; small counts and plain years are allowed."""
    if found.grouped:
        return True
    is_year = found.value == found.value.to_integral_value() and 1900 <= found.value <= 2100
    return found.value >= 100 and not is_year


def _grounding(sources: Iterable[Any], *, paise: bool, refs: list[str], into: set[Decimal]) -> None:
    for leaf in _walk(list(sources)):
        for number, is_int in _scalar_numbers(leaf, refs):
            into.add(number)
            if paise and is_int:
                into.add(number / 100)


def _claims_record(sentence: str) -> bool:
    for pattern in _CLAIM_PATTERNS:
        for m in pattern.finditer(sentence):
            if _NEGATION_BEFORE.search(sentence[: m.start()]):
                continue
            tail = sentence[m.end() :]
            if _NEGATION_AFTER.search(tail) or _FUTURE_AFTER.search(tail):
                continue
            return True
    if _ENTRY_WORD_RE.search(sentence) or _REF_RE.search(sentence):
        for m in _GENERIC_DONE_RE.finditer(sentence):
            if _NEGATION_AFTER.search(sentence[m.end() :]) or _NEGATION_BEFORE.search(sentence[: m.start()]):
                continue
            return True
    return False


def check_reply(
    reply: str,
    *,
    tool_results: list[dict],
    snapshot: dict | None,
    user_text: str,
    committed_refs: set[str],
) -> GroundingResult:
    problems: list[str] = []

    def add(problem: str) -> None:
        if problem not in problems:
            problems.append(problem)

    known_refs: list[str] = []
    grounded: set[Decimal] = set()
    _grounding(tool_results or [], paise=True, refs=known_refs, into=grounded)
    _grounding([snapshot] if snapshot else [], paise=True, refs=known_refs, into=grounded)
    _grounding([user_text or ""], paise=False, refs=known_refs, into=grounded)
    committed = {r.strip().upper() for r in committed_refs}
    known = committed | set(known_refs)

    text = _normalise(reply or "")
    reply_refs: list[str] = []
    stripped = _strip_noise(text, reply_refs)

    for found in _extract(stripped):
        label = _fmt(found.value)
        if found.negative and found.kind == "money":
            add(f"negative_amount:{label}")
        if found.kind == "money":
            if found.value not in grounded:
                add(f"ungrounded_amount:{label}")
        elif found.kind == "quantity":
            if found.value not in grounded:
                add(f"ungrounded_quantity:{label}")
        elif _checked_bare(found) and found.value not in grounded:
            add(f"ungrounded_number:{label}")

    for ref in reply_refs:
        if ref not in known:
            add(f"unknown_ref:{ref}")

    for sm in _SENTENCE_RE.finditer(text):
        sentence = sm.group(0)
        if sentence.rstrip().endswith("?") or not _claims_record(sentence):
            continue
        if not committed:
            add("claims_record_without_commit")
        sentence_refs: list[str] = []
        _strip_noise(sentence, sentence_refs)
        for ref in sentence_refs:
            if ref.startswith("R-") and ref in known and ref not in committed:
                add(f"claims_record_of_uncommitted:{ref}")

    return GroundingResult(ok=not problems, problems=problems)


def explain(problems: list[str]) -> str:
    if not problems:
        return ""
    values: dict[str, list[str]] = {}
    for problem in problems:
        code, _, arg = problem.partition(":")
        values.setdefault(code, [])
        if arg:
            values[code].append(arg)
    parts: list[str] = ["Your previous reply was rejected by the grounding check; rewrite it in the same language."]
    if "ungrounded_amount" in values:
        parts.append(
            "These rupee amounts are not in any tool result or the user's words: "
            f"{', '.join(values['ungrounded_amount'])}."
            " Use only amounts returned by tools, to the paisa; if you need a new figure, call the calculator or the"
            " relevant tool first instead of computing or rounding it yourself."
        )
    if "ungrounded_quantity" in values:
        parts.append(
            f"These quantities are not grounded: {', '.join(values['ungrounded_quantity'])}."
            " State only quantities the user said or a tool returned, and never convert units yourself."
        )
    if "ungrounded_number" in values:
        parts.append(
            f"These numbers are not grounded: {', '.join(values['ungrounded_number'])}. Remove them or use tool values."
        )
    if "negative_amount" in values:
        parts.append(
            f"Do not show negative amounts ({', '.join(values['negative_amount'])}); show the positive amount and say"
            " who owes whom (for example 'देना है' or 'लेना है')."
        )
    if "unknown_ref" in values:
        parts.append(
            f"These references do not exist in this conversation: {', '.join(values['unknown_ref'])}."
            " Mention only references returned by tools."
        )
    if "claims_record_without_commit" in values:
        parts.append(
            "Nothing was recorded in this turn, so do not say anything was recorded, saved or entered;"
            " say what is still needed or ask the user to confirm instead."
        )
    if "claims_record_of_uncommitted" in values:
        parts.append(
            f"These receipts were not recorded in this turn: {', '.join(values['claims_record_of_uncommitted'])};"
            " do not describe them as just recorded."
        )
    return " ".join(parts)
