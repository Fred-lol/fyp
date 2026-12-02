import sys
from pathlib import Path

import pandas as pd
import streamlit as st

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from bootstrap import bootstrap_app
from components.cards import info_card
from components.theme import apply_theme, page_header
from components.tables import render_dataframe, render_data_editor
from components.navigation import staff_sidebar, require_staff
from optimization.optimizer import OPTIMIZER_VERSION
from services.collection_point_service import list_lorry_delivery_collection_points
from services.lorry_service import is_valid_lorry_configuration, list_lorries
from services.order_service import eligible_orders_for_optimization
from services.optimization_service import (
    preview_optimization,
    improved_preview,
    save_optimization,
    get_requirements_for_orders,
    preflight_lorry_boxes,
    assess_lorry_fit,
)


bootstrap_app()
st.set_page_config(page_title="Space Optimization | AquaLoad", page_icon="⚙️", layout="wide")
apply_theme(); staff_sidebar(); require_staff()
page_header(
    "3D Space Optimization",
    "Generate a valid compact arrangement for Ready for Loading orders going to the same collection point.",
    "Core Optimization",
)

eligible_orders = eligible_orders_for_optimization()
counts = {}
for order in eligible_orders:
    point_id = order.get("collection_point_id")
    if point_id is not None:
        counts[int(point_id)] = counts.get(int(point_id), 0) + 1
points = [p for p in list_lorry_delivery_collection_points("Available") if int(p["collection_point_id"]) in counts]

st.markdown("## Step 1 — Select Collection Point")
if not points:
    st.info("No collection points currently have orders ready for loading.")
    st.stop()
point_map = {p["point_name"]: p for p in points}
point_labels = list(point_map)
selection_key = "optimization_collection_point"
previous = st.session_state.get(selection_key)
if previous not in point_labels:
    if previous is not None:
        st.session_state.pop(selection_key, None)
        st.info("The selected collection point no longer has eligible orders. Choose an available location.")
    st.session_state[selection_key] = point_labels[0]
point_label = st.selectbox("Collection Point", point_labels, key=selection_key)
point = point_map[point_label]

st.divider()
st.markdown("## Step 2 — Select Eligible Orders")
orders = [order for order in eligible_orders
          if order.get("collection_point_id") is not None
          and int(order["collection_point_id"]) == int(point["collection_point_id"])]
if not orders:
    st.info("No eligible orders are assigned to this collection point.")
    st.stop()

order_rows = [{
    "Select": True,
    "Order": f"#{o['order_id']}",
    "Customer": o["customer_name"],
    "Status": o["status"],
    "Required Boxes": int(o["required_boxes"]),
    "Estimated Weight": f"{float(o['estimated_weight']):g} kg",
} for o in orders]
selected_rows = render_data_editor(
    pd.DataFrame(order_rows),
    use_container_width=True,
    hide_index=True,
    key="optimization_order_selection_" + str(point["collection_point_id"]) + "_" + "_".join(str(o["order_id"]) for o in orders),
    column_config={
        "Select": st.column_config.CheckboxColumn("Select", help="Include this order in the loading plan."),
    },
    disabled=["Order", "Customer", "Status", "Required Boxes", "Estimated Weight"],
)
selected_orders = [
    orders[index]["order_id"]
    for index, row in selected_rows.iterrows()
    if bool(row["Select"])
]

# Weight is checked before the optimizer is run. This gives Staff an immediate
# explanation and a practical alternative instead of producing a failed plan.
requirements = get_requirements_for_orders(selected_orders)
selected_weight = sum(float(row["loaded_weight_per_box"] or 0) * int(row["quantity"]) for row in requirements)
selected_box_count = sum(int(row["quantity"]) for row in requirements)
weight_card, boxes_card = st.columns(2)
weight_card.metric("Selected Order Weight", f"{selected_weight:,.1f} kg")
boxes_card.metric("Required Boxes", selected_box_count)

st.divider()
st.markdown("## Step 3 — Select Lorry")
lorries = sorted(
    (item for item in list_lorries("Available") if is_valid_lorry_configuration(item)),
    key=lambda item: (float(item["max_weight"]), item["plate_number"]),
)
if not lorries:
    st.error("No available lorry has valid cargo dimensions for optimization.")
    st.stop()
lorry_map = {
    f"{item['plate_number']} · {item['internal_length']:g}×{item['internal_width']:g}×{item['internal_height']:g} cm · {item['max_weight']:g} kg": item
    for item in lorries
}

# Reuse a verified geometry result during ordinary widget reruns. The key
# includes current box and lorry measurements, so changed requirements cannot
# inherit a stale suitability verdict.
fit_cache = st.session_state.setdefault("optimization_fit_cache", {})
requirements_key = tuple(sorted(
    (int(row["order_id"]), int(row["box_profile_id"]), int(row["quantity"]),
     float(row["length"]), float(row["width"]), float(row["height"]),
     float(row["loaded_weight_per_box"])) for row in requirements
))


def fit_for(item):
    key = fit_cache_key(item)
    if key not in fit_cache:
        if len(fit_cache) >= 24:
            fit_cache.clear()
        fit_cache[key] = assess_lorry_fit(item, requirements)
    return fit_cache[key]


def fit_cache_key(item):
    return (
        OPTIMIZER_VERSION,
        int(item["lorry_id"]), float(item["internal_length"]),
        float(item["internal_width"]), float(item["internal_height"]),
        float(item["max_weight"]), requirements_key,
    )


preflight_candidates = [item for item in lorries if requirements and preflight_lorry_boxes(item, requirements) is None]
recommended_lorry = next((item for item in preflight_candidates if fit_for(item)[0] == "suitable"), None)
initial_recommended = next(
    (item for item in lorries if recommended_lorry and item["lorry_id"] == recommended_lorry["lorry_id"]), None,
)
initial_label = next(
    (label for label, item in lorry_map.items() if initial_recommended and item["lorry_id"] == initial_recommended["lorry_id"]), None,
)
if st.session_state.get("optimization_lorry_select") not in lorry_map:
    st.session_state["optimization_lorry_select"] = initial_label or next(iter(lorry_map))
lorry_label = st.selectbox("Available Lorry", list(lorry_map), key="optimization_lorry_select")
lorry = lorry_map[lorry_label]
current_signature = (
    int(point["collection_point_id"]),
    tuple(sorted(int(order_id) for order_id in selected_orders)),
    int(lorry["lorry_id"]),
    float(lorry["internal_length"]),
    float(lorry["internal_width"]),
    float(lorry["internal_height"]),
    float(lorry["max_weight"]),
    requirements_key,
)
regenerate_feedback = st.session_state.get("optimization_regenerate_feedback")
if regenerate_feedback and regenerate_feedback.get("signature") != current_signature:
    st.session_state.pop("optimization_regenerate_feedback", None)
a, b, c, d = st.columns(4)
with a: info_card("Plate Number", lorry["plate_number"])
with b: info_card("Internal Size", f"{lorry['internal_length']:g} × {lorry['internal_width']:g} × {lorry['internal_height']:g} cm")
with c: info_card("Maximum Weight", f"{lorry['max_weight']:,.0f} kg")
with d: info_card("Status", lorry["status"])
lorry_capacity = float(lorry["max_weight"])
lorry_issue = preflight_lorry_boxes(lorry, requirements) if requirements else "Selected orders have no valid box requirements."
fit_status, fit_message = fit_for(lorry) if not lorry_issue else ("unsuitable", lorry_issue)
lorry_overloaded = bool(selected_orders and lorry_issue)

capacity_a, capacity_b, capacity_c, capacity_d = st.columns(4)
capacity_a.metric("Selected Order Weight", f"{selected_weight:,.0f} kg")
capacity_b.metric("Selected Lorry", lorry["plate_number"])
capacity_c.metric("Lorry Maximum", f"{lorry_capacity:,.0f} kg")
capacity_d.metric("Remaining Capacity", f"{max(lorry_capacity - selected_weight, 0):,.0f} kg")

if lorry_overloaded:
    st.error(f"{lorry['plate_number']} cannot be used: {lorry_issue}")

st.divider()
st.markdown("### Box Requirements")
if requirements:
    totals_by_order = {}
    for r in requirements:
        oid = int(r["order_id"])
        totals_by_order[oid] = totals_by_order.get(oid, 0) + int(r["quantity"])

    order_box_counter = {}
    box_rows = []
    global_box_no = 0
    for r in requirements:
        oid = int(r["order_id"])
        for _ in range(int(r["quantity"])):
            global_box_no += 1
            order_box_counter[oid] = order_box_counter.get(oid, 0) + 1
            per_order_no = order_box_counter[oid]
            box_label = f"O{oid}-B{per_order_no:02d}"
            box_rows.append({
                "Box No.": global_box_no,
                "Box Label": box_label,
                "Order": f"#{oid}",
                "Box Size": f"{int(r['capacity_litre'])}L",
                "Dimensions": f"{r['length']:g} × {r['width']:g} × {r['height']:g} cm",
                "Approx. Load": f"{float(r['loaded_weight_per_box']):.1f} kg",
                "Remark": f"Customer: {r['customer_name']} · Box {per_order_no} of {totals_by_order[oid]}",
            })

    st.info(
        "Each physical box receives a unique AquaLoad Box Label. Mark or print this label on the box during packing. "
        "The same label and customer name are shown again in the 3D Loading Visualization and Loading Sequence."
    )
    req_df = pd.DataFrame(box_rows)
    render_dataframe(req_df, use_container_width=True, hide_index=True)

    st.download_button(
        "Download Box Labels CSV",
        req_df.to_csv(index=False).encode("utf-8"),
        file_name=f"aquaload_box_labels_{point['city'].lower().replace(' ', '_')}.csv",
        mime="text/csv",
        use_container_width=True,
    )
else:
    st.info("Select at least one order to review its box requirements.")

st.divider()
st.markdown("## Step 4 — Generate Optimized Loading Plan")

if st.button(
    "Generate Optimized Plan",
    type="primary",
    use_container_width=True,
    disabled=not selected_orders or lorry_overloaded,
):
    st.session_state.pop("optimization_regenerate_feedback", None)
    with st.spinner("Generating optimized loading plan..."):
        result = preview_optimization(lorry["lorry_id"], selected_orders)
        result["ui_signature"] = current_signature
    st.session_state.optimization_preview = result
    st.session_state.optimization_regen_attempts = 0

result = st.session_state.get("optimization_preview")
if result and (result.get("ui_signature") != current_signature or
               (result.get("success") and
                result.get("metrics", {}).get("optimizer_version") != OPTIMIZER_VERSION)):
    # The selected orders can stay the same while box dimensions, quantities,
    # lorry geometry or destination change. Do not display or forward old
    # coordinates under those circumstances.
    st.session_state.pop("optimization_preview", None)
    st.session_state.pop("loading_plan_preview", None)
    st.session_state.pop("optimization_regenerate_feedback", None)
    st.info("Loading inputs changed. Generate a fresh plan before previewing it.")
    result = None

has_current_preview = bool(result and result.get("ui_signature") == current_signature)
if has_current_preview and result.get("success"):
    # Full independent validation supersedes a short advisory fit check. Cache
    # this exact lorry/input pair so normal reruns do not repeat the search.
    fit_cache[fit_cache_key(lorry)] = (
        "suitable", "A complete arrangement passed independent physical validation.",
    )
    fit_status = "suitable"
    fit_message = "A complete arrangement passed independent physical validation."
    st.success(f"Lorry {lorry['plate_number']} passed full loading-plan validation.")
elif selected_orders and fit_status == "unverified" and not has_current_preview:
    st.info(
        "Weight capacity is sufficient. Generate a full loading plan to verify space and stacking suitability."
    )
elif selected_orders and recommended_lorry and not has_current_preview:
    st.success(
        f"Recommended lorry: {recommended_lorry['plate_number']} "
        f"({float(recommended_lorry['max_weight']):,.0f} kg capacity). "
        "It is the smallest available lorry with a verified physical arrangement."
    )

regenerate_feedback = st.session_state.get("optimization_regenerate_feedback")
if (regenerate_feedback and has_current_preview and result.get("success")
        and regenerate_feedback.get("signature") == current_signature):
    message = f"**{regenerate_feedback['title']}**\n\n{regenerate_feedback['body']}"
    if regenerate_feedback["level"] == "success":
        st.success(message)
    elif regenerate_feedback["level"] == "error":
        st.error(message)
    else:
        st.info(message)

if result and result.get("ui_signature") == current_signature:
    st.divider()
    st.markdown("## Optimization Result")
    if not result.get("success"):
        st.error(result.get("message", "No valid arrangement could be generated."))
    else:
        m = result["metrics"]
        st.success("Valid loading arrangement generated.")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Total Boxes", m["total_boxes"])
        c2.metric("Weight Utilization", f"{m['weight_utilization']:.1f}%")
        c3.metric("Loaded Weight", f"{m['total_weight']:,.1f} kg")
        c4.metric("Remaining Weight", f"{m['remaining_weight_capacity']:,.1f} kg")

        space_a, space_b, space_c = st.columns(3)
        space_a.metric("Box Volume Used", f"{m['space_utilization']:.1f}%")
        space_b.metric("Usable Lorry Space", f"{m['lorry_volume'] / 1_000_000:,.2f} m³")
        space_c.metric("Remaining Space", f"{m['remaining_volume'] / 1_000_000:,.2f} m³")

        preview = pd.DataFrame([{
            "Sequence": p["sequence_number"],
            "Box Label": p.get("box_label", f"O{p['order_id']}-B{p['box_instance']:02d}"),
            "Order": f"#{p['order_id']}",
            "Customer": p.get("customer_name", "Customer"),
            "Box": p["box_name"],
            "Placed Size": f"{p['placed_length']:g} × {p['placed_width']:g} × {p['placed_height']:g} cm",
            "Loaded Weight": f"{p['loaded_weight']:.1f} kg",
        } for p in result["placements"]])
        render_dataframe(preview, use_container_width=True, hide_index=True)

        b1, b2 = st.columns(2)
        with b1:
            if st.button("Regenerate", use_container_width=True):
                attempt = st.session_state.get("optimization_regen_attempts", 0) + 1
                st.session_state.optimization_regen_attempts = attempt
                with st.spinner("Regenerating plan..."):
                    regenerated = preview_optimization(lorry["lorry_id"], selected_orders,
                                                       search_variant=attempt)
                    regenerated["ui_signature"] = current_signature
                if improved_preview(result, regenerated):
                    st.session_state.optimization_preview = regenerated
                    fit_cache[fit_cache_key(lorry)] = (
                        "suitable", "A complete arrangement passed independent physical validation.",
                    )
                    feedback = {
                        "level": "success",
                        "title": "Improved loading arrangement found.",
                        "body": "A more compact loading arrangement has been generated. The box placements and loading sequence have been updated accordingly.",
                        "signature": current_signature,
                    }
                elif not regenerated.get("success"):
                    feedback = {
                        "level": "error",
                        "title": "Regeneration could not be completed.",
                        "body": regenerated.get("message", "The current valid arrangement has been retained."),
                        "signature": current_signature,
                    }
                else:
                    feedback = {
                        "level": "info",
                        "title": "Best arrangement found.",
                        "body": "No better valid arrangement was found within the search limit. The current loading plan has been retained.",
                        "signature": current_signature,
                    }
                st.session_state["optimization_regenerate_feedback"] = feedback
                st.rerun()
        with b2:
            if st.button("Preview 3D Loading Plan", icon=":material/view_in_ar:", type="primary", use_container_width=True):
                # Opening the preview must not reserve inventory or mark orders
                # as loaded. The administrator approves that only after review.
                st.session_state.loading_plan_preview = result
                st.switch_page("pages/loading_visualization.py")
