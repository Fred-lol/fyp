from components.widget_sync import sync_widget_from_source


def test_saved_numeric_widget_values_initialize_and_stay_synchronized():
    for saved_value in (50.0, 67.0, 100.0, 100.5):
        state = {}
        key = "saved_quantity"
        displayed = sync_widget_from_source(state, key, saved_value)
        assert displayed == saved_value

        # Ordinary Streamlit reruns retain a deliberate in-progress edit.
        state[key] = saved_value + 0.5
        assert sync_widget_from_source(state, key, saved_value) == saved_value + 0.5

        # After a successful save or an external update, the authoritative
        # database value replaces the previous widget state.
        assert sync_widget_from_source(state, key, saved_value + 1.0) == saved_value + 1.0


def test_constraints_can_participate_in_the_saved_source_token():
    state = {}
    key = "manual_box_count"
    assert sync_widget_from_source(state, key, 2, source_token=(2, 5)) == 2
    state[key] = 4
    assert sync_widget_from_source(state, key, 2, source_token=(2, 5)) == 4
    assert sync_widget_from_source(state, key, 2, source_token=(2, 3)) == 2
