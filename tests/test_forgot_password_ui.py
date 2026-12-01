from pathlib import Path

import pytest
import streamlit
from streamlit.testing.v1 import AppTest


@pytest.fixture
def recovery_app(monkeypatch):
    import bootstrap
    import services.password_reset_service as reset_service

    monkeypatch.setattr(bootstrap, "bootstrap_app", lambda: None)
    calls = {"requested": [], "verified": [], "completed": [], "redirects": []}

    def request_otp(email):
        calls["requested"].append(email)
        return True, "Passcode sent."

    def verify_otp(email, otp):
        calls["verified"].append((email, otp))
        if otp == "123456":
            return True, "Email verified.", "test-reset-token"
        return False, "The passcode is invalid.", None

    def complete_reset(email, token, password):
        calls["completed"].append((email, token, password))
        return True, "Password reset successfully."

    monkeypatch.setattr(reset_service, "request_password_reset_otp", request_otp)
    monkeypatch.setattr(reset_service, "verify_password_reset_otp", verify_otp)
    monkeypatch.setattr(reset_service, "complete_password_reset", complete_reset)
    monkeypatch.setattr(streamlit, "switch_page", lambda page: calls["redirects"].append(page))

    app = AppTest.from_file(Path("pages/forgot_password.py").resolve())
    app.session_state["theme_preference"] = "Light"
    app.run()
    return app, calls


def _button(app, label):
    return next(button for button in app.button if button.label == label)


def test_password_recovery_complete_flow_and_invalid_inputs(recovery_app):
    app, calls = recovery_app
    assert not app.exception
    assert app.session_state["recovery_step"] == 1
    assert any("Password recovery" in element.value for element in app.html)

    app.text_input[0].set_value("not-an-email")
    _button(app, "Request one-time passcode").click().run()
    assert not app.exception
    assert any("Enter a valid email address" in item.value for item in app.error)
    assert calls["requested"] == []

    app.text_input[0].set_value("customer@example.com")
    _button(app, "Request one-time passcode").click().run()
    assert not app.exception
    assert app.session_state["recovery_step"] == 2
    assert app.session_state["recovery_email"] == "customer@example.com"
    assert calls["requested"] == ["customer@example.com"]

    app.text_input[0].set_value("000000")
    _button(app, "Verify passcode").click().run()
    assert not app.exception
    assert not app.session_state["recovery_verified"]
    assert any("passcode is invalid" in item.value for item in app.error)

    app.text_input[0].set_value("123456")
    _button(app, "Verify passcode").click().run()
    assert not app.exception
    assert app.session_state["recovery_verified"]
    assert app.session_state["recovery_verification_token"] == "test-reset-token"

    app.text_input[0].set_value("AquaLoadSecure!456")
    app.text_input[1].set_value("AquaLoadSecure!457")
    _button(app, "Reset password").click().run()
    assert not app.exception
    assert calls["completed"] == []
    assert any("Passwords do not match" in item.value for item in app.error)

    app.text_input[1].set_value("AquaLoadSecure!456")
    _button(app, "Reset password").click().run()
    assert not app.exception
    assert calls["completed"] == [
        ("customer@example.com", "test-reset-token", "AquaLoadSecure!456")
    ]
    assert calls["redirects"] == ["pages/customer_login.py"]
    assert app.session_state["recovery_step"] == 1
    assert app.session_state["recovery_email"] == ""


@pytest.mark.parametrize(
    ("preference", "expected"),
    [("Light", "#f4fafb"), ("Dark", "#071a27"), ("System", "prefers-color-scheme:dark")],
)
def test_recovery_styles_are_scoped_and_theme_aware(monkeypatch, preference, expected):
    import bootstrap

    monkeypatch.setattr(bootstrap, "bootstrap_app", lambda: None)
    app = AppTest.from_file(Path("pages/forgot_password.py").resolve())
    app.session_state["theme_preference"] = preference
    app.run()

    assert not app.exception
    rendered = "\n".join(element.value for element in [*app.markdown, *app.html])
    assert "st-key-aq_recovery_page" in rendered
    assert expected in rendered
    assert "Secure email verification" in rendered
