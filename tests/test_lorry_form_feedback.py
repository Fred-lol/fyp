from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_lorry_errors_clear_after_correcting_field_without_losing_other_values(monkeypatch):
    import bootstrap
    import components.navigation as navigation
    import services.lorry_service as service

    monkeypatch.setattr(bootstrap, "bootstrap_app", lambda: None)
    monkeypatch.setattr(navigation, "staff_sidebar", lambda **_kwargs: None)
    monkeypatch.setattr(navigation, "require_staff", lambda: None)
    monkeypatch.setattr(service, "list_lorries", lambda *_args: [])
    monkeypatch.setattr(service, "save_lorry", lambda *_args: (True, "Lorry added."))

    app = AppTest.from_file(Path("pages/lorry_profiles.py").resolve()).run(timeout=15)
    assert not app.exception
    app.text_input(key="new_lorry_plate").set_value("ABC1234").run()
    button = next(element for element in app.button if element.label == "Add lorry")
    button.click().run()
    assert not app.exception
    assert app.session_state["lorry_add_errors"].get("length")
    app.number_input(key="new_lorry_length").set_value(500.0).run()
    assert not app.exception
    assert "length" not in app.session_state["lorry_add_errors"]
    assert app.session_state["new_lorry_plate"] == "ABC1234"
    app.number_input(key="new_lorry_width").set_value(220.0).run()
    app.number_input(key="new_lorry_height").set_value(220.0).run()
    app.number_input(key="new_lorry_max_weight").set_value(5000.0).run()
    next(element for element in app.button if element.label == "Add lorry").click().run()
    assert not app.exception
    assert app.session_state["new_lorry_length"] == 0.0
    assert app.session_state["new_lorry_width"] == 0.0
    assert not app.session_state["lorry_add_errors"]
