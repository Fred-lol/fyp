from components.form_drafts import clean_values


def test_credentials_and_unknown_state_never_enter_drafts():
    assert clean_values({"payment_card_number": "4242424242424242", "payment_cvv": "123",
        "register_password": "secret", "otp": "123456", "logged_in": True,
        "new_lorry_plate": "VAB 1234"}) == {"new_lorry_plate": "VAB 1234"}


def test_typed_numbers_restore_as_native_widget_types():
    assert clean_values({"new_lorry_length": "550.00", "new_box_capacity": "35",
        "point_postcode_new": "01000"}) == {
        "new_lorry_length": 550.0, "new_box_capacity": 35, "point_postcode_new": "01000"}


def test_untrusted_browser_payload_is_bounded_and_finite():
    assert clean_values({"new_lorry_length": "NaN", "new_box_capacity": "Infinity",
        "new_box_width": {}, "point_name_new": ["x"]}) == {}
    assert len(clean_values({"new_box_name": "a" * 10000})["new_box_name"]) == 2000


def test_add_and_record_specific_edit_drafts_do_not_collide():
    values = {"point_name_new": "New", "point_name_12": "Existing",
              "point_name_13": "Another", "edit_box_note_4": "Count"}
    assert clean_values(values) == values
