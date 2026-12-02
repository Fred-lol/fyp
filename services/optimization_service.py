from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

from psycopg.errors import DeadlockDetected

from database.db import db_session
from services.lorry_service import get_lorry
from optimization.optimizer import OPTIMIZER_VERSION, generate_plan
from optimization.validation import validate_plan
from optimization.constraints import loading_sequence_key
from optimization.constraints import orientations
from math import isfinite


def preflight_lorry_boxes(lorry, boxes):
    """Fast necessary physical checks before the bounded packing search.

    Passing these checks does not prove that a non-overlapping arrangement
    exists; the optimizer and independent validator make that decision.
    """
    try:
        cargo = [float(lorry[key]) for key in ("internal_length", "internal_width", "internal_height")]
        payload = float(lorry["max_weight"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return "The selected lorry has invalid cargo dimensions or payload capacity."
    if any(not isfinite(value) or value <= 0 for value in (*cargo, payload)):
        return "The selected lorry has invalid cargo dimensions or payload capacity."
    used_volume = used_weight = 0.0
    for box in boxes:
        try:
            dimensions = [float(box[key]) for key in ("length", "width", "height")]
            quantity = int(box.get("quantity", 1))
            weight = float(box.get("loaded_weight_per_box", box.get("loaded_weight")))
        except (KeyError, TypeError, ValueError, OverflowError):
            return "A selected box has invalid dimensions, quantity or loaded weight."
        if quantity <= 0 or any(not isfinite(value) or value <= 0 for value in dimensions) or not isfinite(weight) or weight < 0:
            return "A selected box has invalid dimensions, quantity or loaded weight."
        if not any(all(size <= limit + 1e-9 for size, limit in zip(option, cargo))
                   for option in orientations(*dimensions)):
            return f"{box['box_name']} cannot fit inside this lorry in any permitted orientation."
        used_volume += quantity * dimensions[0] * dimensions[1] * dimensions[2]
        used_weight += quantity * weight
    if used_weight > payload + 1e-9:
        return f"Loading capacity exceeded. Total load: {used_weight:,.1f} kg. Lorry capacity: {payload:,.1f} kg."
    if used_volume > cargo[0] * cargo[1] * cargo[2] + 1e-9:
        return "The required boxes exceed this lorry's internal cargo volume."
    return None


def assess_lorry_fit(lorry, requirements, *, time_limit_seconds=1.0):
    """Return a verified fit, a necessary-condition failure, or an inconclusive search.

    This short search helps Staff choose a lorry. A failed heuristic is never
    described as proof that a physical arrangement is impossible.
    """
    issue = preflight_lorry_boxes(lorry, requirements)
    if issue:
        return "unsuitable", issue
    if not requirements:
        return "unsuitable", "Selected orders have no box requirements."
    instances = []
    sequence_by_order = {}
    for row in requirements:
        order_id = int(row["order_id"])
        for _ in range(int(row["quantity"])):
            sequence_by_order[order_id] = sequence_by_order.get(order_id, 0) + 1
            instances.append({
                "order_id": order_id,
                "box_profile_id": int(row["box_profile_id"]),
                "box_instance": sequence_by_order[order_id],
                "box_name": row["box_name"],
                "length": row["length"], "width": row["width"], "height": row["height"],
                "loaded_weight": row["loaded_weight_per_box"],
            })
    # Use the same current placement strategies and independent validator as a
    # full generation. The bounded result is advisory: failure to find a plan
    # within this short budget is inconclusive, never proof of infeasibility.
    result = generate_plan(
        lorry, instances, time_limit_seconds=time_limit_seconds,
        use_ml=True, refine=False,
    )
    if result["success"]:
        return "suitable", "A complete arrangement passed independent physical validation."
    return "unverified", "No complete arrangement was found by the quick check; the result is inconclusive."


def build_box_instances(order_ids):
    if not order_ids:
        return []
    placeholders = ",".join("?" for _ in order_ids)
    sql = f"""
        SELECT r.order_id, r.box_profile_id, r.quantity, r.loaded_weight_per_box,
               b.box_name, b.capacity_litre, b.length, b.width, b.height,
               u.full_name customer_name
        FROM order_box_requirements r
        JOIN box_profiles b ON b.box_profile_id=r.box_profile_id
        JOIN seafood_orders o ON o.order_id=r.order_id
        JOIN users u ON u.user_id=o.customer_id
        WHERE r.order_id IN ({placeholders}) AND b.status='Active'
        ORDER BY r.order_id, b.capacity_litre DESC
    """
    boxes = []
    order_box_counter = {}
    with db_session() as conn:
        rows = conn.execute(sql, [int(x) for x in order_ids]).fetchall()
    for row in rows:
        order_id = int(row["order_id"])
        for _ in range(1, int(row["quantity"]) + 1):
            order_box_counter[order_id] = order_box_counter.get(order_id, 0) + 1
            order_box_number = order_box_counter[order_id]
            boxes.append({
                "order_id": order_id,
                "box_profile_id": row["box_profile_id"],
                # Unique within the order, regardless of box size/template.
                "box_instance": order_box_number,
                "box_label": f"O{order_id}-B{order_box_number:02d}",
                "customer_name": row["customer_name"],
                "box_name": row["box_name"],
                "capacity_litre": row["capacity_litre"],
                "length": row["length"],
                "width": row["width"],
                "height": row["height"],
                "loaded_weight": row["loaded_weight_per_box"],
            })
    return boxes


def get_requirements_for_orders(order_ids):
    if not order_ids:
        return []
    placeholders = ",".join("?" for _ in order_ids)
    sql = f"""
        SELECT r.order_id, r.box_profile_id, u.full_name customer_name,
               b.box_name, b.capacity_litre, b.length, b.width, b.height,
               r.quantity, r.loaded_weight_per_box,
               (r.quantity * r.loaded_weight_per_box) AS total_weight
        FROM order_box_requirements r
        JOIN box_profiles b ON b.box_profile_id=r.box_profile_id
        JOIN seafood_orders o ON o.order_id=r.order_id
        JOIN users u ON u.user_id=o.customer_id
        WHERE r.order_id IN ({placeholders}) AND b.status='Active'
        ORDER BY r.order_id, b.capacity_litre DESC
    """
    with db_session() as conn:
        return [dict(r) for r in conn.execute(sql, [int(x) for x in order_ids]).fetchall()]


def _collection_point_for_orders(order_ids):
    if not order_ids:
        return None, None
    placeholders = ",".join("?" for _ in order_ids)
    with db_session() as conn:
        rows = conn.execute(
            f"SELECT DISTINCT collection_point_id, collection_point FROM seafood_orders WHERE order_id IN ({placeholders})",
            [int(x) for x in order_ids],
        ).fetchall()
    pairs = [(r["collection_point_id"], r["collection_point"]) for r in rows]
    if len(pairs) != 1:
        return None, None
    return pairs[0]


def _preview_fingerprint(lorry, order_ids, collection_point_id, collection_point, boxes):
    """Fingerprint the exact physical/display inputs used to build a preview."""
    lorry_fields = (
        "lorry_id", "plate_number", "internal_length", "internal_width",
        "internal_height", "max_weight", "status",
    )
    box_fields = (
        "order_id", "box_profile_id", "box_instance", "box_name",
        "capacity_litre", "length", "width", "height", "loaded_weight",
        "customer_name",
    )

    def numeric(value):
        return round(float(value or 0), 9)

    payload = {
        # Preview state is tied to the optimizer implementation as well as
        # physical inputs, so session-cached coordinates cannot outlive an
        # algorithm upgrade.
        "optimizer_version": OPTIMIZER_VERSION,
        "lorry": {
            field: (numeric(lorry.get(field)) if field in {
                "internal_length", "internal_width", "internal_height", "max_weight"
            } else lorry.get(field))
            for field in lorry_fields
        },
        "order_ids": sorted(int(value) for value in order_ids),
        "collection_point_id": int(collection_point_id) if collection_point_id is not None else None,
        "collection_point": str(collection_point or ""),
        "boxes": [
            {
                field: (
                    numeric(box.get(field))
                    if field in {"length", "width", "height", "loaded_weight"}
                    else int(box.get(field) or 0)
                    if field in {"order_id", "box_profile_id", "box_instance", "capacity_litre"}
                    else str(box.get(field) or "")
                )
                for field in box_fields
            }
            for box in sorted(
                boxes,
                key=lambda item: (
                    int(item.get("order_id") or 0),
                    int(item.get("box_profile_id") or 0),
                    int(item.get("box_instance") or 0),
                ),
            )
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(encoded.encode("utf-8")).hexdigest()


def _eligible_order_ids(conn, order_ids):
    if not order_ids:
        return set()
    marks = ",".join("?" for _ in order_ids)
    rows = conn.execute(
        f"""SELECT order_id FROM seafood_orders
            WHERE order_id IN ({marks}) AND status='Ready for Loading'
              AND COALESCE(collection_assignment,'') <> 'Local Pickup'
              AND NOT EXISTS (SELECT 1 FROM loading_plan_orders po
                              JOIN loading_plans p ON p.plan_id=po.plan_id
                              WHERE po.order_id=seafood_orders.order_id AND p.status='Saved')""",
        order_ids,
    ).fetchall()
    return {int(row["order_id"]) for row in rows}


def _load_current_preview_inputs(conn, lorry_id, order_ids):
    """Read the live source data used to verify or save an unsaved preview."""
    current_lorry = conn.execute(
        """SELECT lorry_id, plate_number, internal_length, internal_width, internal_height,
                  max_weight, status
           FROM lorry_profiles WHERE lorry_id=?""",
        (lorry_id,),
    ).fetchone()
    if not current_lorry:
        return None, "The selected lorry no longer exists. Choose another available lorry."

    marks = ",".join("?" for _ in order_ids)
    order_rows = conn.execute(
        f"""SELECT order_id,status,collection_point_id,collection_point,collection_assignment
            FROM seafood_orders WHERE order_id IN ({marks}) ORDER BY order_id""",
        order_ids,
    ).fetchall()
    if {int(row["order_id"]) for row in order_rows} != set(order_ids):
        return None, "One or more selected orders no longer exist. Generate the preview again."
    destinations = {
        (row["collection_point_id"], str(row["collection_point"] or ""))
        for row in order_rows
    }
    if len(destinations) != 1 or None in {point_id for point_id, _ in destinations}:
        return None, "The selected orders no longer share one collection point. Generate the preview again."
    collection_point_id, collection_point = next(iter(destinations))

    box_rows = conn.execute(
        f"""SELECT r.order_id,r.box_profile_id,r.quantity,r.loaded_weight_per_box,
                   b.box_name,b.capacity_litre,b.length,b.width,b.height,
                   u.full_name customer_name
            FROM order_box_requirements r
            JOIN box_profiles b ON b.box_profile_id=r.box_profile_id
            JOIN seafood_orders o ON o.order_id=r.order_id
            JOIN users u ON u.user_id=o.customer_id
            WHERE r.order_id IN ({marks}) AND b.status='Active'
            ORDER BY r.order_id,b.capacity_litre DESC""",
        order_ids,
    ).fetchall()
    boxes = []
    box_counter = {}
    for row in box_rows:
        for _ in range(int(row["quantity"])):
            order_id = int(row["order_id"])
            box_counter[order_id] = box_counter.get(order_id, 0) + 1
            boxes.append({
                "order_id": order_id,
                "box_profile_id": int(row["box_profile_id"]),
                "box_instance": box_counter[order_id],
                "box_name": row["box_name"],
                "capacity_litre": int(row["capacity_litre"] or 0),
                "length": float(row["length"]),
                "width": float(row["width"]),
                "height": float(row["height"]),
                "loaded_weight": float(row["loaded_weight_per_box"]),
                "customer_name": row["customer_name"],
            })
    if not boxes:
        return None, "The selected orders no longer have active box requirements. Generate the preview again."

    live_lorry = dict(current_lorry)
    eligible_ids = _eligible_order_ids(conn, order_ids)
    return {
        "lorry": live_lorry,
        "orders": [dict(row) for row in order_rows],
        "boxes": boxes,
        "collection_point_id": int(collection_point_id),
        "collection_point": collection_point,
        "eligible_order_ids": eligible_ids,
        "fingerprint": _preview_fingerprint(
            live_lorry, order_ids, collection_point_id, collection_point, boxes,
        ),
    }, None


def preview_optimization(lorry_id, order_ids, *, search_variant=0):
    lorry = get_lorry(lorry_id)
    if not lorry:
        return {"success": False, "message": "Selected lorry could not be found."}
    if lorry["status"] != "Available":
        return {"success": False, "message": "Selected lorry is not currently available."}
    collection_point_id, collection_point = _collection_point_for_orders(order_ids)
    if collection_point_id is None:
        return {"success": False, "message": "Select orders assigned to the same collection point."}
    boxes = build_box_instances(order_ids)
    if not boxes:
        return {"success": False, "message": "Selected orders do not have active box requirements."}
    if preflight_error := preflight_lorry_boxes(lorry, boxes):
        return {"success": False, "message": preflight_error}
    total_weight = sum(float(box["loaded_weight"] or 0) for box in boxes)
    max_weight = float(lorry["max_weight"] or 0)
    if total_weight > max_weight + 1e-9:
        return {
            "success": False,
            "message": (
                f"Loading capacity exceeded. Total load: {total_weight:,.0f} kg. "
                f"Lorry capacity: {max_weight:,.0f} kg. Please select a larger lorry or reduce the load."
            ),
        }
    # Generate fresh validated coordinates for this preview. The suitability
    # check above is advisory and never supplies coordinates.
    options = {"time_limit_seconds": 9.5, "use_ml": True, "refine": True}
    if search_variant:
        options["search_variant"] = search_variant
    result = generate_plan(lorry, boxes, **options)
    result["lorry"] = lorry
    result["order_ids"] = [int(x) for x in order_ids]
    result["collection_point_id"] = collection_point_id
    result["collection_point"] = collection_point
    result["input_fingerprint"] = _preview_fingerprint(
        lorry, order_ids, collection_point_id, collection_point, boxes,
    )
    # Retain the exact required identities and original dimensions so a
    # regenerated candidate can be independently checked before replacing the
    # reviewed preview. This is transient preview data, not a database change.
    result["expected_boxes"] = [
        {
            key: box[key]
            for key in (
                "order_id", "box_profile_id", "box_instance",
                "length", "width", "height", "loaded_weight",
            )
        }
        for box in boxes
    ]
    return result


def improved_preview(current, candidate):
    """Accept a distinct, measurably more compact preview of the same inputs."""
    if not current.get("success") or not candidate.get("success"):
        return False
    if current.get("input_fingerprint") != candidate.get("input_fingerprint"):
        return False
    expected_boxes = current.get("expected_boxes")
    lorry = candidate.get("lorry") or current.get("lorry")
    if not expected_boxes or not lorry:
        return False

    from optimization.validation import validate_plan

    def independently_valid(plan):
        placements = plan.get("placements") or []
        if len(placements) != len(expected_boxes):
            return False
        total_weight = sum(float(box["loaded_weight"]) for box in expected_boxes)
        valid, _ = validate_plan(
            placements, lorry, total_weight, expected_boxes=expected_boxes,
        )
        return valid

    if not independently_valid(current) or not independently_valid(candidate):
        return False

    def physical_geometry(plan):
        # Compare a multiset rather than box IDs: swapping two physically
        # identical boxes must not masquerade as a new arrangement.
        return sorted(
            (
                int(p["box_profile_id"]),
                round(float(p["loaded_weight"]), 6),
                *(round(float(p[key]), 6) for key in (
                    "x", "y", "z", "placed_length", "placed_width", "placed_height",
                )),
            )
            for p in plan.get("placements", [])
        )

    old_geometry = physical_geometry(current)
    new_geometry = physical_geometry(candidate)
    if len(old_geometry) != len(new_geometry):
        return False
    # Ignore sequence-only changes, identical-box swaps, and sub-centimetre
    # coordinate noise. Orientation changes remain part of physical geometry.
    if not any(
        abs(a - b) >= 0.5
        for old_box, new_box in zip(old_geometry, new_geometry)
        for a, b in zip(old_box, new_box)
    ):
        return False
    old, new = current.get("metrics", {}), candidate.get("metrics", {})
    if new.get("optimizer_version") != OPTIMIZER_VERSION or old.get("optimizer_version") != OPTIMIZER_VERSION:
        return False
    old_score, new_score = old.get("selected_score"), new.get("selected_score")
    if not old_score or not new_score:
        return False
    if new.get("internal_gap_volume_cm3", float("inf")) > old.get("internal_gap_volume_cm3", float("inf")) + 1e-7:
        return False
    return float(new_score[0]) < float(old_score[0]) - 1e-3 or (
        abs(float(new_score[0]) - float(old_score[0])) <= 1e-3
        and new.get("occupied_length_cm", float("inf"))
        < old.get("occupied_length_cm", float("inf")) - 1e-3
        and tuple(new_score) < tuple(old_score)
    )


def optimization_preview_is_current(result):
    """Check that an unsaved preview still matches live orders and geometry."""
    if not result or not result.get("success") or not result.get("input_fingerprint"):
        return False, "This preview is outdated. Generate a fresh loading plan before reviewing it."
    if result.get("metrics", {}).get("optimizer_version") != OPTIMIZER_VERSION:
        return False, "The optimizer has changed. Generate a fresh loading plan before reviewing it."
    order_ids = [int(value) for value in result.get("order_ids", [])]
    if not order_ids or len(order_ids) != len(set(order_ids)):
        return False, "The selected order list changed. Generate a fresh loading plan."
    try:
        with db_session() as conn:
            current, error = _load_current_preview_inputs(
                conn, int(result["lorry"]["lorry_id"]), order_ids,
            )
    except Exception:
        return False, "The preview could not be checked against current data. Return to Space Optimization and generate it again."
    if error:
        return False, error
    if current["eligible_order_ids"] != set(order_ids):
        return False, "An order's status or assignment changed. Generate a fresh loading plan before reviewing it."
    if current["lorry"].get("status") != "Available":
        return False, "The selected lorry is no longer available. Generate a fresh loading plan."
    if current["fingerprint"] != result["input_fingerprint"]:
        return False, "The lorry, box requirements or destination changed. Generate a fresh loading plan before reviewing it."
    return True, ""


def save_optimization(result, created_by, mark_loaded=False):
    if not result or not result.get("success"):
        return False, "Only a valid loading plan can be saved.", None
    lorry = result["lorry"]
    order_ids = [int(value) for value in result.get("order_ids", [])]
    if not order_ids or len(order_ids) != len(set(order_ids)):
        return False, "Loading plan not saved: the selected order list is missing or duplicated.", None
    if not result.get("input_fingerprint"):
        return False, "Loading plan not saved: this preview is outdated. Generate and review a fresh plan.", None
    planned_weight = sum(float(p.get("loaded_weight") or 0) for p in result.get("placements", []))
    with db_session() as conn:
        # Compare the reviewed preview with current lorry, destination, and box
        # inputs inside the save transaction. Never silently regenerate here:
        # staff must review the exact coordinates that will be saved.
        current, source_error = _load_current_preview_inputs(
            conn, int(lorry["lorry_id"]), order_ids,
        )
        if source_error:
            return False, f"Loading plan not saved: {source_error}", None
        current_lorry = current["lorry"]
        expected_boxes = current["boxes"]
        if current["fingerprint"] != result["input_fingerprint"]:
            return False, (
                "Loading plan not saved: the lorry, destination or box requirements changed after review. "
                "Return to Space Optimization and generate a fresh preview."
            ), None
        if current["eligible_order_ids"] != set(order_ids):
            return False, (
                "Loading plan not saved: one or more selected orders are no longer eligible or have already "
                "been assigned. Refresh Step 1 and generate a fresh preview."
            ), None

        live_capacity = float(current_lorry["max_weight"] or 0)
        if planned_weight > live_capacity + 1e-9:
            excess_weight = planned_weight - live_capacity
            return False, (
                f"Loading plan not saved: {current_lorry['plate_number']} can carry up to "
                f"{live_capacity:,.0f} kg, but the selected orders total {planned_weight:,.0f} kg "
                f"({excess_weight:,.0f} kg over capacity). Choose a larger lorry or remove orders."
            ), None

        # Validate exact coordinates, dimensions, order coverage, weight and
        # loading sequence again at the database write boundary.
        layout_valid, layout_errors = validate_plan(
            result.get("placements", []), current_lorry, planned_weight,
            expected_boxes=expected_boxes,
        )
        if not layout_valid:
            return False, (
                "Loading plan not saved: the boxes no longer form a safe layout in "
                f"{current_lorry['plate_number']}. " + " ".join(layout_errors)
            ), None

        live_lorry_volume = (
            float(current_lorry["internal_length"])
            * float(current_lorry["internal_width"])
            * float(current_lorry["internal_height"])
        )
        live_used_volume = sum(
            float(p["placed_length"]) * float(p["placed_width"]) * float(p["placed_height"])
            for p in result.get("placements", [])
        )
        live_space_utilization = (live_used_volume / live_lorry_volume * 100.0) if live_lorry_volume > 0 else 0.0

        if mark_loaded and current_lorry["status"] != "Available":
            return False, (
                f"Loading plan not saved: {current_lorry['plate_number']} is currently "
                f"{current_lorry['status']}. Choose an available lorry."
            ), None

        cur = conn.execute(
            """
            INSERT INTO loading_plans(
                lorry_id,collection_point_id,created_by,status,total_boxes,total_volume,
                used_volume,remaining_volume,space_utilization,total_weight,
                remaining_weight_capacity,validation_result,packing_origin
            ) VALUES(?,?,?,'Saved',?,?,?,?,?,?,?,'Valid','Deep')
            """,
            (
                lorry["lorry_id"], result.get("collection_point_id"), created_by,
                len(result.get("placements", [])), live_lorry_volume, live_used_volume,
                max(live_lorry_volume - live_used_volume, 0.0), live_space_utilization, planned_weight,
                max(live_capacity - planned_weight, 0.0),
            ),
        )
        plan_id = cur.lastrowid
        for order_id in result["order_ids"]:
            conn.execute("INSERT INTO loading_plan_orders(plan_id,order_id) VALUES(?,?)", (plan_id, order_id))
        for p in result["placements"]:
            conn.execute(
                """
                INSERT INTO box_placements(
                    plan_id,order_id,box_profile_id,box_instance,box_label,x,y,z,
                    placed_length,placed_width,placed_height,orientation,
                    sequence_number,loaded_weight
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    plan_id, p["order_id"], p["box_profile_id"], p["box_instance"],
                    p.get("box_label"), p["x"], p["y"], p["z"], p["placed_length"], p["placed_width"],
                    p["placed_height"], p["orientation"], p["sequence_number"],
                    p["loaded_weight"],
                ),
            )
        if mark_loaded:
            for order_id in result["order_ids"]:
                conn.execute(
                    "UPDATE seafood_orders SET status='Loaded',updated_at=CURRENT_TIMESTAMP WHERE order_id=?",
                    (order_id,),
                )
                conn.execute(
                    "INSERT INTO order_status_history(order_id,status,updated_by,note) VALUES(?,?,?,?)",
                    (order_id, "Loaded", created_by, f"Marked Loaded when loading plan #{plan_id} was saved."),
                )
            conn.execute(
                "UPDATE lorry_profiles SET status='In Transit',updated_at=CURRENT_TIMESTAMP WHERE lorry_id=?",
                (lorry["lorry_id"],),
            )
    message = "Loading plan saved and selected orders marked Loaded." if mark_loaded else "Loading plan saved successfully."
    return True, message, plan_id


def plan_is_current(created_at, now=None):
    """The saved plan remains visible through its 30-day anniversary."""
    now = now or datetime.now(timezone.utc)
    return created_at >= now - timedelta(days=30)


def saved_weight_utilization(plan):
    loaded = float(plan["total_weight"])
    capacity = loaded + float(plan["remaining_weight_capacity"])
    return 100 * loaded / capacity if capacity > 0 else 0.0


def list_plans(limit=None):
    sql = """
        SELECT p.*, l.plate_number, u.full_name created_by_name,
               cp.point_name collection_point,
               (SELECT COUNT(*) FROM loading_plan_orders po WHERE po.plan_id=p.plan_id) order_count
        FROM loading_plans p
        JOIN lorry_profiles l ON l.lorry_id=p.lorry_id
        JOIN users u ON u.user_id=p.created_by
        LEFT JOIN collection_points cp ON cp.collection_point_id=p.collection_point_id
        ORDER BY p.created_at DESC
    """
    params = ()
    if limit:
        sql += " LIMIT ?"
        params = (limit,)
    with db_session() as conn:
        rows = conn.execute(sql, params).fetchall()
    now = datetime.now(timezone.utc)
    return [dict(row) for row in rows if plan_is_current(row["created_at"], now)]


def get_plan(plan_id):
    # PostgreSQL rolls back the deadlock victim. Restart this read in a fresh
    # transaction so a concurrent deployment need not interrupt the report.
    try:
        return _read_plan(plan_id)
    except DeadlockDetected:
        return _read_plan(plan_id)


def _read_plan(plan_id):
    with db_session() as conn:
        plan = conn.execute(
            """
            SELECT p.*,l.plate_number,l.internal_length,l.internal_width,l.internal_height,
                   l.max_weight,u.full_name created_by_name,cp.point_name collection_point,
                   cp.city collection_point_city, cp.state collection_point_state
            FROM loading_plans p
            JOIN lorry_profiles l ON l.lorry_id=p.lorry_id
            JOIN users u ON u.user_id=p.created_by
            LEFT JOIN collection_points cp ON cp.collection_point_id=p.collection_point_id
            WHERE p.plan_id=?
            """,
            (plan_id,),
        ).fetchone()
        if not plan or not plan_is_current(plan["created_at"]):
            return None
        placements = conn.execute(
            """
            SELECT bp.*, b.box_name, b.capacity_litre, u.full_name customer_name
            FROM box_placements bp
            JOIN box_profiles b ON b.box_profile_id=bp.box_profile_id
            JOIN seafood_orders o ON o.order_id=bp.order_id
            JOIN users u ON u.user_id=o.customer_id
            WHERE bp.plan_id=?
            -- Floor boxes first, then upper layers; within a layer, deepest
            -- boxes load before boxes nearest the rear gate.
            ORDER BY bp.z ASC, bp.x DESC, bp.y ASC, bp.order_id ASC,
                     bp.box_instance ASC, bp.placement_id ASC
            """,
            (plan_id,),
        ).fetchall()
        orders = conn.execute(
            """
            SELECT o.order_id,u.full_name customer_name,
                   COALESCE(SUM(oi.quantity),0) seafood_weight_kg
            FROM loading_plan_orders po
            JOIN seafood_orders o ON o.order_id=po.order_id
            JOIN users u ON u.user_id=o.customer_id
            LEFT JOIN order_items oi ON oi.order_id=o.order_id
            WHERE po.plan_id=?
            GROUP BY o.order_id,u.full_name
            ORDER BY o.order_id
            """,
            (plan_id,),
        ).fetchall()
    result = dict(plan)
    placement_rows = [dict(r) for r in placements]
    # Plans saved before gate-aware packing grew from the gate side. Display
    # those historical plans mirrored so all visuals fill the deepest end
    # first and preserve access near the rear gate.
    if result.get("packing_origin") != "Deep":
        lorry_length = float(result["internal_length"])
        for placement in placement_rows:
            placement["x"] = lorry_length - float(placement["x"]) - float(placement["placed_length"])
    placement_rows.sort(key=loading_sequence_key)
    # Derive the crew sequence from physical positions, so it never returns
    # to a deeper location after moving toward the rear gate.
    for sequence, placement in enumerate(placement_rows, start=1):
        placement["sequence_number"] = sequence
    # Old databases may not yet contain box_label values. Build stable display
    # labels from the saved loading sequence as a backward-compatible fallback.
    fallback_counter = {}
    seen_labels = set()
    for placement in placement_rows:
        order_id = int(placement["order_id"])
        label = placement.get("box_label")
        if not label or label in seen_labels:
            fallback_counter[order_id] = fallback_counter.get(order_id, 0) + 1
            label = f"O{order_id}-B{fallback_counter[order_id]:02d}"
        seen_labels.add(label)
        placement["box_label"] = label
    result["placements"] = placement_rows
    result["orders"] = [dict(r) for r in orders]
    result["order_ids"] = [r["order_id"] for r in orders]
    return result
