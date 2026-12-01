"""Deterministic multi-start 3D packing with an independently checked fallback.

A trained ridge model ranks geometric search strategies for each new load.  The original first-fit
packing pass is retained as the fallback; the enhanced search compares legal
horizontal orientations and scored candidate placements under a fixed time
budget.  Every candidate is independently validated before it can succeed.
"""
import logging
from math import isfinite
from time import perf_counter

from optimization.constraints import orientations, fully_supported, loading_sequence_key, stack_loads_valid
from optimization.validation import boxes_overlap, inside_lorry, validate_plan
from optimization.scoring import volume, utilization_percent, center_of_mass_xy
from optimization.cavities import internal_gaps, isolated_box_count, lateral_contact, layer_clearance_area


BASELINE_STRATEGIES = (
    ("largest_first", "depth_first"),
    ("largest_first", "width_first"),
    ("heavy_first", "depth_first"),
    ("wide_first", "width_first"),
    ("wide_first", "balanced"),
)

ENHANCED_STRATEGIES = (
    ("footprint_first", "row_first"),
    ("heavy_first", "row_first"),
    ("wide_first", "row_first"),
    ("largest_first", "row_first"),
    ("footprint_first", "section_first"),
    ("wide_first", "section_first"),
    ("longest_first", "section_first"),
    ("largest_first", "section_first"),
    ("heavy_first", "section_first"),
    ("largest_first", "balanced"),
    ("heavy_first", "balanced"),
    ("footprint_first", "depth_first"),
    ("longest_first", "width_first"),
    ("heaviest_footprint", "contact_first"),
    ("wide_first", "balanced"),
    ("largest_first", "contact_first"),
    ("light_first", "depth_first"),
)

OPTIMIZER_VERSION = "adaptive-layer-contact-v8"


def _candidate_positions(placements, strategy):
    candidates = {(0.0, 0.0, 0.0)}
    for item in placements:
        candidates.add((item["x"] + item["placed_length"], item["y"], item["z"]))
        candidates.add((item["x"], item["y"] + item["placed_width"], item["z"]))
        candidates.add((item["x"], item["y"], item["z"] + item["placed_height"]))
    if strategy == "depth_first":
        return sorted(candidates, key=lambda point: (point[2], point[1], point[0]))
    if strategy == "width_first":
        return sorted(candidates, key=lambda point: (point[2], point[0], point[1]))
    if strategy == "balanced":
        return sorted(candidates, key=lambda point: (point[2], point[0] + point[1], point[1], point[0]))
    return sorted(candidates, key=lambda point: (point[2], point[1], point[0]))


def _surface_contact_positions(placements, lorry, dimensions):
    """Project face alignments on the floor and every supported box top."""
    length, width, height = dimensions
    xs, ys = {0.0}, {0.0}
    zs = {0.0}
    for p in placements:
        for face in (p["x"], p["x"] + p["placed_length"]):
            xs.update((face, face-length))
        for face in (p["y"], p["y"] + p["placed_width"]):
            ys.update((face, face-width))
        zs.add(p["z"] + p["placed_height"])
    xs = sorted(x for x in xs if 0 <= x <= float(lorry["internal_length"])-length+1e-9)
    ys = sorted(y for y in ys if 0 <= y <= float(lorry["internal_width"])-width+1e-9)
    zs = sorted(z for z in zs if 0 <= z <= float(lorry["internal_height"])-height+1e-9)
    return (
        (x, y, z) for z in zs for x in xs for y in ys
        if z <= 1e-9 or any(
            abs(z - (p["z"] + p["placed_height"])) <= 1e-9
            and x < p["x"] + p["placed_length"] - 1e-9
            and p["x"] < x + length - 1e-9
            and y < p["y"] + p["placed_width"] - 1e-9
            and p["y"] < y + width - 1e-9
            for p in placements
        )
    )


def gap_measurements(placements, lorry):
    """Exact floor-row gaps from an x-sweep, distinct from spare cargo space.

    Row gaps are empty y intervals between floor boxes in the same x slice;
    they exclude outer margins and are not a guarantee of load restraint.
    """
    floor = [p for p in placements if p["z"] <= 1e-7]
    edges = sorted({v for p in floor for v in (p["x"],p["x"]+p["placed_length"])})
    gaps = 0.0
    for a,b in zip(edges,edges[1:]):
        mid=(a+b)/2
        intervals=sorted((p["y"],p["y"]+p["placed_width"]) for p in floor if p["x"] <= mid < p["x"]+p["placed_length"])
        if intervals:
            occupied=sum(end-start for start,end in intervals)
            gaps+=(b-a)*max(0.0,intervals[-1][1]-intervals[0][0]-occupied)
    length=max(p["x"]+p["placed_length"] for p in placements)-min(p["x"] for p in placements)
    return {"internal_floor_row_gap_cm2": round(gaps,6), "occupied_length_cm": round(length,6),
            "unused_lorry_volume_cm3": float(lorry["internal_length"])*float(lorry["internal_width"])*float(lorry["internal_height"])-sum(volume(p["placed_length"],p["placed_width"],p["placed_height"]) for p in placements),
            "cargo_restraint_review_required": True}


def _ordered_boxes(boxes, strategy):
    if strategy == "heavy_first":
        key = lambda b: (float(b["loaded_weight"]), volume(b["length"], b["width"], b["height"]))
        reverse = True
    elif strategy == "wide_first":
        key = lambda b: (float(b["width"]), float(b["length"]), float(b["loaded_weight"]))
        reverse = True
    elif strategy == "footprint_first":
        key = lambda b: (float(b["length"]) * float(b["width"]), float(b["height"]))
        reverse = True
    elif strategy == "longest_first":
        key = lambda b: (max(float(b["length"]), float(b["width"])), min(float(b["length"]), float(b["width"])))
        reverse = True
    elif strategy == "heaviest_footprint":
        key = lambda b: (float(b["loaded_weight"]) / max(float(b["length"]) * float(b["width"]), 1e-9), volume(b["length"], b["width"], b["height"]))
        reverse = True
    elif strategy == "light_first":
        key = lambda b: (float(b["loaded_weight"]), volume(b["length"], b["width"], b["height"]))
        reverse = False
    else:
        key = lambda b: (volume(b["length"], b["width"], b["height"]), float(b["loaded_weight"]))
        reverse = True
    # Stable identifiers make repeated runs reproducible when sizes tie.
    return sorted(boxes, key=lambda b: (key(b), int(b["order_id"]), int(b["box_instance"])), reverse=reverse)


def _make_placement(box, position, dimensions):
    x, y, z = position
    length, width, height = dimensions
    order_id = int(box["order_id"])
    box_instance = int(box["box_instance"])
    return {
        "order_id": order_id,
        "box_profile_id": int(box["box_profile_id"]),
        "box_instance": box_instance,
        "box_label": box.get("box_label") or f"O{order_id}-B{box_instance:02d}",
        "customer_name": box.get("customer_name", "Customer"),
        "box_name": box.get("box_name", "Box"),
        "capacity_litre": int(box.get("capacity_litre") or 0),
        "x": float(x), "y": float(y), "z": float(z),
        "placed_length": float(length), "placed_width": float(width), "placed_height": float(height),
        "orientation": f"{length:g} x {width:g} x {height:g}",
        "sequence_number": 0,
        "loaded_weight": float(box["loaded_weight"]),
    }


def _pack_baseline_once(lorry, boxes, order_strategy, position_strategy):
    """Preserved original deterministic first-fit: canonical footprint only."""
    placements = []
    for box in _ordered_boxes(boxes, order_strategy):
        placed = None
        dimensions = (float(box["length"]), float(box["width"]), float(box["height"]))
        for position in _candidate_positions(placements, position_strategy):
            candidate = _make_placement(box, position, dimensions)
            if (inside_lorry(candidate, lorry)
                    and not any(boxes_overlap(candidate, existing) for existing in placements)
                    and fully_supported(candidate, placements)
                    and stack_loads_valid([*placements, candidate])):
                placed = candidate
                break
        if placed is None:
            return None
        placements.append(placed)
    return placements


def _foundation_starts(lorry, boxes):
    """Try compact floor tilings of the largest identical foundation group.

    Each start is a complete, physically sized placement of that group. The
    remaining boxes are still free to rotate, fill gaps and stack safely.
    """
    ordered = _ordered_boxes(boxes, "footprint_first")
    first = ordered[0]
    group = [box for box in ordered if (
        float(box["length"]),
        float(box["width"]), float(box["height"]), float(box["loaded_weight"]),
    ) == (
        float(first["length"]), float(first["width"]),
        float(first["height"]), float(first["loaded_weight"]),
    )]
    if len(group) < 2:
        return []
    starts = []
    for dimensions in orientations(first["length"], first["width"], first["height"]):
        length, width, _ = dimensions
        columns = min(len(group), int((float(lorry["internal_width"]) + 1e-9) // width))
        if columns < 1 or ((len(group) + columns - 1) // columns) * length > float(lorry["internal_length"]) + 1e-9:
            continue
        placed = [_make_placement(box, ((index // columns) * length,
                                        (index % columns) * width, 0.0), dimensions)
                  for index, box in enumerate(group)]
        starts.append(placed)
        second = next((box for box in ordered if box not in group), None)
        if second is None:
            continue
        followers = [box for box in ordered if (
            float(box["length"]), float(box["width"]),
            float(box["height"]), float(box["loaded_weight"]),
        ) == (
            float(second["length"]), float(second["width"]),
            float(second["height"]), float(second["loaded_weight"]),
        )]
        if len(followers) < 2:
            continue
        foundation_end = ((len(group) + columns - 1) // columns) * length
        for follower_dims in orientations(second["length"], second["width"], second["height"]):
            follow_length, follow_width, _ = follower_dims
            follow_columns = min(len(followers), int((float(lorry["internal_width"]) + 1e-9) // follow_width))
            if follow_columns < 1 or foundation_end + ((len(followers) + follow_columns - 1) // follow_columns) * follow_length > float(lorry["internal_length"]) + 1e-9:
                continue
            extra = [_make_placement(box, (foundation_end + (index // follow_columns) * follow_length,
                                            (index % follow_columns) * follow_width, 0.0), follower_dims)
                     for index, box in enumerate(followers)]
            starts.append([*placed, *extra])
    return starts


def _contact_area(candidate, placements):
    """Approximate floor and face contact in square centimetres."""
    l, w, h = candidate["placed_length"], candidate["placed_width"], candidate["placed_height"]
    x, y, z = candidate["x"], candidate["y"], candidate["z"]
    contact = l * w if z <= 1e-9 else 0.0
    for other in placements:
        ox, oy, oz = other["x"], other["y"], other["z"]
        ol, ow, oh = other["placed_length"], other["placed_width"], other["placed_height"]
        overlap_x = max(0.0, min(x + l, ox + ol) - max(x, ox))
        overlap_y = max(0.0, min(y + w, oy + ow) - max(y, oy))
        overlap_z = max(0.0, min(z + h, oz + oh) - max(z, oz))
        if abs(z - (oz + oh)) <= 1e-9:
            contact += overlap_x * overlap_y
        if abs(x - (ox + ol)) <= 1e-9 or abs(x + l - ox) <= 1e-9:
            contact += overlap_y * overlap_z
        if abs(y - (oy + ow)) <= 1e-9 or abs(y + w - oy) <= 1e-9:
            contact += overlap_x * overlap_z
    return contact


def _placement_score(candidate, placements, lorry, strategy, moments):
    """Compare legal floor and stacked placements by compactness and contact."""
    x, y, z = candidate["x"], candidate["y"], candidate["z"]
    length, width, height = candidate["placed_length"], candidate["placed_width"], candidate["placed_height"]
    far_x = max(moments["far_x"], x + length)
    far_y = max(moments["far_y"], y + width)
    far_z = max(moments["far_z"], z + height)
    envelope = far_x * far_y * far_z
    weight = float(candidate["loaded_weight"])
    total = moments["weight"] + weight
    center_x = (moments["x_moment"] + (x + length / 2) * weight) / total
    center_y = (moments["y_moment"] + (y + width / 2) * weight) / total
    balance = abs(center_x - float(lorry["internal_length"]) / 2) + abs(center_y - float(lorry["internal_width"]) / 2)
    contact = _contact_area(candidate, placements)
    if strategy == "width_first":
        tie_breaker = (x, y)
    elif strategy == "balanced":
        tie_breaker = (abs(center_y - float(lorry["internal_width"]) / 2), x + y)
    else:
        tie_breaker = (y, x)
    depth = far_x / float(lorry["internal_length"])
    envelope_ratio = envelope / volume(lorry["internal_length"], lorry["internal_width"], lorry["internal_height"])
    contact_ratio = contact / max(2 * (length*width + length*height + width*height), 1e-9)
    balance_ratio = balance / (float(lorry["internal_length"]) + float(lorry["internal_width"]))
    # Different finite weights explore different floor/stack tradeoffs.
    if strategy == "depth_first":
        cost = 1.6*depth + 0.6*envelope_ratio + 0.3*balance_ratio - 0.45*contact_ratio + 0.7*z/float(lorry["internal_height"])
    elif strategy == "floor_conservative":
        cost = depth + envelope_ratio + 0.3*balance_ratio - 0.8*contact_ratio + 2.0*z/float(lorry["internal_height"])
    elif strategy == "row_first":
        cost = 1.6*depth + 0.6*envelope_ratio + 0.3*balance_ratio - 0.45*contact_ratio
    elif strategy == "contact_first":
        cost = depth + envelope_ratio + 0.3*balance_ratio - 1.4*contact_ratio
    elif strategy == "section_first":
        cost = 1.25*depth + envelope_ratio + 0.3*balance_ratio - contact_ratio
    else:
        cost = depth + envelope_ratio + 0.3*balance_ratio - 0.8*contact_ratio
    return (round(cost, 9), round(far_x, 6), -round(contact, 6), *tie_breaker)


def _legacy_fallback_score(candidate, placements, lorry, strategy, moments):
    """Retain the old greedy ordering only when the new starts cannot complete."""
    x, y, z = candidate["x"], candidate["y"], candidate["z"]
    far_x = max(moments["far_x"], x + candidate["placed_length"])
    far_y = max(moments["far_y"], y + candidate["placed_width"])
    far_z = max(moments["far_z"], z + candidate["placed_height"])
    envelope = far_x * far_y * far_z
    contact = _contact_area(candidate, placements)
    if strategy == "depth_first":
        weight = moments["weight"] + float(candidate["loaded_weight"])
        center_x = (moments["x_moment"] + (x + candidate["placed_length"]/2)*candidate["loaded_weight"])/weight
        center_y = (moments["y_moment"] + (y + candidate["placed_width"]/2)*candidate["loaded_weight"])/weight
        balance = abs(center_x - float(lorry["internal_length"])/2) + abs(center_y - float(lorry["internal_width"])/2)
        return (round(z, 6), round(envelope, 6), round(balance, 6), -round(contact, 6), y, x)
    return (round(z, 6), round(far_x, 6), round(x, 6), round(y, 6), -round(contact, 6))


def _pack_enhanced_once(lorry, boxes, order_strategy, position_strategy, deadline, project_faces=True, placement_scorer=_placement_score, initial_placements=None):
    """Best-scored feasible placement for each box in one deterministic start."""
    # Every search start owns its coordinates: finalising one candidate
    # mirrors x in place, so sharing seed dictionaries corrupts other starts.
    placements = [dict(p) for p in (initial_placements or [])]
    seeded = {(p["order_id"], p["box_profile_id"], p["box_instance"]) for p in placements}
    for box in _ordered_boxes(boxes, order_strategy):
        if (int(box["order_id"]), int(box["box_profile_id"]), int(box["box_instance"])) in seeded:
            continue
        if perf_counter() >= deadline:
            return None
        moments = {
            "weight": sum(float(p["loaded_weight"]) for p in placements),
            "x_moment": sum((p["x"] + p["placed_length"] / 2) * p["loaded_weight"] for p in placements),
            "y_moment": sum((p["y"] + p["placed_width"] / 2) * p["loaded_weight"] for p in placements),
            "far_x": max((p["x"] + p["placed_length"] for p in placements), default=0.0),
            "far_y": max((p["y"] + p["placed_width"] for p in placements), default=0.0),
            "far_z": max((p["z"] + p["placed_height"] for p in placements), default=0.0),
        }
        best = None
        best_score = None
        for dimensions in orientations(box["length"], box["width"], box["height"]):
            positions = set(_candidate_positions(placements, position_strategy))
            if project_faces:
                projected = _surface_contact_positions(placements, lorry, dimensions)
                if placement_scorer is _legacy_fallback_score:
                    positions.update(point for point in projected if point[2] == 0.0)
                else:
                    positions.update(projected)
            for position in sorted(positions, key=lambda v:(v[2],v[0],v[1])):
                if perf_counter() >= deadline:
                    return None
                candidate = _make_placement(box, position, dimensions)
                if (inside_lorry(candidate, lorry)
                        and not any(boxes_overlap(candidate, existing) for existing in placements)
                        and fully_supported(candidate, placements)
                        and stack_loads_valid([*placements, candidate])):
                    score = placement_scorer(candidate, placements, lorry, position_strategy, moments)
                    if best_score is None or score < best_score:
                        best, best_score = candidate, score
        if best is None:
            return None
        placements.append(best)
    return placements


def _compactness_score(placements, lorry):
    far_x = max(item["x"] + item["placed_length"] for item in placements) - min(item["x"] for item in placements)
    far_y = max(item["y"] + item["placed_width"] for item in placements) - min(item["y"] for item in placements)
    far_z = max(item["z"] + item["placed_height"] for item in placements)
    center_x, center_y = center_of_mass_xy(placements)
    balance = abs(center_x - float(lorry["internal_length"]) / 2) + abs(center_y - float(lorry["internal_width"]) / 2)
    # Completely enclosed cavities and open clearance inside each occupied
    # layer are separate measurements. The normalized secondary cost balances
    # tighter layers against occupied depth, contact and isolation;
    # a single lexicographic metric caused the beam search to over-optimize one
    # dimension (for example, narrow depth while scattering boxes across width).
    total_footprint = sum(float(p["placed_length"]) * float(p["placed_width"])
                          for p in placements)
    vertical_surface_area = sum(
        2 * float(p["placed_height"]) * (float(p["placed_length"]) + float(p["placed_width"]))
        for p in placements
    )
    clearance_area = layer_clearance_area(placements)
    isolated_count = isolated_box_count(placements)
    contact_area = lateral_contact(placements)
    clearance_ratio = clearance_area / max(total_footprint, 1e-9)
    isolated_ratio = isolated_count / max(len(placements), 1)
    contact_ratio = min(1.0, 2 * contact_area / max(vertical_surface_area, 1e-9))
    depth_ratio = far_x / max(float(lorry["internal_length"]), 1e-9)
    compactness_cost = (
        3.0 * clearance_ratio
        + depth_ratio
        + 1.5 * isolated_ratio
        - 0.5 * contact_ratio
    )
    gap_volume = internal_gaps(placements)["internal_gap_volume_cm3"]
    mean_height = sum(float(p["placed_height"]) for p in placements) / len(placements)
    # Compare cavities and open gaps in the same units. Treat a portion of
    # each layer's open footprint as wasted volume at that layer's box height.
    # This avoids preferring a scattered upper layer merely because its open
    # clearance is connected to the outside and not an enclosed cavity.
    combined_gap = gap_volume + 0.25 * clearance_area * mean_height
    return (round(combined_gap, 6), gap_volume,
            round(compactness_cost, 9),
            round(clearance_area,6), isolated_count,
            -contact_area, round(far_x,6),
            round(far_x*far_y,6), round(far_z,6), round(balance,6))




def _finalise_deep_loading_sequence(placements, lorry):
    """Mirror the deep-origin packing into the truck and assign floor-to-top sequence."""
    lorry_length = float(lorry["internal_length"])
    for item in placements:
        item["x"] = lorry_length - item["x"] - item["placed_length"]
    placements.sort(key=loading_sequence_key)
    for sequence, item in enumerate(placements, start=1):
        item["sequence_number"] = sequence


def _input_errors(lorry, boxes):
    errors = []
    for field in ("internal_length", "internal_width", "internal_height", "max_weight"):
        try:
            value = float(lorry[field])
        except (KeyError, TypeError, ValueError):
            errors.append(f"Lorry {field.replace('_', ' ')} is missing or invalid.")
            continue
        if not isfinite(value) or value <= 0:
            errors.append(f"Lorry {field.replace('_', ' ')} must be a finite value greater than zero.")
    identities = set()
    for index, box in enumerate(boxes, start=1):
        for field in ("length", "width", "height", "loaded_weight"):
            try:
                value = float(box[field])
            except (KeyError, TypeError, ValueError):
                errors.append(f"Required box {index} has a missing or invalid {field.replace('_', ' ')}.")
                continue
            if not isfinite(value) or value <= 0:
                errors.append(f"Required box {index} {field.replace('_', ' ')} must be finite and greater than zero.")
        try:
            identity = (int(box["order_id"]), int(box["box_profile_id"]), int(box["box_instance"]))
        except (KeyError, TypeError, ValueError):
            errors.append(f"Required box {index} is missing its order, profile or instance identity.")
            continue
        if identity in identities:
            errors.append(f"Required box {index} repeats identity {identity}.")
        identities.add(identity)
    return errors


def _failure(message, *, placements=None):
    return {"success": False, "message": message, "placements": placements or []}


def generate_plan(lorry, boxes, *, time_limit_seconds=8.0, use_ml=True, refine=True):
    """Compare multi-start scored layouts with the preserved verified baseline."""
    started = perf_counter()
    boxes = list(boxes or [])
    if not boxes:
        return _failure("No boxes were provided for optimization.")
    errors = _input_errors(lorry, boxes)
    if errors:
        return _failure("Invalid loading input: " + " ".join(errors))
    total_weight = sum(float(box["loaded_weight"]) for box in boxes)
    maximum_weight = float(lorry["max_weight"])
    if total_weight > maximum_weight + 1e-9:
        return _failure(
            f"Loading capacity exceeded. Total load: {total_weight:,.0f} kg. "
            f"Lorry capacity: {maximum_weight:,.0f} kg. Please select a larger lorry or reduce the load."
        )

    lorry_volume = volume(lorry["internal_length"], lorry["internal_width"], lorry["internal_height"])
    required_volume = sum(volume(box["length"], box["width"], box["height"]) for box in boxes)
    if required_volume > lorry_volume + 1e-9:
        shortfall = required_volume - lorry_volume
        return _failure(
            f"{lorry.get('plate_number', 'Selected lorry')} cannot be used: the required insulated boxes need "
            f"{required_volume / 1_000_000:,.2f} m³, but the usable lorry space is only "
            f"{lorry_volume / 1_000_000:,.2f} m³ ({shortfall / 1_000_000:,.2f} m³ short). "
            "Choose a larger lorry or remove orders."
        )

    expected_weight_by_identity = {
        (int(b["order_id"]), int(b["box_profile_id"]), int(b["box_instance"])): float(b["loaded_weight"])
        for b in boxes
    }
    candidates = []
    baseline_placements = None
    baseline_score = None
    baseline_attempts = 0
    search_budget = min(max(float(time_limit_seconds), 0.0), 8.0)
    deadline = started + search_budget
    heuristic_deadline = deadline - min(1.5, search_budget * 0.25) if refine else deadline
    enhanced_count = 0
    enhanced_attempts = 0
    timed_out = False
    from optimization.ml_ranker import rank_strategies
    strategies, ml_used = rank_strategies(lorry, boxes, ENHANCED_STRATEGIES) if use_ml else (ENHANCED_STRATEGIES, False)
    for foundation in _foundation_starts(lorry, boxes):
        if perf_counter() >= heuristic_deadline:
            break
        foundation_end = max(p["x"] + p["placed_length"] for p in foundation)
        def foundation_score(candidate, placed, truck, strategy, moments):
            ordinary = _placement_score(candidate, placed, truck, strategy, moments)[0]
            beyond = max(0.0, candidate["x"] + candidate["placed_length"] - foundation_end)
            # Filling a supported upper surface can be preferable to opening
            # a scattered new floor section near the rear gate. Full support
            # and cumulative stack capacity are checked before this score.
            return (ordinary + 2.0*beyond/foundation_end - 0.5*(candidate["z"] > 0),
                    candidate["x"], candidate["y"])
        for scorer in (_placement_score, foundation_score):
            if perf_counter() >= heuristic_deadline:
                break
            candidate = _pack_enhanced_once(
                lorry, boxes, "footprint_first", "contact_first", heuristic_deadline,
                placement_scorer=scorer, initial_placements=foundation,
            )
            if candidate:
                _finalise_deep_loading_sequence(candidate, lorry)
                if validate_plan(candidate, lorry, total_weight, expected_boxes=boxes)[0]:
                    enhanced_count += 1
                    candidates.append((_compactness_score(candidate, lorry), "enhanced-foundation",
                                       "footprint-first", "contact-first", candidate))
    for order_strategy, position_strategy in strategies:
        if perf_counter() >= heuristic_deadline:
            timed_out = True
            break
        enhanced_attempts += 1
        candidate = _pack_enhanced_once(lorry, boxes, order_strategy, position_strategy, heuristic_deadline)
        if candidate is None:
            timed_out = perf_counter() >= heuristic_deadline
            if timed_out:
                break
            continue
        _finalise_deep_loading_sequence(candidate, lorry)
        valid, _ = validate_plan(candidate, lorry, total_weight, expected_boxes=boxes)
        if valid:
            enhanced_count += 1
            candidates.append((_compactness_score(candidate, lorry), "enhanced", order_strategy, position_strategy, candidate))
            # Compare the opposite lateral row direction at the same scale.
            mirrored = [dict(p, y=float(lorry["internal_width"])-p["y"]-p["placed_width"]) for p in candidate]
            mirrored.sort(key=loading_sequence_key)
            for number, p in enumerate(mirrored, 1):
                p["sequence_number"] = number
            if validate_plan(mirrored, lorry, total_weight, expected_boxes=boxes)[0]:
                candidates.append((_compactness_score(mirrored, lorry), "enhanced", order_strategy, position_strategy, mirrored))

    # A finite floor bias supplies a distinct complete candidate when the
    # contact-focused starts stack themselves into a dead end.
    if not enhanced_count and perf_counter() < heuristic_deadline:
        for order_strategy in ("footprint_first", "largest_first"):
            candidate = _pack_enhanced_once(lorry, boxes, order_strategy, "floor_conservative", heuristic_deadline)
            if candidate:
                _finalise_deep_loading_sequence(candidate, lorry)
                if validate_plan(candidate, lorry, total_weight, expected_boxes=boxes)[0]:
                    enhanced_count += 1
                    candidates.append((_compactness_score(candidate, lorry), "enhanced", order_strategy, "floor_conservative", candidate))

    # The original pass is cheap and remains a validated fallback/comparator,
    # but never consumes the enhanced search's reserved time up front.
    for order_strategy, position_strategy in BASELINE_STRATEGIES:
        baseline_attempts += 1
        candidate = _pack_baseline_once(lorry, boxes, order_strategy, position_strategy)
        if candidate:
            _finalise_deep_loading_sequence(candidate, lorry)
            if validate_plan(candidate, lorry, total_weight, expected_boxes=boxes)[0]:
                baseline_placements = candidate
                baseline_score = _compactness_score(candidate, lorry)
                candidates.append((baseline_score, "baseline", order_strategy, position_strategy, candidate))
                break

    if not enhanced_count and perf_counter() < deadline:
        # A historical greedy pass is a comparison/fallback candidate only.
        # It never displaces an enhanced result with a better v7 score.
        for ordering in ("footprint_first", "largest_first"):
            if perf_counter() >= deadline:
                break
            candidate = _pack_enhanced_once(
                lorry, boxes, ordering, "depth_first", deadline,
                placement_scorer=_legacy_fallback_score,
            )
            if candidate:
                _finalise_deep_loading_sequence(candidate, lorry)
                if validate_plan(candidate, lorry, total_weight, expected_boxes=boxes)[0]:
                    candidates.append((_compactness_score(candidate, lorry), "validated-legacy-fallback", ordering, "depth_first", candidate))

    backtracking_stats = {"backtracking_nodes": 0, "backtracking_complete": 0}
    if refine and perf_counter() < deadline:
        from optimization.backtracking import repack
        alternatives, backtracking_stats = repack(
            lorry, boxes, _compactness_score, min(deadline, perf_counter()+1.8))
        for alternative in alternatives:
            candidates.append((_compactness_score(alternative,lorry), "beam-repacking",
                               "adaptive-order", "face-contact", alternative))

    if not candidates:
        if timed_out:
            reason = "The enhanced search reached its time limit and no complete baseline layout passed validation."
        else:
            reason = "No complete safe arrangement was found within the bounded search. Choose a larger lorry or split the orders. This search does not prove that every possible arrangement is impossible."
        return _failure(reason)

    # Open-layer compactness matters, but must not buy an arbitrarily large
    # enclosed cavity. Compare only candidates close to the best cavity result.
    minimum_cavity = min(item[0][1] for item in candidates)
    allowed_cavity = minimum_cavity + max(1500.0, 0.25 * minimum_cavity)
    eligible = [item for item in candidates if item[0][1] <= allowed_cavity + 1e-7]
    score, method, order_strategy, position_strategy, placements = min(eligible, key=lambda item: item[0])
    refinement_stats = {"refinement_trials": 0, "refinement_moves": 0}
    initial_score = score
    if refine and perf_counter() < deadline:
        from optimization.refinement import refine_plan
        refined, refinement_stats = refine_plan(
            placements, lorry, boxes, _compactness_score, min(deadline, perf_counter()+2.0),
            protected_metrics=lambda p,l: (internal_gaps(p)["internal_gap_volume_cm3"],),
        )
        refined_score = _compactness_score(refined, lorry)
        if refined_score < score:
            placements, score = refined, refined_score
            method += "+refined"
    valid, errors = validate_plan(placements, lorry, total_weight, expected_boxes=boxes)
    if not valid:
        return _failure("Independent loading-plan validation failed: " + " ".join(errors), placements=placements)

    used_volume = sum(volume(item["placed_length"], item["placed_width"], item["placed_height"]) for item in placements)
    utilization = utilization_percent(used_volume, lorry_volume)
    weight_utilization = utilization_percent(total_weight, float(lorry["max_weight"]))
    center_x, center_y = center_of_mass_xy(placements)
    elapsed = perf_counter() - started
    cavity_metrics = internal_gaps(placements, include_regions=True)
    logging.getLogger(__name__).info(
        "optimizer=%s ml_inference=%s selected=%s/%s/%s seconds=%.4f internal_gap_cm3=%s layer_clearance_cm2=%s isolated=%s",
        OPTIMIZER_VERSION,
        ml_used, method, order_strategy, position_strategy, elapsed,
        cavity_metrics["internal_gap_volume_cm3"], layer_clearance_area(placements),
        isolated_box_count(placements),
    )
    if method == "baseline" and timed_out:
        message = "Enhanced search reached its time limit; the original baseline layout passed independent validation and was selected."
    elif timed_out:
        message = "Search reached its time limit; the best complete arrangement found passed independent validation."
    else:
        message = "Best complete loading arrangement selected from the validated alternatives."
    if cavity_metrics["internal_gap_volume_cm3"] > 1e-7:
        message += (f" Measured internal clearance: {cavity_metrics['internal_gap_volume_cm3'] / 1000:,.2f} litres. "
                    "Remaining gaps require cargo restraint review; global optimality is not proven.")
    return {
        "success": True,
        "message": message,
        "placements": placements,
        "metrics": {
            **gap_measurements(placements, lorry),
            **refinement_stats,
            **backtracking_stats,
            **cavity_metrics,
            "optimality_proven": False,
            "lateral_face_contact_cm2": lateral_contact(placements),
            "layer_clearance_area_cm2": layer_clearance_area(placements),
            "isolated_box_count": isolated_box_count(placements),
            "pre_refinement_score": initial_score,
            "stacked_box_count": sum(p["z"] > 1e-7 for p in placements),
            "optimizer_version": OPTIMIZER_VERSION,
            "total_boxes": len(placements),
            "lorry_volume": lorry_volume,
            "used_volume": used_volume,
            "remaining_volume": max(lorry_volume - used_volume, 0.0),
            "space_utilization": utilization,
            "weight_utilization": weight_utilization,
            "total_weight": total_weight,
            "remaining_weight_capacity": max(float(lorry["max_weight"]) - total_weight, 0.0),
            "center_of_mass_x": center_x,
            "center_of_mass_y": center_y,
            "optimizer_strategy": f"{method} / {order_strategy.replace('_', '-')} / {position_strategy.replace('_', '-')}",
            "search_method": "trained ridge strategy ranking with validated geometric search" if ml_used else "deterministic multi-start geometric heuristic fallback",
            "ml_inference_used": ml_used,
            "ml_model_version": 1 if ml_used else None,
            "first_search_strategy": list(strategies[0]),
            "baseline_candidate_valid": baseline_placements is not None,
            "baseline_score": baseline_score,
            "selected_score": score,
            "enhanced_candidates_validated": enhanced_count,
            "baseline_strategies_evaluated": baseline_attempts,
            "enhanced_strategies_evaluated": enhanced_attempts,
            "search_timed_out": timed_out,
            "optimization_seconds": elapsed,
            "numpy_metrics_used": True,
        },
    }
