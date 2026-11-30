from components.form_state import reset_widget_state


def test_form_reset_removes_only_its_inputs_and_restores_initial_values():
    state = {
        "new_box_capacity": 50,
        "new_box_name_preview_50": "50L Insulated Box",
        "new_box_length": 70.0,
        "new_box_width": 40.0,
        "box_template_errors": {"height": "invalid"},
        "box_search": "keep this search",
        "lorry_editing_id": 12,
    }

    reset_widget_state(
        state,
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

    assert state["new_box_capacity"] is None
    assert "new_box_name_preview_50" not in state
    assert state["new_box_length"] == state["new_box_width"] == 0.0
    assert state["new_box_height"] == state["new_box_max_weight"] == 0.0
    assert state["new_box_opening_quantity"] == 0
    assert state["box_template_errors"] == {}
    assert state["box_search"] == "keep this search"
    assert state["lorry_editing_id"] == 12


def test_form_reset_clears_dynamic_customer_postcodes_only():
    state = {
        "register_postcode_Per lis_Kangar": "01000",
        "register_postcode_Johor_Johor Bahru": "80000",
        "profile_postcode_7": "01000",
        "register_email": "buyer@example.com",
    }

    reset_widget_state(
        state,
        remove_keys=("register_email",),
        remove_prefixes=("register_postcode_",),
    )

    assert "register_email" not in state
    assert not any(key.startswith("register_postcode_") for key in state)
    assert state["profile_postcode_7"] == "01000"
