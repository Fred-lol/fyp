"""Small presentation-only helpers shared by AquaLoad pages."""

from datetime import datetime
import math


_MISSING_DISPLAY_STRINGS = {"", "n/a", "na", "none", "null", "nan", "not provided"}


def is_missing_display_value(value) -> bool:
    """Return whether a value represents absent data in a read-only display."""
    if value is None or value.__class__.__name__ in {"NAType", "NaTType"}:
        return True
    if isinstance(value, str):
        return value.strip().casefold() in _MISSING_DISPLAY_STRINGS
    try:
        if math.isnan(value):
            return True
    except (TypeError, ValueError):
        pass
    return False


def display_optional(value, fallback: str = "-"):
    """Format missing optional data for display without changing source values."""
    if is_missing_display_value(value):
        return fallback
    return value.strip() if isinstance(value, str) else value


def friendly_datetime(value, fallback: str = "-") -> str:
    """Render database timestamps in a concise, local-friendly form."""
    if is_missing_display_value(value):
        return fallback
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return str(value)
    return parsed.strftime("%d %b %Y, %I:%M %p")
