"""Shared Malaysian mobile-number validation and canonical formatting."""

import re


MALAYSIAN_PHONE_ERROR = (
    "Enter a valid Malaysian mobile number, such as 0123456789, "
    "01112345678 or +60123456789."
)

_MOBILE_LOCAL = re.compile(r"(?:011[0-9]{8}|01[02346789][0-9]{7})\Z")
_ALLOWED_PHONE_CHARACTERS = re.compile(r"[0-9+()\s-]+\Z")


def normalize_malaysian_phone(value) -> str | None:
    """Return a validated Malaysian mobile number in compact ``+60`` form.

    Common display separators are accepted on input and omitted from output.
    Malaysian mobile prefixes and their subscriber-number lengths follow the
    national formats already used by AquaLoad's checkout validation.
    """
    raw = str(value or "").strip()
    if not raw or not _ALLOWED_PHONE_CHARACTERS.fullmatch(raw):
        return None

    compact = re.sub(r"[\s()\-]", "", raw)
    if compact.count("+") > 1 or ("+" in compact and not compact.startswith("+")):
        return None

    if compact.startswith("0060"):
        compact = "+60" + compact[4:]
    elif compact.startswith("60") and not compact.startswith("+60"):
        compact = "+" + compact

    if compact.startswith("+60"):
        local = "0" + compact[3:]
    elif compact.startswith("0"):
        local = compact
    else:
        return None

    if not _MOBILE_LOCAL.fullmatch(local):
        return None
    return "+60" + local[1:]


def validate_malaysian_phone(value) -> tuple[bool, str]:
    """Return a clear validation result for a Malaysian mobile number."""
    if normalize_malaysian_phone(value):
        return True, ""
    return False, MALAYSIAN_PHONE_ERROR


def display_malaysian_phone(value) -> str:
    """Display valid legacy numbers canonically; preserve invalid source text."""
    normalized = normalize_malaysian_phone(value)
    return normalized if normalized else str(value or "")


def phone_search_patterns(value) -> list[str]:
    """Build search patterns that match canonical data from local or +60 input."""
    raw = str(value or "").strip().lower()
    if not raw:
        return []
    patterns = {f"%{raw}%"}
    digits = re.sub(r"[^0-9]", "", raw)
    if digits:
        if digits.startswith("0") and len(digits) > 1:
            patterns.add(f"%+60{digits[1:]}%")
        elif digits.startswith("60"):
            patterns.add(f"%+{digits}%")
        else:
            patterns.add(f"%{digits}%")
    return sorted(patterns)
