import pytest

from services.quantity_service import (
    normalize_order_quantity,
    valid_order_quantity,
    validate_quantity_for_stock,
)


@pytest.mark.parametrize("value,expected", [
    (50, 50.0), (50.5, 50.5), (51, 51.0), ("52.50", 52.5),
])
def test_normalizes_valid_half_kilogram_steps(value, expected):
    assert normalize_order_quantity(value) == expected
    assert valid_order_quantity(value)


@pytest.mark.parametrize("value", [0, 0.1, 0.25, 0.5, 49.5, 50.25, -0.5, float("nan"), float("inf"), "invalid"])
def test_rejects_invalid_order_quantities(value):
    assert normalize_order_quantity(value) is None
    assert not valid_order_quantity(value)


def test_zero_is_only_valid_for_explicit_item_removal():
    assert normalize_order_quantity(0) is None
    assert normalize_order_quantity(0, allow_zero=True) == 0.0


def test_stock_validation_accepts_valid_quantity_and_rejects_shortage():
    assert validate_quantity_for_stock(50.5, 60, "Available", "Mackerel") == (50.5, None)
    quantity, error = validate_quantity_for_stock(60.5, 60, "Available", "Mackerel")
    assert quantity is None
    assert error == "Only 60 kg of Mackerel remains. Reduce the quantity."


def test_stock_validation_rejects_stock_below_minimum_with_specific_message():
    from services.quantity_service import INSUFFICIENT_MINIMUM_STOCK_ERROR

    assert validate_quantity_for_stock(50, 49.5, "Available", "Mackerel") == (
        None, INSUFFICIENT_MINIMUM_STOCK_ERROR
    )


def test_stock_validation_rejects_unavailable_item():
    quantity, error = validate_quantity_for_stock(50, 100, "Unavailable", "Prawn")
    assert quantity is None
    assert error == "Prawn is no longer available."


def test_order_edit_rejects_changed_quantity_below_wholesale_minimum(monkeypatch):
    from services import order_service

    monkeypatch.setattr(order_service, "get_order", lambda *_: {
        "status": "Pending",
        "payment": {"payment_status": "Unpaid"},
        "items": [{"order_item_id": 4, "quantity": 50.0}],
    })
    monkeypatch.setattr(
        order_service,
        "db_session",
        lambda: pytest.fail("Invalid order edits must be rejected before opening a database session."),
    )

    ok, message = order_service.update_customer_order(12, 8, {4: 49.5})
    assert not ok
    assert "Minimum order is 50 kg" in message
