"""Name normalisation. MUST match SQL function pdd.normalise_name() (tested in test_normalise.py)."""
from __future__ import annotations

import math
import re
import unicodedata

_DISALLOWED = re.compile(r"[^\w\s()/&-]|_", re.UNICODE)
_SPACES = re.compile(r"\s+")


def is_missing(value: object) -> bool:
    """None, NaN, pandas NA/NaT — pandas 3 string columns use NaN for missing, not None."""
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return type(value).__name__ in {"NAType", "NaTType"}


def normalise_name(raw: str | None) -> str | None:
    """NFKC, punctuation (except ( ) / & -) -> space, collapse whitespace, trim, upper. Empty -> None."""
    if is_missing(raw):
        return None
    text = unicodedata.normalize("NFKC", str(raw))
    text = _DISALLOWED.sub(" ", text)
    text = _SPACES.sub(" ", text).strip().upper()
    return text or None


def display_name(normalised: str) -> str:
    """Readable canonical name for a newly seen entity: 'TOMATO HYBRID' -> 'Tomato Hybrid'."""
    keep_upper = {"FAQ", "APMC", "UP", "MP"}
    return " ".join(w if w in keep_upper else w.capitalize() for w in normalised.split(" "))
