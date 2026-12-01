import pytest

from services.quantity_service import (
    normalize_order_quantity,
    valid_order_quantity,
    validate_quantity_for_stock,
)


@pytest.mark.parametrize("value,expected", [
    (0.5, 0.5), (1, 1.0), (1.5, 1.5), ("2.50", 2.5),
])
def test_normalizes_valid_half_kilogram_steps(value, expected):
    assert normalize_order_quantity(value) == expected
    assert valid_order_quantity(value)


@pytest.mark.parametrize("value", [0, 0.1, 0.25, 0.75, -0.5, float("nan"), float("inf"), "invalid"])
def test_rejects_invalid_order_quantities(value):
    assert normalize_order_quantity(value) is None
    assert not valid_order_quantity(value)


def test_zero_is_only_valid_for_explicit_item_removal():
    assert normalize_order_quantity(0) is None
    assert normalize_order_quantity(0, allow_zero=True) == 0.0


def test_stock_validation_accepts_valid_quantity_and_rejects_shortage():
    assert validate_quantity_for_stock(2.5, 3, "Available", "Mackerel") == (2.5, None)
    quantity, error = validate_quantity_for_stock(3.5, 3, "Available", "Mackerel")
    assert quantity is None
    assert error == "Only 3 kg of Mackerel remains. Reduce the quantity."


def test_stock_validation_rejects_unavailable_item():
    quantity, error = validate_quantity_for_stock(0.5, 10, "Unavailable", "Prawn")
    assert quantity is None
    assert error == "Prawn is no longer available."
