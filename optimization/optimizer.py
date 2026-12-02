"""Bounded multi-start extreme-point packing with independent validation."""
import logging
from math import isfinite
from time import perf_counter

from optimization.constraints import orientations, fully_supported, loading_sequence_key, stack_loads_valid
from optimization.validation import boxes_overlap, inside_lorry, validate_plan
from optimization.scoring import volume, utilization_percent, center_of_mass_xy
from optimization.cavities import (
    internal_gaps, isolated_box_count, lateral_contact, layer_clearance_area,
    layer_gap_measurements,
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

OPTIMIZER_VERSION = "adaptive-alns-layer-repack-v15"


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


def _floor_contact_positions(placements, lorry, dimensions):
    """Floor face alignments shared with the 3D extreme-point search."""
    length, width, _ = dimensions
    xs, ys = {0.0}, {0.0}
    for item in placements:
        xs.update((item["x"], item["x"] + item["placed_length"],
                   item["x"] - length, item["x"] + item["placed_length"] - length))
        ys.update((item["y"], item["y"] + item["placed_width"],
                   item["y"] - width, item["y"] + item["placed_width"] - width))
    return ((x, y, 0.0) for x in xs for y in ys
            if 0 <= x <= float(lorry["internal_length"]) - length + 1e-9
            and 0 <= y <= float(lorry["internal_width"]) - width + 1e-9)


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
    placement = {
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
    if box.get("max_stack_load_kg") is not None:
        placement["max_stack_load_kg"] = float(box["max_stack_load_kg"])
    return placement


def _foundation_starts(lorry, boxes):
    """Try compact floor and safe stack tilings of the largest box group.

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

        # Seed compact, physically supported versions of the same foundation
        # with upper boxes directly over their bases. The previous foundation
        # generator supplied floor-only starts, so the full search had no
        # reliable route to compare a compact supported stack against a long
        # floor row. These are only search seeds: normal geometry, support and
        # cumulative stack-load validation still decides whether each one is
        # legal and whether it improves the complete arrangement.
        max_layers = min(
            len(group),
            int((float(lorry["internal_height"]) + 1e-9) // float(first["height"])),
        )
        for base_count in range(max(1, (len(group) + max_layers - 1) // max_layers),
                                len(group)) if max_layers >= 2 else ():
            if ((base_count + columns - 1) // columns) * length > float(lorry["internal_length"]) + 1e-9:
                continue
            compact = [_make_placement(
                box,
                ((index // columns) * length, (index % columns) * width, 0.0),
                dimensions,
            ) for index, box in enumerate(group[:base_count])]
            feasible = True
            for extra_index, box in enumerate(group[base_count:]):
                base_index = extra_index % base_count
                layer = 1 + extra_index // base_count
                candidate = _make_placement(
                    box,
                    (compact[base_index]["x"], compact[base_index]["y"], layer * float(first["height"])),
                    dimensions,
                )
                if (candidate["z"] + candidate["placed_height"]
                        > float(lorry["internal_height"]) + 1e-9
                        or not fully_supported(candidate, compact)
                        or not stack_loads_valid([*compact, candidate])):
                    feasible = False
                    break
                compact.append(candidate)
            if feasible:
                starts.append(compact)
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


def _stacked_depth_progression_cm(placements, lorry, *, internal_origin):
    """Measure how far stacked layers start from the deepest end, plus their gaps.

    Search coordinates use x=0 at the deep end. Saved/visualization coordinates
    are mirrored, so convert them back before measuring. The result is an
    average per occupied upper layer, in centimetres, and is a tie-breaker only;
    it never outweighs physical feasibility or measured cavities.
    """
    truck_length = float(lorry["internal_length"])
    layers = {}
    for item in placements:
        z = float(item["z"])
        if z <= 1e-7:
            continue
        x = float(item["x"])
        if not internal_origin:
            x = truck_length - x - float(item["placed_length"])
        layers.setdefault(round(z, 6), []).append(
            (x, x + float(item["placed_length"])),
        )
    if not layers:
        return 0.0

    layer_costs = []
    for intervals in layers.values():
        intervals.sort()
        first = intervals[0][0]
        right_edge = intervals[0][1]
        gaps = 0.0
        for start, end in intervals[1:]:
            if start > right_edge:
                gaps += start - right_edge
            right_edge = max(right_edge, end)
        layer_costs.append(first + gaps)
    return sum(layer_costs) / len(layer_costs)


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
    stack_progression_delta = 0.0
    if z > 1e-7:
        same_layer = [p for p in placements if abs(float(p["z"]) - z) <= 1e-7]
        before = _stacked_depth_progression_cm(
            same_layer, lorry, internal_origin=True,
        )
        after = _stacked_depth_progression_cm(
            [*same_layer, candidate], lorry, internal_origin=True,
        )
        stack_progression_delta = (
            after - before
        ) / float(lorry["internal_length"])
    # Different finite weights explore different floor/stack tradeoffs.
    if strategy == "depth_first":
        cost = 1.6*depth + 0.6*envelope_ratio + 0.3*balance_ratio - 0.45*contact_ratio
    elif strategy == "floor_conservative":
        cost = depth + envelope_ratio + 0.3*balance_ratio - 0.8*contact_ratio
    elif strategy == "row_first":
        cost = 1.6*depth + 0.6*envelope_ratio + 0.3*balance_ratio - 0.45*contact_ratio
    elif strategy == "contact_first":
        cost = depth + envelope_ratio + 0.3*balance_ratio - 1.4*contact_ratio
    elif strategy == "section_first":
        cost = 1.25*depth + envelope_ratio + 0.3*balance_ratio - contact_ratio
    else:
        cost = depth + envelope_ratio + 0.3*balance_ratio - 0.8*contact_ratio
    # The only upper-layer cost is how far its occupied section starts from
    # the deepest end; it does not penalize stacking itself.
    cost += 1.5 * stack_progression_delta
    return (round(cost, 9), round(far_x, 6), -round(contact, 6), *tie_breaker)


def _beam_extreme_points(lorry, boxes, order_strategy, position_strategy, deadline,
                         *, initial=None, beam_width=3, order_window=2,
                         placement_scorer=_placement_score,
                         floor_projection_only=False):
    """Bounded beam over legal orientations, supported heights and box order.

    A width-one search is a complete deterministic beam member. Wider beams
    keep alternate early choices so later boxes can repack those decisions.
    Neither search bypasses the independent complete-plan validator.
    """
    ordered = _ordered_boxes(boxes, order_strategy)
    seed = [dict(p) for p in (initial or [])]
    seeded = {(p["order_id"], p["box_profile_id"], p["box_instance"]) for p in seed}
    pending = tuple(i for i, b in enumerate(ordered)
                    if (int(b["order_id"]), int(b["box_profile_id"]),
                        int(b["box_instance"])) not in seeded)
    beam = [(seed, pending, 0.0)]
    visited = 0
    for _ in range(len(pending)):
        children = []
        for placed, remaining, path_cost in beam:
            moments = {
                "weight": sum(float(p["loaded_weight"]) for p in placed),
                "x_moment": sum((p["x"] + p["placed_length"] / 2) * p["loaded_weight"] for p in placed),
                "y_moment": sum((p["y"] + p["placed_width"] / 2) * p["loaded_weight"] for p in placed),
                "far_x": max((p["x"] + p["placed_length"] for p in placed), default=0.0),
                "far_y": max((p["y"] + p["placed_width"] for p in placed), default=0.0),
                "far_z": max((p["z"] + p["placed_height"] for p in placed), default=0.0),
            }
            shapes = set()
            for index in remaining:
                box = ordered[index]
                shape = tuple(float(box[k]) for k in ("length", "width", "height", "loaded_weight"))
                if shape in shapes:
                    continue
                shapes.add(shape)
                if len(shapes) > order_window:
                    break
                choices = []
                for dimensions in orientations(box["length"], box["width"], box["height"]):
                    points = set(_candidate_positions(placed, position_strategy))
                    projected = _surface_contact_positions(placed, lorry, dimensions)
                    points.update(point for point in projected
                                  if not floor_projection_only or point[2] == 0.0)
                    for position in sorted(points, key=lambda value: (value[2], value[0], value[1])):
                        if perf_counter() >= deadline:
                            return [], visited
                        candidate = _make_placement(box, position, dimensions)
                        if (not inside_lorry(candidate, lorry)
                                or any(boxes_overlap(candidate, p) for p in placed)
                                or not fully_supported(candidate, placed)
                                or not stack_loads_valid([*placed, candidate])):
                            continue
                        visited += 1
                        quality = placement_scorer(candidate, placed, lorry,
                                                   position_strategy, moments)
                        choices.append((quality, candidate))
                for quality, candidate in sorted(choices, key=lambda item: item[0])[:max(beam_width, 1)]:
                    rest = tuple(i for i in remaining if i != index)
                    # Keep the local placement score as the beam's path cost.
                    # Complete arrangements are rescored with exact 3D gaps.
                    children.append((path_cost + quality[0], [*placed, candidate], rest))
        if not children:
            return [], visited
        children.sort(key=lambda item: item[0])
        beam = []
        seen = set()
        for cost, placed, remaining in children:
            geometry = tuple(sorted((p["x"], p["y"], p["z"], p["placed_length"],
                                     p["placed_width"], p["placed_height"], p["loaded_weight"])
                                    for p in placed))
            signature = geometry, remaining
            if signature in seen:
                continue
            seen.add(signature)
            beam.append((placed, remaining, cost))
            if len(beam) >= beam_width:
                break
    return [placed for placed, remaining, _ in beam if not remaining], visited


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
    layer_gaps = layer_gap_measurements(placements)
    isolated_count = isolated_box_count(placements)
    contact_area = lateral_contact(placements)
    clearance_ratio = clearance_area / max(total_footprint, 1e-9)
    isolated_ratio = isolated_count / max(len(placements), 1)
    contact_ratio = min(1.0, 2 * contact_area / max(vertical_surface_area, 1e-9))
    depth_ratio = far_x / max(float(lorry["internal_length"]), 1e-9)
    stacked_depth_progression = _stacked_depth_progression_cm(
        placements, lorry, internal_origin=False,
    )
    compactness_cost = (
        3.0 * clearance_ratio
        + depth_ratio
        + 1.5 * isolated_ratio
        - 0.5 * contact_ratio
        + 0.5 * stacked_depth_progression / max(float(lorry["internal_length"]), 1e-9)
    )
    gap_volume = internal_gaps(placements)["internal_gap_volume_cm3"]
    mean_height = sum(float(p["placed_height"]) for p in placements) / len(placements)
    # Compare cavities and open layer clearance in common volume units. The
    # established ordering is retained so a new tie-break cannot regress known
    # validated layouts; layer-specific measurements now consistently break
    # otherwise equal scores in the main search, ALNS and refinement.
    combined_gap = gap_volume + 0.25 * clearance_area * mean_height
    return (round(combined_gap, 6), gap_volume,
            round(compactness_cost, 9), round(clearance_area,6), isolated_count,
            -contact_area, round(far_x,6),
            round(stacked_depth_progression, 6),
            round(far_x*far_y,6), round(far_z,6), round(balance,6),
            layer_gaps["total_layer_gap_area_cm2"],
            layer_gaps["layer_gap_fragment_count"],
            layer_gaps["stacked_layer_gap_area_cm2"],
            layer_gaps["floor_layer_gap_area_cm2"])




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


def generate_plan(lorry, boxes, *, time_limit_seconds=9.5, use_ml=True, refine=True,
                  search_variant=0):
    """Select a fully validated plan from bounded extreme-point beam searches."""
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
    search_budget = min(max(float(time_limit_seconds), 0.0), 9.5)
    deadline = started + search_budget
    # Give the established full 3D search enough time to produce a complete
    # validated candidate before bounded ALNS and local refinement run.
    large_neighborhood = len(boxes) > 20
    alns_budget = min(2.0 if large_neighborhood else 0.75, search_budget * 0.21)
    refinement_budget = min(0.5, search_budget * 0.05) if refine else 0.0
    heuristic_deadline = max(started, deadline - alns_budget - refinement_budget)
    initial_search_started = perf_counter()
    enhanced_count = 0
    enhanced_attempts = 0
    visited_nodes = 0
    timed_out = False
    from optimization.ml_ranker import rank_strategies
    strategies, ml_used = rank_strategies(lorry, boxes, ENHANCED_STRATEGIES) if use_ml else (ENHANCED_STRATEGIES, False)
    if search_variant:
        shift = int(search_variant) % len(strategies)
        strategies = (*strategies[shift:], *strategies[:shift])
    def retain(alternatives, method, ordering, positioning):
        nonlocal enhanced_count
        for layout in alternatives:
            candidate = [dict(p) for p in layout]
            _finalise_deep_loading_sequence(candidate, lorry)
            if validate_plan(candidate, lorry, total_weight, expected_boxes=boxes)[0]:
                enhanced_count += 1
                candidates.append((_compactness_score(candidate, lorry), method,
                                   ordering, positioning, candidate))

    foundations = _foundation_starts(lorry, boxes)
    if search_variant and foundations:
        shift = int(search_variant) % len(foundations)
        foundations = foundations[shift:] + foundations[:shift]
    def foundation_score(candidate, placed, truck, strategy, moments):
        ordinary = _placement_score(candidate, placed, truck, strategy, moments)[0]
        foundation_end = max((p["x"] + p["placed_length"] for p in placed), default=0.0)
        beyond = max(0.0, candidate["x"] + candidate["placed_length"] - foundation_end)
        # Prefer completing a supported deep section before opening a new
        # section at the gate. The score does not penalize stacking itself;
        # physical support and cumulative ratings are checked before ranking.
        progression = beyond / max(foundation_end, 1.0)
        return (ordinary + 2.0 * progression - 0.5 * (candidate["z"] > 0),
                candidate["x"], candidate["y"])

    for foundation in foundations:
        if perf_counter() >= heuristic_deadline:
            break
        enhanced_attempts += 1
        alternatives, nodes = _beam_extreme_points(
            lorry, boxes, "footprint_first", "contact_first", heuristic_deadline,
            placement_scorer=_placement_score, initial=foundation,
            beam_width=1, order_window=1,
        )
        visited_nodes += nodes
        retain(alternatives, "extreme-point-foundation", "footprint-first", "contact-first")
    # Wider beam changes early order/orientation decisions rather than merely
    # replaying the same completed arrangement.
    for seed in [[], *foundations[:2]]:
        if perf_counter() >= heuristic_deadline:
            break
        enhanced_attempts += 1
        alternatives, nodes = _beam_extreme_points(
            lorry, boxes, "footprint_first", "contact_first", heuristic_deadline,
            initial=seed, beam_width=3, order_window=2,
        )
        visited_nodes += nodes
        retain(alternatives, "extreme-point-beam", "adaptive-order", "contact-first")

    # A second foundation pass scores supported stacking with deep-section
    # progression so upper layers grow from the deepest eligible face toward
    # the gate instead of starting a scattered rear section.
    for foundation in foundations:
        if perf_counter() >= heuristic_deadline:
            break
        foundation_end = max(p["x"] + p["placed_length"] for p in foundation)
        def foundation_score(candidate, placed, truck, strategy, moments):
            ordinary = _placement_score(candidate, placed, truck, strategy, moments)[0]
            beyond = max(0.0, candidate["x"] + candidate["placed_length"] - foundation_end)
            progression = beyond / max(foundation_end, 1.0)
            return (ordinary + 2.0 * progression - 0.5 * (candidate["z"] > 0),
                    candidate["x"], candidate["y"])
        enhanced_attempts += 1
        alternatives, nodes = _beam_extreme_points(
            lorry, boxes, "footprint_first", "contact_first", heuristic_deadline,
            initial=foundation, beam_width=1, order_window=1,
            placement_scorer=foundation_score,
        )
        visited_nodes += nodes
        retain(alternatives, "extreme-point-deep-layer", "footprint-first", "deep-section")

    for order_strategy, position_strategy in strategies:
        if perf_counter() >= heuristic_deadline:
            timed_out = True
            break
        enhanced_attempts += 1
        alternatives, nodes = _beam_extreme_points(
            lorry, boxes, order_strategy, position_strategy, heuristic_deadline,
            beam_width=1, order_window=1,
        )
        visited_nodes += nodes
        retain(alternatives, "extreme-point-start", order_strategy, position_strategy)

    initial_search_seconds = perf_counter() - initial_search_started
    backtracking_stats = {"backtracking_nodes": visited_nodes,
                          "backtracking_complete": enhanced_count}

    if not candidates and perf_counter() < deadline:
        # A tight truck may need a different beam objective before the
        # compactness starts can produce any complete candidate.
        def feasibility_score(candidate, placed, truck, strategy, moments):
            x, y, z = candidate["x"], candidate["y"], candidate["z"]
            far_x = max(moments["far_x"], x + candidate["placed_length"])
            far_y = max(moments["far_y"], y + candidate["placed_width"])
            far_z = max(moments["far_z"], z + candidate["placed_height"])
            contact = _contact_area(candidate, placed)
            envelope = far_x * far_y * far_z
            weight = moments["weight"] + candidate["loaded_weight"]
            center_x = (moments["x_moment"] + (x + candidate["placed_length"] / 2) * candidate["loaded_weight"]) / weight
            center_y = (moments["y_moment"] + (y + candidate["placed_width"] / 2) * candidate["loaded_weight"]) / weight
            balance = abs(center_x - float(truck["internal_length"]) / 2) + abs(center_y - float(truck["internal_width"]) / 2)
            return (round(z, 6), round(envelope, 6), round(balance, 6), -round(contact, 6), y, x)
        for order_strategy, position_strategy in strategies:
            if perf_counter() >= deadline:
                timed_out = True
                break
            enhanced_attempts += 1
            alternatives, nodes = _beam_extreme_points(
                lorry, boxes, order_strategy, position_strategy, deadline,
                beam_width=1, order_window=1, placement_scorer=feasibility_score,
                floor_projection_only=True,
            )
            visited_nodes += nodes
            retain(alternatives, "extreme-point-feasibility", order_strategy,
                   position_strategy)
    if not candidates:
        if perf_counter() >= deadline:
            reason = "The bounded search reached its time limit before finding a complete safe arrangement."
        else:
            reason = "No complete safe arrangement was found within the bounded search. Choose a larger lorry or split the orders. This search does not prove that every possible arrangement is impossible."
        return _failure(reason)

    # Open-layer compactness matters, but must not buy an arbitrarily large
    # enclosed cavity. Compare only candidates close to the best cavity result.
    minimum_cavity = min(item[0][1] for item in candidates)
    allowed_cavity = minimum_cavity + max(1500.0, 0.25 * minimum_cavity)
    eligible = [item for item in candidates if item[0][1] <= allowed_cavity + 1e-7]
    score, method, order_strategy, position_strategy, placements = min(eligible, key=lambda item: item[0])
    initial_valid_score = score
    alns_started = perf_counter()
    alns_stats = {
        "alns_iterations": 0,
        "alns_repair_nodes": 0,
        "alns_valid_candidates": 0,
        "alns_best_updates": 0,
    }
    # ALNS is part of every normal generation, even when optional legacy local
    # refinement is disabled. Destroying complete supported neighborhoods and
    # repairing them through the existing 0/90-degree, all-layer placement
    # engine gives the search a way to reconsider previous coordinates.
    try:
        from optimization.refinement import adaptive_large_neighborhood_search

        # All search phases must compare complete layouts using the same
        # physical objective. A former ALNS-only tuple used different indexes
        # and units than _compactness_score, so its result could be accepted
        # and then incorrectly compared with refinement using that other tuple.
        adaptive_score = _compactness_score

        alns_deadline = max(perf_counter(), deadline - refinement_budget)
        alns_placements, alns_stats = adaptive_large_neighborhood_search(
            placements, lorry, boxes, adaptive_score, alns_deadline,
            max_iterations=12,
            max_candidate_seconds=0.45 if len(boxes) <= 20 else 0.55,
        )
        alns_score = adaptive_score(alns_placements, lorry)
        baseline_alns_score = adaptive_score(placements, lorry)
        if (alns_score < baseline_alns_score
                and validate_plan(alns_placements, lorry, total_weight,
                                  expected_boxes=boxes)[0]):
            placements, score = alns_placements, alns_score
            method += "+alns-repacked"
    except Exception as exc:
        # The already-selected seed remains independently validated. A failed
        # optional neighborhood repair must never discard that safe plan.
        logging.getLogger(__name__).warning("ALNS repacking skipped: %s", exc)
    alns_seconds = perf_counter() - alns_started
    refinement_stats = {"refinement_trials": 0, "refinement_moves": 0}
    initial_score = score
    if refine and perf_counter() < deadline:
        from optimization.refinement import refine_plan
        refined, refinement_stats = refine_plan(
            placements, lorry, boxes, _compactness_score, deadline,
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
    timed_out = perf_counter() >= deadline
    cavity_metrics = internal_gaps(placements, include_regions=True)
    logging.getLogger(__name__).info(
        "optimizer=%s ml_inference=%s selected=%s/%s/%s seconds=%.4f internal_gap_cm3=%s layer_clearance_cm2=%s isolated=%s",
        OPTIMIZER_VERSION,
        ml_used, method, order_strategy, position_strategy, elapsed,
        cavity_metrics["internal_gap_volume_cm3"], layer_clearance_area(placements),
        isolated_box_count(placements),
    )
    if timed_out:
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
            **layer_gap_measurements(placements),
            **refinement_stats,
            **backtracking_stats,
            **alns_stats,
            **cavity_metrics,
            "optimality_proven": False,
            "lateral_face_contact_cm2": lateral_contact(placements),
            "layer_clearance_area_cm2": layer_clearance_area(placements),
            "isolated_box_count": isolated_box_count(placements),
            "pre_refinement_score": initial_score,
            "pre_alns_score": initial_valid_score,
            "initial_search_seconds": round(initial_search_seconds, 6),
            "alns_seconds": round(alns_seconds, 6),
            "stacked_box_count": sum(p["z"] > 1e-7 for p in placements),
            "stacked_depth_progression_cm": _stacked_depth_progression_cm(
                placements, lorry, internal_origin=False,
            ),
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
            "search_method": (
                "trained strategy ranking + bounded ALNS destroy-and-repair + validated extreme-point beam search"
                if ml_used else
                "deterministic multi-start extreme-point beam search + bounded ALNS destroy-and-repair"
            ),
            "ml_inference_used": ml_used,
            "ml_model_version": 1 if ml_used else None,
            "first_search_strategy": list(strategies[0]),
            "selected_score": score,
            "enhanced_candidates_validated": enhanced_count,
            "enhanced_strategies_evaluated": enhanced_attempts,
            "search_timed_out": timed_out,
            "optimization_seconds": elapsed,
            "numpy_metrics_used": True,
        },
    }
