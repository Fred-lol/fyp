import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from components.form_drafts import clear_draft
from components.form_state import reset_widget_state
from components.widget_sync import sync_widget_from_source
from bootstrap import bootstrap_app
from components.cards import info_card
from components.navigation import require_staff, staff_sidebar
from components.theme import apply_theme, page_header
from components.tables import render_dataframe
from constants import BOX_STATUSES, BOX_TEMPLATE_LIMITS
from services.box_service import (
    add_inventory,
    create_box_template,
    delete_box_template,
    list_all_box_inventory,
    set_box_status,
    set_inventory,
    validate_box_template_values,
)


bootstrap_app()
st.set_page_config(page_title="Box Management | AquaLoad", page_icon="📦", layout="wide")
apply_theme()
script_context = get_script_run_ctx()
current_page_hash = script_context.page_script_hash if script_context else None
entered_box_profiles_page = (
    current_page_hash is not None
    and st.session_state.get("_draft_page") != current_page_hash
)
staff_sidebar()
require_staff()

if entered_box_profiles_page:
    # Capacity and its generated name start fresh each time staff enter this
    # page; other unfinished template fields remain available as drafts.
    st.session_state["new_box_capacity"] = None
    for key in list(st.session_state):
        if key.startswith("new_box_name_preview_"):
            st.session_state.pop(key, None)
    st.session_state["box_template_errors"] = {}
    clear_draft(r"new_box_capacity")

# Form callbacks run before widgets are recreated. Reset successful forms at
# the beginning of the rerun; invalid submissions deliberately retain inputs.
if st.session_state.pop("box_clear_add_inventory_form", False):
    st.session_state["add_box_quantity"] = 1
    st.session_state.pop("add_box_note", None)
if st.session_state.pop("box_clear_template_form", False):
    reset_widget_state(
        st.session_state,
        remove_prefixes=("new_box_name_preview_",),
        defaults={
            "new_box_capacity": None,
            "new_box_length": 0.0,
            "new_box_width": 0.0,
            "new_box_height": 0.0,
            "new_box_max_weight": 0.0,
            "new_box_opening_quantity": 0,
            "box_template_errors": {},
        },
    )

if st.session_state.get("box_inventory_modal_state_version") != 1:
    st.session_state.pop("box_inventory_editing_id", None)
    st.session_state.pop("box_inventory_deleting_id", None)
    st.session_state["box_inventory_modal_state_version"] = 1


def _show_feedback(message_key):
    """Render an action message within the section that triggered it."""
    if message := st.session_state.pop(message_key, None):
        getattr(st, message[0])(message[1])


def _add_boxes(box_id):
    quantity = st.session_state.get("add_box_quantity", 0)
    note = st.session_state.get("add_box_note", "")
    ok, message = add_inventory(box_id, quantity, st.session_state.user_id, note)
    st.session_state.box_inventory_add_message = ("success" if ok else "error", message)
    st.session_state.box_inventory_active_tab = "Add Boxes"
    if ok:
        clear_draft(r"add_box_(quantity|note)")
        st.session_state.box_clear_add_inventory_form = True


def _create_template():
    capacity = st.session_state.get("new_box_capacity")
    length = st.session_state.get("new_box_length", 0.0)
    width = st.session_state.get("new_box_width", 0.0)
    height = st.session_state.get("new_box_height", 0.0)
    max_weight = st.session_state.get("new_box_max_weight", 0.0)
    opening_quantity = st.session_state.get("new_box_opening_quantity", 0)
    normalized, errors = validate_box_template_values(
        capacity, length, width, height, max_weight, opening_quantity
    )
    if errors:
        st.session_state.box_template_errors = errors
        st.session_state.box_inventory_active_tab = "Manage Inventory"
        return

    capacity = normalized["capacity_litre"]
    name = f"{capacity}L Insulated Box"
    ok, message = create_box_template(
        name,
        capacity,
        normalized["length"],
        normalized["width"],
        normalized["height"],
        normalized["max_seafood_weight_kg"],
        normalized["opening_quantity"],
    )
    if ok:
        st.session_state.box_template_errors = {}
    elif "already exists for" in message.lower():
        st.session_state.box_template_errors = {"capacity": message}
    elif "template name" in message.lower() or "name '" in message.lower():
        st.session_state.box_template_errors = {"name": message}
    else:
        st.session_state.box_template_errors = {}
    st.session_state.box_inventory_manage_message = ("success" if ok else "error", message)
    st.session_state.box_inventory_active_tab = "Manage Inventory"
    if ok:
        clear_draft(r"new_box_.*")
        st.session_state.box_clear_template_form = True
        st.rerun(scope="app")


def _capacity_changed():
    """Remove stale capacity/name feedback while keeping all form values."""
    # Disabled Streamlit inputs retain their prior value across reruns when
    # their key stays fixed. Drop preview widget state before rendering the
    # newly generated name.
    for key in list(st.session_state):
        if key.startswith("new_box_name_preview_"):
            st.session_state.pop(key, None)
    _revalidate_template_fields("capacity", "name")
    feedback = st.session_state.get("box_inventory_manage_message")
    if feedback and feedback[0] == "error":
        st.session_state.pop("box_inventory_manage_message", None)


def _revalidate_template_fields(*fields):
    """Refresh submitted field errors without raising errors on a fresh form."""
    saved = st.session_state.get("box_template_errors")
    if not saved:
        return
    _, current = validate_box_template_values(
        st.session_state.get("new_box_capacity"),
        st.session_state.get("new_box_length", 0.0),
        st.session_state.get("new_box_width", 0.0),
        st.session_state.get("new_box_height", 0.0),
        st.session_state.get("new_box_max_weight", 0.0),
        st.session_state.get("new_box_opening_quantity", 0),
    )
    for field in fields:
        if field in saved:
            if field in current:
                saved[field] = current[field]
            else:
                saved.pop(field, None)
    st.session_state.box_template_errors = saved


def _template_field_feedback(field, helper):
    message = st.session_state.get("box_template_errors", {}).get(field)
    if message:
        st.error(message)
    else:
        st.caption(helper)


@st.fragment
def _render_template_creator():
    """Keep capacity-derived naming responsive without rerunning the inventory table."""
    st.subheader("Add Box Template", anchor=False)
    _show_feedback("box_inventory_manage_message")
    left, right = st.columns(2)
    with left:
        capacity = st.number_input(
            "Capacity (litres)", min_value=0, value=None, step=1,
            placeholder="Enter capacity",
            key="new_box_capacity", on_change=_capacity_changed,
        )
        _template_field_feedback("capacity", "Required. Enter a whole number from 25 to 350 litres.")
        capacity_is_valid = (
            capacity is not None
            and float(capacity).is_integer()
            and BOX_TEMPLATE_LIMITS["capacity_litre"][0]
            <= capacity
            <= BOX_TEMPLATE_LIMITS["capacity_litre"][1]
        )
        capacity_value = int(capacity) if capacity_is_valid else 0
        generated_name = f"{capacity_value}L Insulated Box" if capacity_is_valid else ""
        st.text_input(
            "Template name", value=generated_name,
            disabled=True, key=f"new_box_name_preview_{capacity_value}",
        )
        _template_field_feedback("name", "Generated automatically after a valid capacity is entered.")
        st.number_input("Opening quantity", min_value=0, value=0, step=1, key="new_box_opening_quantity",
                        on_change=_revalidate_template_fields, args=("opening_quantity",))
        _template_field_feedback("opening_quantity", "Use a non-negative whole number; enter 0 if none are available yet.")
    with right:
        size_columns = st.columns(3)
        with size_columns[0]:
            st.number_input("Length (cm)", min_value=0.0, value=0.0, step=0.1, key="new_box_length",
                            on_change=_revalidate_template_fields, args=("length",))
            _template_field_feedback("length", "Required. Enter 30–130 cm.")
        with size_columns[1]:
            st.number_input("Width (cm)", min_value=0.0, value=0.0, step=0.1, key="new_box_width",
                            on_change=_revalidate_template_fields, args=("width",))
            _template_field_feedback("width", "Required. Enter 20–90 cm.")
        with size_columns[2]:
            st.number_input("Height (cm)", min_value=0.0, value=0.0, step=0.1, key="new_box_height",
                            on_change=_revalidate_template_fields, args=("height",))
            _template_field_feedback("height", "Required. Enter 20–80 cm.")
        st.number_input("Maximum seafood weight (kg)", min_value=0.0, value=0.0, step=0.1, key="new_box_max_weight",
                        on_change=_revalidate_template_fields, args=("max_weight",))
        _template_field_feedback("max_weight", "Enter the verified load rating. Use 0 if it is unspecified.")
    st.button(
        "Create box template", type="primary", use_container_width=True,
        on_click=_create_template,
    )


def _open_edit(box_id):
    st.session_state.box_inventory_editing_id = box_id
    st.session_state.pop("box_inventory_deleting_id", None)


def _open_delete(box_id):
    st.session_state.box_inventory_deleting_id = box_id
    st.session_state.pop("box_inventory_editing_id", None)


def _edit_button_clicked(visible_boxes):
    click = st.session_state.get("box_inventory_edit_click")
    if click and click.row < len(visible_boxes):
        _open_edit(visible_boxes[click.row]["box_profile_id"])


def _delete_button_clicked(visible_boxes):
    click = st.session_state.get("box_inventory_delete_click")
    if click and click.row < len(visible_boxes):
        _open_delete(visible_boxes[click.row]["box_profile_id"])


def _save_inventory_update(box):
    box_id = box["box_profile_id"]
    quantity = st.session_state[f"edit_box_quantity_{box_id}"]
    status = st.session_state[f"edit_box_status_{box_id}"]
    note = st.session_state.get(f"edit_box_note_{box_id}", "")

    if quantity != int(box["inventory_quantity"] or 0):
        ok, message = set_inventory(box_id, quantity, st.session_state.user_id, note)
        if not ok:
            st.session_state.box_inventory_dialog_message = ("error", message)
            return
    if status != box["status"]:
        ok, message = set_box_status(box_id, status)
        if not ok:
            st.session_state.box_inventory_dialog_message = ("error", message)
            return

    clear_draft(rf"edit_box_(quantity|status|note)_{box_id}")
    st.session_state.box_inventory_manage_message = ("success", "Box inventory updated successfully.")
    st.session_state.box_inventory_active_tab = "Manage Inventory"
    st.session_state.pop("box_inventory_editing_id", None)
    st.session_state.pop("box_inventory_edit_click", None)
    st.rerun(scope="app")


def _confirm_delete(box_id):
    if not st.session_state.get(f"delete_box_confirm_{box_id}"):
        st.session_state.box_inventory_dialog_message = (
            "error", "Confirm that you want to permanently delete this box template."
        )
        return
    ok, message = delete_box_template(box_id)
    st.session_state.box_inventory_dialog_message = ("success" if ok else "error", message)
    if ok:
        st.session_state.box_inventory_manage_message = ("success", message)
        st.session_state.box_inventory_active_tab = "Manage Inventory"
        st.session_state.pop("box_inventory_dialog_message", None)
        st.session_state.pop("box_inventory_deleting_id", None)
        st.session_state.pop("box_inventory_delete_click", None)
        st.rerun(scope="app")


def _dismiss_edit_dialog():
    st.session_state.pop("box_inventory_editing_id", None)


def _dismiss_delete_dialog():
    st.session_state.pop("box_inventory_deleting_id", None)


@st.dialog("Update box inventory", on_dismiss=_dismiss_edit_dialog)
def _show_edit_dialog(box):
    box_id = box["box_profile_id"]
    quantity_key = f"edit_box_quantity_{box_id}"
    source_quantity = int(box["inventory_quantity"] or 0)
    reserved_quantity = int(box["reserved_quantity"] or 0)
    sync_widget_from_source(
        st.session_state,
        quantity_key,
        source_quantity,
        source_token=(source_quantity, reserved_quantity),
    )
    status_key = f"edit_box_status_{box_id}"
    sync_widget_from_source(st.session_state, status_key, box["status"])
    _show_feedback("box_inventory_dialog_message")
    st.caption(f"{box['box_name']} · {int(box['capacity_litre'])}L")
    st.text_input(
        "Box dimensions",
        value=f"{box['length']:g} × {box['width']:g} × {box['height']:g} cm",
        disabled=True,
    )
    st.text_input(
        "Maximum seafood weight",
        value=f"{box['max_seafood_weight_kg']:g} kg",
        disabled=True,
    )
    st.caption(f"Reserved by active orders: {int(box['reserved_quantity'])}")
    st.number_input(
        "Physical quantity",
        min_value=reserved_quantity,
        step=1,
        key=quantity_key,
    )
    st.selectbox(
        "Template status",
        BOX_STATUSES,
        key=status_key,
    )
    st.text_input("Update note (optional)", key=f"edit_box_note_{box_id}")
    st.button(
        "Save inventory update",
        type="primary",
        on_click=_save_inventory_update,
        args=(box,),
        use_container_width=True,
    )


@st.dialog("Delete box template", on_dismiss=_dismiss_delete_dialog)
def _show_delete_dialog(box):
    box_id = box["box_profile_id"]
    _show_feedback("box_inventory_dialog_message")
    st.warning(
        f"Delete {box['box_name']} permanently? Stock, active reservations, order history, and loading-plan references must be cleared first. Its inventory movement history will also be deleted."
    )
    st.checkbox(
        "I understand this action permanently deletes the box template.",
        key=f"delete_box_confirm_{box_id}",
    )
    st.button(
        "Permanently delete template",
        type="primary",
        on_click=_confirm_delete,
        args=(box_id,),
        use_container_width=True,
    )


page_header(
    "Insulated Fish Storage Box Management",
    "Manage reusable box templates and physical inventory for loading operations.",
    "Loading Resources",
)

boxes = list_all_box_inventory()
if not boxes:
    st.info("No box templates have been created yet. Add a template to begin managing box inventory.")

metric_columns = st.columns(3)
with metric_columns[0]:
    st.metric("Box Templates", len(boxes))
with metric_columns[1]:
    st.metric("Physical Boxes", sum(int(box["inventory_quantity"] or 0) for box in boxes))
with metric_columns[2]:
    st.metric("Currently Available", sum(int(box["available_quantity"] or 0) for box in boxes))

active_tab = st.session_state.pop("box_inventory_active_tab", "Manage Inventory")
manage_tab, add_tab = st.tabs(
    ["Manage Inventory", "Add Boxes"], default=active_tab, key="box_inventory_tabs"
)

with add_tab:
    st.subheader("Add Physical Boxes", anchor=False)
    _show_feedback("box_inventory_add_message")
    active_boxes = [box for box in boxes if box["status"] == "Active"]
    if not active_boxes:
        st.warning("There are no active box templates. Create or reactivate a template in Manage Inventory first.")
    else:
        box_map = {f"{int(box['capacity_litre'])}L · {box['box_name']}": box for box in active_boxes}
        selected_label = st.selectbox("Box template", list(box_map), key="add_box_template")
        selected = box_map[selected_label]
        a, b, c = st.columns(3)
        with a: info_card("Dimensions", f"{selected['length']:g} × {selected['width']:g} × {selected['height']:g} cm")
        with b: info_card("Maximum Weight", f"{selected['max_seafood_weight_kg']:g} kg")
        with c: info_card("Current Quantity", int(selected["inventory_quantity"] or 0))
        with st.form("add_box_inventory_form", clear_on_submit=False, enter_to_submit=False):
            st.number_input("Quantity to add", min_value=1, value=1, step=1, key="add_box_quantity")
            st.text_input("Note (optional)", placeholder="Example: New box delivery", key="add_box_note")
            st.form_submit_button(
                "Add boxes",
                type="primary",
                use_container_width=True,
                on_click=_add_boxes,
                args=(selected["box_profile_id"],),
            )

with manage_tab:
    _render_template_creator()

    st.subheader("Manage Boxes", anchor=False)
    st.caption("Update box quantity or status. Permanently delete templates with no stock, reservations, orders, or loading plans.")
    table_rows = [{
        "size": f"{int(box['capacity_litre'])}L",
        "box_name": box["box_name"],
        "dimensions": f"{box['length']:g} × {box['width']:g} × {box['height']:g} cm",
        "quantity": int(box["inventory_quantity"] or 0),
        "reserved": int(box["reserved_quantity"]),
        "available": int(box["available_quantity"]),
        "status": box["status"],
        "update": ":material/edit:",
        "delete": ":material/delete:",
    } for box in boxes]
    if table_rows:
        render_dataframe(
            pd.DataFrame(table_rows),
            use_container_width=True,
            hide_index=True,
            column_config={
                "update": st.column_config.ButtonColumn(
                    "Update", width="small", type="tertiary", help="Update quantity or status",
                    on_click=_edit_button_clicked, args=(boxes,), key="box_inventory_edit_click",
                ),
                "delete": st.column_config.ButtonColumn(
                    "Delete", width="small", type="tertiary", help="Delete this box template",
                    on_click=_delete_button_clicked, args=(boxes,), key="box_inventory_delete_click",
                ),
            },
            column_order=[
                "size", "box_name", "dimensions", "quantity", "reserved", "available", "status", "update", "delete"
            ],
            key="box_inventory_table",
        )
    else:
        st.caption("No templates are available yet.")

    by_id = {box["box_profile_id"]: box for box in boxes}
    editing_id = st.session_state.get("box_inventory_editing_id")
    if editing_id in by_id:
        _show_edit_dialog(by_id[editing_id])
    deleting_id = st.session_state.get("box_inventory_deleting_id")
    if deleting_id in by_id:
        _show_delete_dialog(by_id[deleting_id])
