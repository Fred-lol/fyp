from time import perf_counter
from optimization.constraints import loading_sequence_key

from optimization.cavities import layer_gap_measurements
from optimization.optimizer import (
    OPTIMIZER_VERSION, _compactness_score, _finalise_deep_loading_sequence,
    _foundation_starts, _make_placement, generate_plan,
)
from optimization.refinement import (
    _empty_space_corner_positions, _empty_spaces_after, _maximal_space_repair,
    adaptive_large_neighborhood_search,
)
from optimization.validation import validate_plan


def _box(instance):
    return {
        "order_id": 1,
        "box_profile_id": 50,
        "box_instance": instance,
        "box_name": "50L Insulated Box",
        "capacity_litre": 50,
        "length": 60.0,
        "width": 40.0,
        "height": 25.0,
        "loaded_weight": 20.0,
    }


def test_alns_repacking_reduces_a_known_internal_cavity_and_revalidates():
    lorry = {
        "internal_length": 120.0,
        "internal_width": 80.0,
        "internal_height": 50.0,
        "max_weight": 500.0,
    }
    boxes = [_box(1), _box(2)]
    # A valid but scattered diagonal placement leaves an avoidable central gap.
    initial = [
        _make_placement(boxes[0], (0.0, 0.0, 0.0), (60.0, 40.0, 25.0)),
        _make_placement(boxes[1], (60.0, 40.0, 0.0), (60.0, 40.0, 25.0)),
    ]
    initial.sort(key=loading_sequence_key)
    for index, placement in enumerate(initial, 1):
        placement["sequence_number"] = index
    assert validate_plan(initial, lorry, 40.0, expected_boxes=boxes)[0]

    before = _compactness_score(initial, lorry)
    best, stats = adaptive_large_neighborhood_search(
        initial, lorry, boxes, _compactness_score, perf_counter() + 2.0,
        max_iterations=6, max_candidate_seconds=0.3,
    )

    assert validate_plan(best, lorry, 40.0, expected_boxes=boxes)[0]
    assert _compactness_score(best, lorry) < before
    assert stats["alns_iterations"] > 0
    assert stats["alns_valid_candidates"] > 0
    assert len(best) == len(boxes)


def test_layer_gap_measurements_report_floor_and_stacked_clearance_separately():
    base = {
        "x": 0.0, "y": 0.0, "z": 0.0,
        "placed_length": 100.0, "placed_width": 100.0,
        "placed_height": 30.0, "loaded_weight": 100.0,
    }
    upper_a = {
        "x": 0.0, "y": 0.0, "z": 30.0,
        "placed_length": 50.0, "placed_width": 50.0,
        "placed_height": 20.0, "loaded_weight": 20.0,
    }
    upper_b = {**upper_a, "x": 50.0, "y": 50.0}

    measured = layer_gap_measurements([base, upper_a, upper_b])

    assert measured["floor_layer_gap_area_cm2"] == 0.0
    assert measured["stacked_layer_gap_area_cm2"] == 5000.0
    assert measured["layer_gap_areas"] == [
        {"bottom_height_cm": 0.0, "layer": "floor", "gap_area_cm2": 0.0,
         "gap_fragments": 0, "largest_continuous_gap_cm2": 0.0},
        {"bottom_height_cm": 30.0, "layer": "stacked", "gap_area_cm2": 5000.0,
         "gap_fragments": 2, "largest_continuous_gap_cm2": 2500.0},
    ]


def test_maximal_empty_spaces_retain_gap_fill_spanning_partition_seams():
    lorry = {
        "internal_length": 100.0, "internal_width": 100.0,
        "internal_height": 40.0, "max_weight": 500.0,
    }
    obstacle_box = {**_box(1), "length": 20.0, "width": 20.0,
                    "height": 40.0, "loaded_weight": 20.0}
    fill_box = {**_box(2), "length": 60.0, "width": 40.0,
                "height": 40.0, "loaded_weight": 10.0}
    obstacle = _make_placement(obstacle_box, (40.0, 40.0, 0.0),
                               (20.0, 20.0, 40.0))

    spaces = _empty_spaces_after([obstacle], lorry)
    # The 60 x 40 floor opening is real and spans two disjoint partition
    # pieces; maximal-space splitting must preserve it as one candidate.
    assert any(space[:3] == (0.0, 0.0, 0.0)
               and space[3:] == (100.0, 40.0, 40.0) for space in spaces)
    repaired = _maximal_space_repair(
        [obstacle], [fill_box], lorry, "footprint_first", "best_fit",
        perf_counter() + 1.0,
    )
    assert repaired is not None
    assert any(p["box_instance"] == 2 and p["x"] == 0.0 and p["y"] == 0.0
               for p in repaired)
    _finalise_deep_loading_sequence(repaired, lorry)
    assert validate_plan(repaired, lorry, 30.0,
                         expected_boxes=[obstacle_box, fill_box])[0]


def test_empty_space_repair_evaluates_all_cuboid_corners():
    positions = _empty_space_corner_positions(
        (10.0, 20.0, 30.0, 100.0, 80.0, 60.0), (40.0, 30.0, 20.0),
    )
    assert set(positions) == {
        (10.0, 20.0, 30.0), (70.0, 20.0, 30.0),
        (10.0, 70.0, 30.0), (70.0, 70.0, 30.0),
        (10.0, 20.0, 70.0), (70.0, 20.0, 70.0),
        (10.0, 70.0, 70.0), (70.0, 70.0, 70.0),
    }
    assert _empty_space_corner_positions((0, 0, 0, 30, 30, 20), (31, 20, 20)) == ()


def test_foundation_starts_include_independently_validated_safe_stack_option():
    lorry = {
        "internal_length": 200.0, "internal_width": 180.0,
        "internal_height": 120.0, "max_weight": 1000.0,
    }
    boxes = [
        {**_box(index), "box_profile_id": 10, "length": 80.0,
         "width": 60.0, "height": 40.0, "loaded_weight": 50.0}
        for index in range(1, 5)
    ]
    starts = _foundation_starts(lorry, boxes)
    stacked = [start for start in starts if any(item["z"] > 0 for item in start)]
    assert stacked
    valid_stacked = []
    for start in stacked:
        candidate = [dict(item) for item in start]
        _finalise_deep_loading_sequence(candidate, lorry)
        if len(candidate) == len(boxes) and validate_plan(
                candidate, lorry, 200.0, expected_boxes=boxes)[0]:
            valid_stacked.append(candidate)
    assert any(sum(item["z"] > 0 for item in start) == 2
               for start in valid_stacked)


def test_generate_plan_reports_adaptive_search_and_independent_layers():
    lorry = {
        "internal_length": 120.0,
        "internal_width": 80.0,
        "internal_height": 50.0,
        "max_weight": 500.0,
    }
    boxes = [_box(1), _box(2)]
    result = generate_plan(lorry, boxes, time_limit_seconds=3.0, use_ml=False)

    assert result["success"], result["message"]
    assert result["metrics"]["alns_iterations"] > 0
    assert result["metrics"]["optimizer_version"] == OPTIMIZER_VERSION
    assert result["metrics"]["floor_layer_gap_area_cm2"] >= 0.0
    assert result["metrics"]["stacked_layer_gap_area_cm2"] >= 0.0
    assert validate_plan(result["placements"], lorry, 40.0, expected_boxes=boxes)[0]
