"""Synchronize keyed widgets with their authoritative saved values.

Streamlit preserves a keyed widget value across reruns and ignores a later
``value=`` default.  That is useful while someone is editing, but it can leave
edit forms showing stale database values after a save or an external update.
These helpers reset a widget only when its source record changes; ordinary
reruns therefore keep the user's in-progress edit intact.
"""

from __future__ import annotations

from typing import Any, MutableMapping


def sync_widget_from_source(
    state: MutableMapping[str, Any],
    widget_key: str,
    source_value: Any,
    *,
    source_token: Any | None = None,
) -> Any:
    """Initialize/update ``widget_key`` when its saved source changes.

    ``source_token`` can include additional saved constraints (for example a
    reserved minimum) that should also invalidate the current widget value.
    The marker is stable and deterministic, so it does not create new widgets
    or discard an in-progress edit on every rerun.
    """
    marker_key = f"_aq_widget_source:{widget_key}"
    token = source_value if source_token is None else source_token
    if widget_key not in state or state.get(marker_key) != token:
        state[widget_key] = source_value
        state[marker_key] = token
    return state[widget_key]
