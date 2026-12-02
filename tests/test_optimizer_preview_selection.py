from copy import deepcopy

from optimization.optimizer import OPTIMIZER_VERSION
from services.optimization_service import improved_preview


def preview(score=100.0, gap=10.0, x=0.0):
    box = {
        "order_id": 1,
        "box_profile_id": 2,
        "box_instance": 1,
        "length": 50.0,
        "width": 40.0,
        "height": 30.0,
        "loaded_weight": 20.0,
    }
    return {
        "success": True,
        "input_fingerprint": "same-orders-and-geometry",
        "lorry": {
            "internal_length": 100.0,
            "internal_width": 100.0,
            "internal_height": 100.0,
            "max_weight": 1000.0,
        },
        "expected_boxes": [box],
        "placements": [{
            "order_id": 1,
            "box_profile_id": 2,
            "box_instance": 1,
            "x": x,
            "y": 0.0,
            "z": 0.0,
            "placed_length": 50.0,
            "placed_width": 40.0,
            "placed_height": 30.0,
            "loaded_weight": 20.0,
            "orientation": "50 x 40 x 30",
            "sequence_number": 1,
        }],
        "metrics": {
            "optimizer_version": OPTIMIZER_VERSION,
            "selected_score": (score, gap),
            "internal_gap_volume_cm3": gap,
            "occupied_length_cm": 50.0,
        },
    }


def test_regenerate_keeps_identical_worse_invalid_and_stale_preview():
    current = preview()
    assert not improved_preview(current, deepcopy(current))

    worse = preview(score=101, x=1)
    assert not improved_preview(current, worse)

    more_gap = preview(score=90, gap=11, x=1)
    assert not improved_preview(current, more_gap)

    invalid = preview(score=90, gap=1, x=100)
    assert not improved_preview(current, invalid)

    failed = preview(score=90, x=1)
    failed["success"] = False
    assert not improved_preview(current, failed)

    stale = preview(score=90, x=1)
    stale["input_fingerprint"] = "changed"
    assert not improved_preview(current, stale)


def test_regenerate_accepts_distinct_improved_valid_preview():
    current = preview()
    candidate = preview(score=90, gap=5, x=1)
    assert improved_preview(current, candidate)


def test_regenerate_does_not_count_identical_box_identity_swap_as_geometry_change():
    current = preview()
    second = deepcopy(current["placements"][0])
    second["box_instance"] = 2
    current["expected_boxes"].append({
        "order_id": 1,
        "box_profile_id": 2,
        "box_instance": 2,
        "length": 50.0,
        "width": 40.0,
        "height": 30.0,
        "loaded_weight": 20.0,
    })
    current["placements"].append(second)
    current["placements"][0]["x"] = 50.0
    current["placements"][1]["sequence_number"] = 2

    candidate = deepcopy(current)
    candidate["placements"][0]["x"] = 0.0
    candidate["placements"][0]["sequence_number"] = 2
    candidate["placements"][1]["x"] = 50.0
    candidate["placements"][1]["sequence_number"] = 1
    candidate["placements"].sort(key=lambda row: row["sequence_number"])
    candidate["metrics"]["selected_score"] = (1.0, 0.0)
    candidate["metrics"]["internal_gap_volume_cm3"] = 0.0
    assert not improved_preview(current, candidate)
