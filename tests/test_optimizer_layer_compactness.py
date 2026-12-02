import pytest

from optimization.cavities import isolated_box_count, layer_clearance_area
from optimization.constraints import loading_sequence_key
from optimization.optimizer import _compactness_score, _make_placement, _surface_contact_positions, generate_plan
from optimization.validation import validate_plan


def _h1_case():
    lorry = {
        "plate_number": "H1",
        "internal_length": 200.0,
        "internal_width": 120.0,
        "internal_height": 120.0,
        "max_weight": 1000.0,
    }
    boxes = [
        {"order_id": 10, "box_profile_id": 2, "box_instance": i,
         "length": 67.5, "width": 40.5, "height": 36.0, "loaded_weight": 50.0}
        for i in range(1, 9)
    ]
    boxes.extend(
        {"order_id": 10, "box_profile_id": 8, "box_instance": i,
         "length": 30.0, "width": 35.0, "height": 35.0, "loaded_weight": 20.0}
        for i in (9, 10)
    )
    # Reproduce the saved H1 plan #7 geometry from before compaction. Four
    # large boxes were stacked and the two small boxes filled the gate edge.
    coords = [
        (132.5, 0.0, 0.0), (132.5, 40.5, 0.0),
        (132.5, 0.0, 36.0), (132.5, 40.5, 36.0),
        (65.0, 0.0, 0.0), (65.0, 40.5, 0.0),
        (65.0, 0.0, 36.0), (65.0, 40.5, 36.0),
        (35.0, 0.0, 0.0), (5.0, 0.0, 0.0),
    ]
    saved = []
    for box, (x, y, z) in zip(boxes, coords):
        dims = (box["length"], box["width"], box["height"])
        p = _make_placement(box, (x, y, z), dims)
        saved.append(p)
    saved.sort(key=loading_sequence_key)
    for sequence, placement in enumerate(saved, 1):
        placement["sequence_number"] = sequence
    return lorry, boxes, saved


def test_layer_clearance_and_isolated_boxes_measure_open_gaps():
    a = {"x": 0, "y": 0, "z": 0, "placed_length": 10, "placed_width": 10,
         "placed_height": 10, "loaded_weight": 1}
    b = {**a, "x": 15}
    touching = {**a, "x": 10}
    assert layer_clearance_area([a, touching]) == 0
    assert layer_clearance_area([a, b]) == 50
    assert isolated_box_count([a, touching]) == 0
    assert isolated_box_count([a, b]) == 2


def test_extreme_points_cover_floor_and_supported_upper_surface():
    lorry = dict(internal_length=100, internal_width=100, internal_height=100)
    base = dict(x=0.0, y=0.0, z=0.0, placed_length=40.0,
                placed_width=40.0, placed_height=30.0)
    points = set(_surface_contact_positions([base], lorry, (20.0, 20.0, 20.0)))
    assert (0.0, 0.0, 0.0) in points
    assert (0.0, 0.0, 30.0) in points
    assert (40.0, 0.0, 0.0) in points
    assert (40.0, 0.0, 30.0) not in points


def test_validated_fallback_prevents_gap_regression_when_new_greedy_starts_fail():
    from scripts.train_strategy_model import scenario
    lorry, boxes = scenario(15)
    result = generate_plan(lorry, boxes, time_limit_seconds=8)
    assert result["success"]
    assert validate_plan(result["placements"], lorry,
                         sum(box["loaded_weight"] for box in boxes),
                         expected_boxes=boxes)[0]
    assert len(result["placements"]) == len(boxes)
    assert result["metrics"]["internal_gap_volume_cm3"] <= 1500


def test_repeated_large_boxes_anchor_gap_free_deep_end_arrangement():
    lorry = dict(internal_length=320, internal_width=160,
                 internal_height=140, max_weight=3000)
    specs = [(100, 80, 42, 120, 4), (60, 50, 36, 60, 3),
             (45, 35, 28, 25, 8), (30, 25, 22, 10, 10)]
    boxes = []
    for profile, (length, width, height, weight, count) in enumerate(specs, 1):
        for _ in range(count):
            boxes.append(dict(order_id=1, box_profile_id=profile,
                              box_instance=len(boxes) + 1, length=length,
                              width=width, height=height, loaded_weight=weight))
    result = generate_plan(lorry, boxes)
    assert result["success"], result["message"]
    placements = result["placements"]
    assert validate_plan(placements, lorry, sum(b["loaded_weight"] for b in boxes),
                         expected_boxes=boxes)[0]
    assert len(placements) == len(boxes)
    large = [p for p in placements if p["box_profile_id"] == 1]
    # Keep a large-box floor foundation; a fully supported large box may be
    # raised when the independently scored complete arrangement benefits.
    assert len(large) == 4 and any(p["z"] == 0 for p in large)
    assert all(
        (p["placed_length"], p["placed_width"]) in {(100.0, 80.0), (80.0, 100.0)}
        for p in large
    )
    assert result["metrics"]["internal_gap_volume_cm3"] == 0
    assert result["metrics"]["isolated_box_count"] == 0
    assert result["metrics"]["layer_clearance_area_cm2"] <= 5000
    raised = [p for p in placements if p["z"] > 0]
    assert raised
    deepest_raised_start = min(
        lorry["internal_length"] - p["x"] - p["placed_length"] for p in raised
    )
    assert deepest_raised_start == pytest.approx(0)
    assert result["metrics"]["optimization_seconds"] < 10


def test_current_mixed_box_dimensions_reduce_enclosed_clearance_for_two_lorry_sizes():
    """Regression for the unsaved preview's four real template dimensions.

    Counts match two eligible orders, but the fixture is independent of the
    live database and never modifies saved plans.
    """
    specs = [(100, 82, 48, 100, 4), (71.5, 43.5, 46.5, 75, 3),
             (68, 38, 37.5, 50, 7), (43, 30, 33, 25, 11)]
    boxes = []
    for profile, (length, width, height, weight, count) in enumerate(specs, 1):
        for _ in range(count):
            boxes.append(dict(order_id=1, box_profile_id=profile,
                              box_instance=len(boxes) + 1, length=length,
                              width=width, height=height, loaded_weight=weight))
    for length, width, height, max_weight, maximum_gap in (
        (472.4, 192, 189, 2000, 10000),
        (500, 210, 200, 3000, 20000),
    ):
        lorry = dict(internal_length=length, internal_width=width,
                     internal_height=height, max_weight=max_weight)
        result = generate_plan(lorry, boxes, use_ml=False)
        assert result["success"], result["message"]
        assert validate_plan(result["placements"], lorry,
                             sum(b["loaded_weight"] for b in boxes),
                             expected_boxes=boxes)[0]
        assert result["metrics"]["internal_gap_volume_cm3"] < maximum_gap
        if length == 472.4:
            # The validated v8 arrangement on these same dimensions had
            # 8,023.25 cm² layer clearance and 448 cm occupied depth.
            assert result["metrics"]["layer_clearance_area_cm2"] < 8023.25
            assert result["metrics"]["occupied_length_cm"] < 448.0


def test_h1_saved_plan_repack_reduces_clearance_and_stacking_safely():
    lorry, boxes, saved = _h1_case()
    assert validate_plan(saved, lorry, 440.0, expected_boxes=boxes)[0]

    result = generate_plan(lorry, boxes)
    assert result["success"], result["message"]
    placements = result["placements"]
    assert validate_plan(placements, lorry, 440.0, expected_boxes=boxes)[0]
    assert len(placements) == len(boxes)
    assert result["metrics"]["layer_clearance_area_cm2"] < layer_clearance_area(saved)
    # Safe stacking may shorten the occupied cargo length and upper-layer
    # clearance; it is no longer rejected solely for raising more boxes.
    assert result["metrics"]["occupied_length_cm"] < max(p["x"] + p["placed_length"] for p in saved) - min(p["x"] for p in saved)
    assert _compactness_score(placements, lorry) < _compactness_score(saved, lorry)


def test_vrc6228_saved_plan_repack_closes_cavity_and_reduces_depth():
    lorry = {
        "plate_number": "VRC6228",
        "internal_length": 290.0,
        "internal_width": 160.0,
        "internal_height": 160.0,
        "max_weight": 1000.0,
    }
    specs = [
        (4, 1, 82.5, 50.0, 41.0, 100.0),
        (3, 2, 72.0, 48.5, 38.5, 75.0),
        (1, 3, 51.0, 34.5, 34.0, 35.0),
        (1, 4, 51.0, 34.5, 34.0, 35.0),
        (1, 5, 51.0, 34.5, 34.0, 35.0),
        (8, 6, 30.0, 35.0, 35.0, 20.0),
    ]
    boxes = [
        {"order_id": 17, "box_profile_id": profile, "box_instance": instance,
         "length": length, "width": width, "height": height, "loaded_weight": weight}
        for profile, instance, length, width, height, weight in specs
    ]
    saved_positions = [
        (207.5, 0.0, 0.0, 82.5, 50.0, 41.0),
        (135.5, 0.0, 0.0, 72.0, 48.5, 38.5),
        (101.0, 0.0, 0.0, 34.5, 51.0, 34.0),
        (66.5, 0.0, 0.0, 34.5, 51.0, 34.0),
        (32.0, 0.0, 0.0, 34.5, 51.0, 34.0),
        (2.0, 0.0, 0.0, 30.0, 35.0, 35.0),
    ]
    saved = [
        _make_placement(box, (x, y, z), (length, width, height))
        for box, (x, y, z, length, width, height) in zip(boxes, saved_positions)
    ]
    saved.sort(key=loading_sequence_key)
    for sequence, placement in enumerate(saved, 1):
        placement["sequence_number"] = sequence
    assert validate_plan(saved, lorry, 300.0, expected_boxes=boxes)[0]

    result = generate_plan(lorry, boxes)
    assert result["success"], result["message"]
    placements = result["placements"]
    assert validate_plan(placements, lorry, 300.0, expected_boxes=boxes)[0]
    assert result["metrics"]["internal_gap_volume_cm3"] < 7294.5
    assert result["metrics"]["occupied_length_cm"] < 288.0
    assert result["metrics"]["lateral_face_contact_cm2"] > 8174.25
    assert result["metrics"]["isolated_box_count"] == 0
    assert result["metrics"]["optimization_seconds"] < 10.0

