from contextlib import contextmanager
from unittest.mock import patch

import pytest

from services import box_service


@pytest.mark.parametrize("capacity", [25, 350])
def test_template_validation_accepts_capacity_boundaries_and_unspecified_rating(capacity):
    values, errors = box_service.validate_box_template_values(
        capacity, 30, 20, 20, 0, 0
    )

    assert errors == {}
    assert values["capacity_litre"] == capacity
    assert values["max_seafood_weight_kg"] == 0
    assert values["opening_quantity"] == 0


@pytest.mark.parametrize(
    ("capacity", "length", "width", "height", "weight", "quantity", "field"),
    [
        (24, 30, 20, 20, 0, 0, "capacity"),
        (351, 30, 20, 20, 0, 0, "capacity"),
        (25.5, 30, 20, 20, 0, 0, "capacity"),
        (25, 29.9, 20, 20, 0, 0, "length"),
        (25, 130.1, 20, 20, 0, 0, "length"),
        (25, 30, 19.9, 20, 0, 0, "width"),
        (25, 30, 90.1, 20, 0, 0, "width"),
        (25, 30, 20, 19.9, 0, 0, "height"),
        (25, 30, 20, 80.1, 0, 0, "height"),
        (25, 30, 20, 20, -0.1, 0, "max_weight"),
        (25, 30, 20, 20, 0, -1, "opening_quantity"),
        (25, 30, 20, 20, 0, 1.5, "opening_quantity"),
    ],
)
def test_template_validation_reports_specific_out_of_range_field(
    capacity, length, width, height, weight, quantity, field
):
    values, errors = box_service.validate_box_template_values(
        capacity, length, width, height, weight, quantity
    )

    assert values is None
    assert field in errors
    assert errors[field]


@pytest.mark.parametrize(
    ("capacity", "length", "width", "height", "weight", "opening_quantity"),
    [
        (24, 60, 40, 35, 25, 0),
        (25, 29, 40, 35, 25, 0),
        (25, 60, 91, 35, 25, 0),
        (25, 60, 40, 81, 25, 0),
        (25, 60, 40, 35, -1, 0),
        (25, 60, 40, 35, 25, 1.5),
    ],
)
def test_backend_creation_rejects_invalid_values_before_opening_database(
    capacity, length, width, height, weight, opening_quantity
):
    with patch.object(box_service, "db_session") as session:
        ok, message = box_service.create_box_template(
            "ignored", capacity, length, width, height, weight, opening_quantity
        )

    assert not ok
    assert message
    session.assert_not_called()


@pytest.mark.parametrize("quantity", [1.5, -1, float("inf")])
def test_inventory_edit_rejects_invalid_quantities_before_database_write(quantity):
    with patch.object(box_service, "db_session") as session:
        ok, message = box_service.set_inventory(1, quantity)

    assert not ok
    assert "whole number" in message or "non-negative" in message
    session.assert_not_called()


def test_add_inventory_rejects_fractional_quantity_before_database_write():
    with patch.object(box_service, "db_session") as session:
        ok, message = box_service.add_inventory(1, 1.25)

    assert not ok
    assert "whole number" in message
    session.assert_not_called()


class _ListingConnection:
    def __init__(self):
        self.sql = ""

    def execute(self, sql, params=()):
        self.sql = " ".join(sql.split())
        return self

    def fetchall(self):
        return [
            {
                "box_profile_id": 1, "box_name": "25L Insulated Box", "capacity_litre": 25,
                "length": 30, "width": 20, "height": 20, "max_seafood_weight_kg": 0,
                "inventory_quantity": 0, "status": "Active", "reserved_quantity": 0,
            },
            {
                "box_profile_id": 2, "box_name": "350L Insulated Box", "capacity_litre": 350,
                "length": 130, "width": 90, "height": 80, "max_seafood_weight_kg": 100,
                "inventory_quantity": 4, "status": "Inactive", "reserved_quantity": 0,
            },
        ]


def test_manage_boxes_listing_includes_zero_inventory_and_inactive_templates():
    connection = _ListingConnection()

    @contextmanager
    def session():
        yield connection

    with patch.object(box_service, "db_session", session):
        boxes = box_service.list_all_box_inventory()

    assert [box["box_name"] for box in boxes] == ["25L Insulated Box", "350L Insulated Box"]
    assert boxes[0]["inventory_quantity"] == 0
    assert boxes[0]["available_quantity"] == 0
    assert boxes[1]["status"] == "Inactive"
    assert boxes[1]["available_quantity"] == 0
    assert "WHERE b.status" not in connection.sql
