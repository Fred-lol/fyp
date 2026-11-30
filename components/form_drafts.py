"""Encrypted browser drafts, released only to an authenticated account.

Only explicit non-credential widget keys are allowed. Draft values are untrusted
input and still go through each page's normal server validation on submission.
"""
import hashlib
import hmac
import math
import re
from pathlib import Path
from uuid import uuid4

import streamlit as st
import streamlit.components.v2 as components
from streamlit.runtime.scriptrunner import get_script_run_ctx

RULES = [
    (r"new_lorry_(plate|status)$", "text"),
    (r"new_lorry_(length|width|height|max_weight)$", "float"),
    (r"edit_lorry_status_\d+$", "text"),
    (r"new_box_name$|add_box_note$|add_box_template$|edit_box_(status|note)_\d+$", "text"),
    (r"new_box_(capacity|opening_quantity)$|add_box_quantity$|edit_box_quantity_\d+$|manual_box_\d+_\d+$", "int"),
    (r"new_box_(length|width|height|max_weight)$", "float"),
    (r"point_(name|address|city|state|postcode|latitude|longitude)_(new|\d+)$", "text"),
    (r"new_seafood_(name|category|status|description)$|edit_seafood_(name|category|status|description|stock_note)_\d+$", "text"),
    (r"new_seafood_(price|stock)$|edit_seafood_(price|stock)_\d+$", "float"),
    (r"profile_(name|phone|address|state|city|postcode)_\d+$|manage_status_\d+$", "text"),
    (r"order_note_\d+$|order_next_status_\d+$", "text"),
]
BRIDGE = components.component("aquaload_private_drafts", js=Path(__file__).with_name("form_drafts.js").read_text(encoding="utf-8"))


def clean_values(values):
    result = {}
    for key, value in (values.items() if isinstance(values, dict) else []):
        kind = next((kind for pattern, kind in RULES if re.fullmatch(pattern, key)), None)
        if kind is None:
            continue
        try:
            if kind == "text" and isinstance(value, str):
                result[key] = value[:2000]
            elif kind in ("int", "float") and not isinstance(value, bool):
                number = float(value)
                if math.isfinite(number) and abs(number) < 1e9:
                    result[key] = int(number) if kind == "int" else number
        except (ValueError, TypeError, OverflowError):
            continue
    return result


def clear_draft(*patterns):
    """Call only after a confirmed save or explicit cancellation/reset."""
    pending = st.session_state.setdefault("_draft_clears", {})
    pending[uuid4().hex] = list(patterns)
    st.session_state.setdefault("_draft_reset_patterns", []).extend(patterns)
    # Do not alter instantiated widgets; their existing success/reset path does that.
    for key in list(st.session_state.get("_draft_shadow", {})):
        if any(re.fullmatch(pattern, key) for pattern in patterns):
            st.session_state["_draft_shadow"].pop(key, None)


def restore_drafts():
    if not st.session_state.get("logged_in") or not st.session_state.get("user_id"):
        return
    ctx = get_script_run_ctx()
    page = ctx.page_script_hash
    from database.db import DATABASE_URL
    user_id = str(st.session_state.user_id)
    # The database secret never leaves Python. The derived key cannot be used
    # for authentication, database access, or another customer's drafts.
    key = hmac.new(str(DATABASE_URL).encode(), ("aquaload-draft-v1:" + user_id).encode(), hashlib.sha256).hexdigest()
    owner = hashlib.sha256(key.encode()).hexdigest()[:24]
    if st.session_state.get("_draft_owner") != owner:
        for field in clean_values(dict(st.session_state)):
            st.session_state.pop(field, None)
        st.session_state._draft_owner = owner
        st.session_state._draft_page = None
        st.session_state._draft_shadow = {}
        st.session_state._draft_clears = {}
    for pattern in st.session_state.pop("_draft_reset_patterns", []):
        for field in clean_values(dict(st.session_state)):
            if re.fullmatch(pattern, field):
                st.session_state.pop(field, None)
    if st.session_state.get("_draft_page") != page:
        st.session_state._draft_page = page
        st.session_state._draft_mount = uuid4().hex
        st.session_state._draft_hydrated = False
    shadow = st.session_state.setdefault("_draft_shadow", {})
    current = clean_values(dict(st.session_state))
    changed = {k: v for k, v in current.items() if shadow.get(k) != v}
    result = BRIDGE(data={"owner": owner, "secret": key, "rules": RULES,
        "mount": st.session_state._draft_mount, "changes": changed,
        "clears": st.session_state.get("_draft_clears", {})},
        key="aq_draft_bridge_" + page, on_restored_change=lambda: None)
    if not st.session_state._draft_hydrated:
        restored = result.restored
        if not isinstance(restored, dict) or restored.get("mount") != st.session_state._draft_mount:
            st.stop()
        saved = clean_values(restored.get("values", {}))
        for field, value in saved.items():
            st.session_state[field] = value
        shadow.update(saved)
        st.session_state._draft_hydrated = True
    else:
        # Keep a non-widget shadow when Streamlit removes off-page widgets.
        for field, value in shadow.items():
            if field not in st.session_state:
                st.session_state[field] = value
        shadow.update(current)

