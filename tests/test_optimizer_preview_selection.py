from copy import deepcopy

from optimization.optimizer import OPTIMIZER_VERSION
from services.optimization_service import improved_preview


def preview(score=100.0, gap=10.0, x=0.0):
    return {
        "success": True,
        "input_fingerprint": "same-orders-and-geometry",
        "placements": [{"order_id": 1, "box_profile_id": 2, "box_instance": 1,
                        "x": x, "y": 0, "z": 0,
                        "placed_length": 50, "placed_width": 40}],
        "metrics": {"optimizer_version": OPTIMIZER_VERSION,
                    "selected_score": (score, gap),
                    "internal_gap_volume_cm3": gap},
    }


def test_regenerate_keeps_identical_worse_invalid_and_stale_preview():
    current = preview()
    assert not improved_preview(current, deepcopy(current))
    assert not improved_preview(current, preview(score=101, x=1))
    assert not improved_preview(current, preview(score=90, gap=11, x=1))
    failed = preview(score=90, x=1)
    failed["success"] = False
    assert not improved_preview(current, failed)
    stale = preview(score=90, x=1)
    stale["input_fingerprint"] = "changed"
    assert not improved_preview(current, stale)


def test_regenerate_accepts_distinct_improved_valid_preview():
    assert improved_preview(preview(), preview(score=90, gap=5, x=1))
