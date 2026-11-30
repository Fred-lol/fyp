"""Staff collection point directory. Existing order references are never deleted."""
import sys
from pathlib import Path

import streamlit as st

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from components.form_drafts import clear_draft
from bootstrap import bootstrap_app
from components.cards import metric_card
from components.navigation import require_staff, staff_sidebar
from components.theme import apply_theme, page_header
from constants import MALAYSIA_STATES
from services.collection_point_address import validate_collection_address, geocode_collection_address
from services.collection_point_management import point_counts, search_points, save_point, set_point_status
from services.location_service import cities_for_state, postcodes_for_city

bootstrap_app()
st.set_page_config(page_title="Collection Points | AquaLoad", layout="wide")
apply_theme()
staff_sidebar()
require_staff()


@st.cache_data(ttl=30, show_spinner=False)
def _counts():
    return point_counts()


@st.cache_data(ttl=30, show_spinner=False)
def _search(search, status, page):
    return search_points(search, status, page)


def _refresh():
    _counts.clear()
    _search.clear()


def _notice():
    for kind, text in st.session_state.pop("collection_point_feedback", []):
        getattr(st, kind)(text)


def _save(values, point):
    errors = validate_collection_address(values)
    if errors:
        st.session_state.point_form_errors = errors
        st.rerun()
    point_id = point.get("collection_point_id")
    address_fields = ("point_name", "address", "city", "state", "postcode")
    unchanged = point_id is not None and all(
        str(values[key]).strip() == str(point.get(key) or "").strip() for key in address_fields
    )
    warning = None
    if unchanged:
        values["latitude"], values["longitude"] = point.get("latitude"), point.get("longitude")
    else:
        with st.spinner("Checking map location..."):
            coordinates, warning = geocode_collection_address(*(str(values[key]).strip() for key in address_fields))
        values["latitude"], values["longitude"] = coordinates if coordinates else (None, None)
    with st.spinner("Saving collection point..."):
        ok, errors = save_point(values, point_id)
    if ok:
        clear_draft(rf"point_(name|address|city|state|postcode)_{point_id if point_id is not None else 'new'}")
        _refresh()
        st.session_state.collection_point_feedback = [("success", "Collection point saved successfully.")]
        if warning:
            st.session_state.collection_point_feedback.append(("warning", warning))
        st.session_state.pop("point_form_open", None)
        st.session_state.pop("point_form_initialized", None)
        st.session_state.pop("point_form_errors", None)
        st.rerun()
    st.session_state.point_form_errors = errors
    st.rerun()


def _dismiss_point_form():
    st.session_state.pop("point_form_open", None)
    st.session_state.pop("point_form_initialized", None)
    st.session_state.pop("point_form_errors", None)


def _point_state_changed(form_id):
    st.session_state[f"point_city_{form_id}"] = ""
    st.session_state[f"point_postcode_{form_id}"] = ""
    st.session_state.pop("point_form_errors", None)


def _point_city_changed(form_id):
    state = st.session_state.get(f"point_state_{form_id}", "")
    city = st.session_state.get(f"point_city_{form_id}", "")
    postcodes = postcodes_for_city(state, city)
    st.session_state[f"point_postcode_{form_id}"] = postcodes[0] if len(postcodes) == 1 else ""
    st.session_state.pop("point_form_errors", None)


def _field_error(errors, field):
    if field in errors:
        st.error(errors[field])


@st.dialog("Collection point", on_dismiss=_dismiss_point_form)
def point_form(point=None):
    point = point or {}
    form_id = point.get("collection_point_id", "new")
    if st.session_state.get("point_form_initialized") != form_id:
        for field in ("name", "address", "state", "city", "postcode"):
            source = "point_name" if field == "name" else field
            st.session_state[f"point_{field}_{form_id}"] = str(point.get(source) or "")
        st.session_state.point_form_initialized = form_id
        st.session_state.pop("point_form_errors", None)
    errors = st.session_state.get("point_form_errors", {})
    name = st.text_input("Collection Point Name", max_chars=120, key=f"point_name_{form_id}")
    _field_error(errors, "point_name")
    address = st.text_input("Full Address", max_chars=255, key=f"point_address_{form_id}")
    _field_error(errors, "address")
    state_value = st.selectbox(
        "State", [""] + MALAYSIA_STATES, key=f"point_state_{form_id}",
        format_func=lambda value: value or "Select state", on_change=_point_state_changed, args=(form_id,),
    )
    _field_error(errors, "state")
    city_options = cities_for_state(state_value) if state_value else []
    city_key = f"point_city_{form_id}"
    if st.session_state.get(city_key) not in city_options:
        st.session_state[city_key] = ""
    city_value = st.selectbox(
        "City", [""] + city_options, key=city_key, disabled=not city_options,
        format_func=lambda value: value or "Select city", on_change=_point_city_changed, args=(form_id,),
    )
    _field_error(errors, "city")
    postcode_options = postcodes_for_city(state_value, city_value) if city_value else []
    postcode_key = f"point_postcode_{form_id}"
    if st.session_state.get(postcode_key) not in postcode_options:
        st.session_state[postcode_key] = postcode_options[0] if len(postcode_options) == 1 else ""
    postcode_value = st.selectbox(
        "Postcode", [""] + postcode_options, key=postcode_key, disabled=not postcode_options,
        format_func=lambda value: value or "Select postcode",
    )
    _field_error(errors, "postcode")
    _field_error(errors, "general")
    if st.button("Save collection point", type="primary", use_container_width=True, key=f"save_point_{form_id}"):
        _save(dict(point_name=name, address=address, city=city_value, state=state_value,
                   postcode=postcode_value), point)


page_header("Collection Points", "Manage the locations customers can select for collection.", "Loading Resources")
_notice()
if st.button("Add Collection Point", type="primary", icon=":material/add:"):
    st.session_state.point_form_open = {}

try:
    counts = _counts()
except Exception:
    st.error("Collection points could not be loaded. Please try again.")
    st.stop()
cards = st.columns(3)
for column, label, value in zip(cards, ("Total Points", "Active", "Inactive"),
                                (counts["total"], counts["active"], counts["inactive"])):
    with column:
        metric_card(label, value)

search_col, status_col = st.columns([3, 1])
with search_col:
    search = st.text_input("Search collection points", placeholder="Name, city, state or postcode", key="point_search")
with status_col:
    status = st.selectbox("Status", ["All", "Available", "Unavailable"], key="point_status_filter")
page = st.session_state.get("point_page", 1)
try:
    rows = _search(search.strip(), status, page)
except Exception:
    st.error("Collection points could not be loaded. Please try again.")
    st.stop()
if not rows and page > 1:
    st.session_state.point_page = 1
    st.rerun()
if not rows:
    st.info("No collection points match your search.")
else:
    for point in rows:
        with st.container(border=True):
            main, actions = st.columns([4, 1])
            with main:
                st.markdown(f"**{point['point_name']}** · {point['status']}")
                st.caption(f"{point['address'] or ''}, {point['city']}, {point['state']} {point['postcode'] or ''}")
            with actions:
                if st.button("Edit", key=f"edit_point_{point['collection_point_id']}", use_container_width=True):
                    st.session_state.point_form_open = point
                target = "Unavailable" if point["status"] == "Available" else "Available"
                if st.button("Deactivate" if target == "Unavailable" else "Activate",
                             key=f"toggle_point_{point['collection_point_id']}", use_container_width=True):
                    with st.spinner("Updating collection point..."):
                        ok, message = set_point_status(point["collection_point_id"], target)
                    st.session_state.collection_point_feedback = [("success" if ok else "error", message)]
                    if ok:
                        _refresh()
                    st.rerun()
    total = rows[0]["total_count"]
    st.caption(f"Showing {(page-1)*20+1}–{min(page*20,total)} of {total}")
    previous, next_page = st.columns(2)
    with previous:
        if st.button("Previous", disabled=page<=1):
            st.session_state.point_page = page-1
            st.rerun()
    with next_page:
        if st.button("Next", disabled=page*20>=total):
            st.session_state.point_page = page+1
            st.rerun()

if "point_form_open" in st.session_state:
    point_form(st.session_state.point_form_open)
