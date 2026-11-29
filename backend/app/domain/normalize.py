from __future__ import annotations

import re
import unicodedata

_LATIN_LIMIT = 0x0250
_SPACE = re.compile(r"\s+")
_PUNCT = re.compile(r"[\.\,\-_'\"`/\\()\[\]{}]+")


def normalize_text(value: str | None) -> str:
    """Case- and diacritic-insensitive search form.

    Combining marks are stripped only after Latin letters: Indic vowel signs are also combining marks and
    removing them would change the name itself.
    """
    if not value:
        return ""
    out: list[str] = []
    last_base = 0
    for ch in unicodedata.normalize("NFKD", value):
        if unicodedata.combining(ch) or unicodedata.category(ch) == "Mn":
            if last_base < _LATIN_LIMIT:
                continue
        else:
            last_base = ord(ch)
        out.append(ch)
    s = unicodedata.normalize("NFC", "".join(out)).casefold()
    s = _PUNCT.sub(" ", s)
    return _SPACE.sub(" ", s).strip()


def phone_digits(value: str | None) -> str:
    if not value:
        return ""
    digits = re.sub(r"\D", "", value)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    return digits


def like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
