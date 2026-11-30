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
from services.collection_point_management import point_counts, search_points, save_point, set_point_status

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
    if message := st.session_state.pop("collection_point_feedback", None):
        getattr(st, message[0])(message[1])


def _save(values, point_id):
    with st.spinner("Saving collection point..."):
        ok, errors = save_point(values, point_id)
    if ok:
        clear_draft(rf"point_(name|address|city|state|postcode|latitude|longitude)_{point_id if point_id is not None else 'new'}")
        _refresh()
        st.session_state.collection_point_feedback = ("success", "Collection point saved successfully.")
        st.rerun()
    for field, message in errors.items():
        st.error(f"{field.replace('_', ' ').capitalize()}: {message}")


@st.dialog("Collection point")
def point_form(point=None):
    point = point or {}
    form_id = point.get("collection_point_id", "new")
    with st.form(f"collection_point_form_{form_id}", clear_on_submit=False, enter_to_submit=False):
        name = st.text_input("Name", value=point.get("point_name") or "", max_chars=120, key=f"point_name_{form_id}")
        address = st.text_input("Full address", value=point.get("address") or "", max_chars=255, key=f"point_address_{form_id}")
        city, state, postcode = st.columns([2, 2, 1])
        with city:
            city_value = st.text_input("City", value=point.get("city") or "", max_chars=80, key=f"point_city_{form_id}")
        with state:
            state_value = st.selectbox("State", [""] + MALAYSIA_STATES,
                index=([""] + MALAYSIA_STATES).index(point.get("state") or "") if point.get("state") in MALAYSIA_STATES else 0,
                key=f"point_state_{form_id}")
        with postcode:
            postcode_value = st.text_input("Postcode", value=point.get("postcode") or "", max_chars=5, key=f"point_postcode_{form_id}")
        lat_col, lon_col = st.columns(2)
        with lat_col:
            latitude = st.text_input("Latitude (optional)", value="" if point.get("latitude") is None else str(point["latitude"]), key=f"point_latitude_{form_id}")
        with lon_col:
            longitude = st.text_input("Longitude (optional)", value="" if point.get("longitude") is None else str(point["longitude"]), key=f"point_longitude_{form_id}")
        submitted = st.form_submit_button("Save collection point", type="primary", use_container_width=True)
    if submitted:
        _save(dict(point_name=name,address=address,city=city_value,state=state_value,
                   postcode=postcode_value,latitude=latitude,longitude=longitude), point.get("collection_point_id"))


page_header("Collection Points", "Manage the locations customers can select for collection.", "Loading Resources")
_notice()
if st.button("Add Collection Point", type="primary", icon=":material/add:"):
    point_form()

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
                    point_form(point)
                target = "Unavailable" if point["status"] == "Available" else "Available"
                if st.button("Deactivate" if target == "Unavailable" else "Activate",
                             key=f"toggle_point_{point['collection_point_id']}", use_container_width=True):
                    with st.spinner("Updating collection point..."):
                        ok, message = set_point_status(point["collection_point_id"], target)
                    st.session_state.collection_point_feedback = ("success" if ok else "error", message)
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
