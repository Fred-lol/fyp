from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services.auth_service import (
    create_user,
    register_customer,
    reset_password_with_phone,
    update_profile,
    valid_phone,
)
from services.payment_service import validate_payment_details
from services.phone_service import (
    display_malaysian_phone,
    normalize_malaysian_phone,
)
from services.user_service import _user_query


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0123456789", "+60123456789"),
        ("012-345 6789", "+60123456789"),
        ("+60123456789", "+60123456789"),
        ("60 12 345 6789", "+60123456789"),
        ("0060 (12) 345-6789", "+60123456789"),
        ("01112345678", "+601112345678"),
        ("+60 11 1234 5678", "+601112345678"),
        ("0101234567", "+60101234567"),
    ],
)
def test_normalizes_valid_malaysian_mobile_numbers(value, expected):
    assert normalize_malaysian_phone(value) == expected
    assert valid_phone(value)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "1234567890",
        "0151234567",
        "012345678",
        "0111234567",
        "01234567890",
        "+441234567890",
        "0123456789 ext 2",
        "++60123456789",
        "+60-abc",
    ],
)
def test_rejects_invalid_malaysian_numbers(value):
    assert normalize_malaysian_phone(value) is None
    assert not valid_phone(value)


def test_payment_validation_uses_shared_phone_rules():
    for mobile in ("0123456789", "+60123456789", "01112345678", "+601112345678"):
        assert "mobile" not in validate_payment_details("DuitNow Mobile Number", {"mobile": mobile})
    assert "mobile" in validate_payment_details("DuitNow Mobile Number", {"mobile": "0151234567"})


def test_user_search_matches_local_and_international_phone_inputs():
    sql, params = _user_query("012-345")
    assert "LOWER(phone_number) LIKE ?" in sql
    assert any("+6012" in param for param in params)
    assert display_malaysian_phone("012-345 6789") == "+60123456789"
    assert display_malaysian_phone("not-a-phone") == "not-a-phone"


def test_create_user_persists_canonical_phone():
    calls = []

    def execute(sql, params):
        calls.append((sql, params))
        return SimpleNamespace(lastrowid=42)

    connection = SimpleNamespace(execute=execute)
    with patch("services.auth_service.initialize_schema"), patch(
        "services.auth_service.db_session", return_value=nullcontext(connection)
    ):
        user_id = create_user("Test User", "phone-create@example.com", "012-345 6789", "StrongPass!1")
    assert user_id == 42
    assert calls[0][1][2] == "+60123456789"


def test_register_customer_passes_canonical_phone_to_user_creation():
    connection = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchone=lambda: None))
    with patch("services.auth_service.initialize_schema"), patch(
        "services.auth_service.db_session", return_value=nullcontext(connection)
    ), patch("services.auth_service.create_user") as create:
        ok, _ = register_customer(
            "Test Customer", "phone-register@example.com", "+60 12-345 6789",
            "Address", "Kangar", "Perlis", "01000", "StrongPass!1",
        )
    assert ok
    assert create.call_args.args[2] == "+60123456789"


def test_profile_update_persists_canonical_phone():
    calls = []

    class Connection:
        def execute(self, sql, params):
            calls.append((sql, params))
            return SimpleNamespace(rowcount=1)

    with patch("services.auth_service.db_session", return_value=nullcontext(Connection())):
        ok, _ = update_profile(7, "Test Customer", "011-1234-5678", "", "Kangar", "Perlis", "01000")
    assert ok
    assert calls[0][1][1] == "+601112345678"


def test_phone_password_reset_matches_legacy_formatted_record():
    calls = []

    class Connection:
        def execute(self, sql, params):
            calls.append((sql, params))
            if sql.lstrip().startswith("SELECT"):
                return SimpleNamespace(fetchone=lambda: {
                    "user_id": 17,
                    "phone_number": "012-345 6789",
                    "password_salt": "old-salt",
                    "password_hash": "old-hash",
                })
            return SimpleNamespace(rowcount=1)

    with patch("services.auth_service.db_session", return_value=nullcontext(Connection())), patch(
        "services.auth_service.hash_password", return_value=("new-salt", "new-hash")
    ):
        ok, _ = reset_password_with_phone("user@example.com", "+60123456789", "StrongPass!1")
    assert ok
    assert len(calls) == 2


def test_phone_password_reset_rejects_mismatch_after_normalizing():
    class Connection:
        def execute(self, *_):
            return SimpleNamespace(fetchone=lambda: {
                "user_id": 17,
                "phone_number": "0123456789",
                "password_salt": "salt",
                "password_hash": "hash",
            })

    with patch("services.auth_service.db_session", return_value=nullcontext(Connection())):
        ok, message = reset_password_with_phone("user@example.com", "01112345678", "StrongPass!1")
    assert not ok
    assert "do not match" in message
