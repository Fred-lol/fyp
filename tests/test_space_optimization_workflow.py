from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest
import pytest


def test_active_step_order_and_selected_load_before_lorry(monkeypatch):
    import bootstrap
    import components.navigation as navigation
    import components.tables as tables
    import services.collection_point_service as points_service
    import services.lorry_service as lorry_service
    import services.order_service as order_service
    import services.optimization_service as optimization_service
    from optimization.optimizer import OPTIMIZER_VERSION

    point = {"collection_point_id": 7, "point_name": "Port", "city": "Kangar"}
    order = {"order_id": 11, "customer_name": "Customer", "status": "Ready for Loading",
             "required_boxes": 2, "estimated_weight": 40, "collection_point_id": 7}
    lorry = {"lorry_id": 3, "plate_number": "ABC1234", "internal_length": 200.0,
             "internal_width": 120.0, "internal_height": 120.0, "max_weight": 1000.0,
             "status": "Available"}
    requirement = {"order_id": 11, "box_profile_id": 2, "customer_name": "Customer",
                   "box_name": "25L Insulated Box", "capacity_litre": 25, "length": 50.0,
                   "width": 40.0, "height": 30.0, "quantity": 2,
                   "loaded_weight_per_box": 20.0}
    monkeypatch.setattr(bootstrap, "bootstrap_app", lambda: None)
    monkeypatch.setattr(navigation, "staff_sidebar", lambda **_kwargs: None)
    monkeypatch.setattr(navigation, "require_staff", lambda: None)
    monkeypatch.setattr(points_service, "list_lorry_delivery_collection_points", lambda _status: [point])
    eligibility_calls = []
    def eligible(_point_id=None):
        eligibility_calls.append(_point_id)
        return [order]
    monkeypatch.setattr(order_service, "eligible_orders_for_optimization", eligible)
    monkeypatch.setattr(lorry_service, "list_lorries", lambda _status: [lorry])
    monkeypatch.setattr(lorry_service, "is_valid_lorry_configuration", lambda _lorry: True)
    monkeypatch.setattr(optimization_service, "get_requirements_for_orders", lambda _orders: [requirement])
    monkeypatch.setattr(
        optimization_service,
        "assess_lorry_fit",
        lambda *_args, **_kwargs: ("unverified", "quick check was inconclusive"),
    )
    monkeypatch.setattr(optimization_service, "preview_optimization", lambda *_args, **_kwargs: {
        "success": False, "message": "test preview result",
        "metrics": {"optimizer_version": OPTIMIZER_VERSION},
    })
    monkeypatch.setattr(tables, "render_data_editor", lambda frame, **_kwargs: frame)
    monkeypatch.setattr(tables, "render_dataframe", lambda *_args, **_kwargs: None)

    app = AppTest.from_file(Path("pages/space_optimization.py").resolve()).run(timeout=15)
    assert not app.exception
    text = "\n".join(element.value for element in app.markdown)
    assert text.index("Step 1 — Select Collection Point") < text.index("Step 2 — Select Eligible Orders")
    assert text.index("Step 2 — Select Eligible Orders") < text.index("Step 3 — Select Lorry")
    assert text.index("Step 3 — Select Lorry") < text.index("Step 4 — Generate Optimized Loading Plan")
    assert any(element.label == "Selected Order Weight" and element.value == "40.0 kg" for element in app.metric)
    assert eligibility_calls == [None]
    info_messages = [element.value for element in app.info]
    assert info_messages.count(
        "Weight capacity is sufficient. Generate a full loading plan to verify space and stacking suitability."
    ) == 1
    assert not app.warning

    next(button for button in app.button if button.label == "Generate Optimized Plan").click().run(timeout=15)
    assert not app.exception
    saved_preview_signature = app.session_state["optimization_preview"]["ui_signature"]
    requirement["length"] = 55.0
    app.run(timeout=15)
    assert not app.exception
    assert app.session_state.get("optimization_preview") is None
    assert app.session_state.get("loading_plan_preview") is None
    assert app.session_state.get("optimization_preview") != saved_preview_signature


@pytest.mark.parametrize(
    ("improved", "level", "title", "body"),
    [
        (
            True,
            "success",
            "Improved loading arrangement found.",
            "A more compact loading arrangement has been generated. The box placements and loading sequence have been updated accordingly.",
        ),
        (
            False,
            "info",
            "Best arrangement found.",
            "No better valid arrangement was found within the search limit. The current loading plan has been retained.",
        ),
    ],
)
def test_regenerate_outcome_survives_streamlit_rerun(
    monkeypatch, improved, level, title, body,
):
    import bootstrap
    import components.navigation as navigation
    import components.tables as tables
    import services.collection_point_service as points_service
    import services.lorry_service as lorry_service
    import services.order_service as order_service
    import services.optimization_service as optimization_service
    from optimization.optimizer import OPTIMIZER_VERSION

    point = {"collection_point_id": 7, "point_name": "Port", "city": "Kangar"}
    order = {
        "order_id": 11, "customer_name": "Customer", "status": "Ready for Loading",
        "required_boxes": 1, "estimated_weight": 20, "collection_point_id": 7,
    }
    lorry = {
        "lorry_id": 3, "plate_number": "ABC1234", "internal_length": 200.0,
        "internal_width": 120.0, "internal_height": 120.0, "max_weight": 1000.0,
        "status": "Available",
    }
    requirement = {
        "order_id": 11, "box_profile_id": 2, "customer_name": "Customer",
        "box_name": "25L Insulated Box", "capacity_litre": 25, "length": 50.0,
        "width": 40.0, "height": 30.0, "quantity": 1,
        "loaded_weight_per_box": 20.0,
    }
    monkeypatch.setattr(bootstrap, "bootstrap_app", lambda: None)
    monkeypatch.setattr(navigation, "staff_sidebar", lambda **_kwargs: None)
    monkeypatch.setattr(navigation, "require_staff", lambda: None)
    monkeypatch.setattr(points_service, "list_lorry_delivery_collection_points", lambda _status: [point])
    monkeypatch.setattr(order_service, "eligible_orders_for_optimization", lambda: [order])
    monkeypatch.setattr(lorry_service, "list_lorries", lambda _status: [lorry])
    monkeypatch.setattr(lorry_service, "is_valid_lorry_configuration", lambda _lorry: True)
    monkeypatch.setattr(optimization_service, "get_requirements_for_orders", lambda _orders: [requirement])
    monkeypatch.setattr(
        optimization_service, "assess_lorry_fit",
        lambda *_args, **_kwargs: ("suitable", "verified"),
    )
    monkeypatch.setattr(tables, "render_data_editor", lambda frame, **_kwargs: frame)
    monkeypatch.setattr(tables, "render_dataframe", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(optimization_service, "improved_preview", lambda *_args: improved)

    calls = 0

    def make_preview(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return {
            "success": True,
            "metrics": {
                "optimizer_version": OPTIMIZER_VERSION,
                "total_boxes": 1,
                "weight_utilization": 2.0,
                "total_weight": 20.0,
                "remaining_weight_capacity": 980.0,
                "space_utilization": 1.0,
                "lorry_volume": 2_880_000.0,
                "remaining_volume": 2_850_000.0,
                "selected_score": (100.0 - calls, 0.0),
                "internal_gap_volume_cm3": 0.0,
            },
            "placements": [{
                "sequence_number": 1, "order_id": 11, "box_instance": 1,
                "box_name": "25L Insulated Box", "placed_length": 50.0,
                "placed_width": 40.0, "placed_height": 30.0, "loaded_weight": 20.0,
                "customer_name": "Customer",
            }],
        }

    monkeypatch.setattr(optimization_service, "preview_optimization", make_preview)

    app = AppTest.from_file(Path("pages/space_optimization.py").resolve()).run(timeout=15)
    assert not app.exception
    next(button for button in app.button if button.label == "Generate Optimized Plan").click().run(timeout=15)
    assert not app.exception
    next(button for button in app.button if button.label == "Regenerate").click().run(timeout=15)
    assert not app.exception

    rendered = [element.value for element in getattr(app, level)]
    assert any(title in value and body in value for value in rendered)
    app.run(timeout=15)
    assert not app.exception
    rendered = [element.value for element in getattr(app, level)]
    assert any(title in value and body in value for value in rendered)

    requirement["length"] = 55.0
    app.run(timeout=15)
    assert not app.exception
    assert app.session_state.get("optimization_regenerate_feedback") is None
    app.session_state["optimization_regenerate_feedback"] = {
        "title": "stale", "body": "stale", "level": "info",
        "signature": "stale",
    }
    next(button for button in app.button if button.label == "Generate Optimized Plan").click().run(timeout=15)
    assert not app.exception
    assert app.session_state.get("optimization_regenerate_feedback") is None
