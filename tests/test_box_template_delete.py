from contextlib import contextmanager
from unittest.mock import patch

import pytest

from services import box_service


class _Result:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class _DeleteConnection:
    def __init__(self, *, stock=0, reserved=0, dependency=None, missing=False, fail=False):
        self.stock = stock
        self.reserved = reserved
        self.dependency = dependency
        self.missing = missing
        self.fail = fail
        self.deleted = False
        self.movements_deleted = False
        self.queries = []

    def execute(self, sql, params=None):
        normalized = " ".join(sql.split())
        self.queries.append(normalized)
        if self.fail:
            raise RuntimeError("database unavailable")
        if normalized.startswith("SELECT box_profile_id, box_name, inventory_quantity"):
            if self.missing:
                return _Result()
            return _Result({
                "box_profile_id": 7,
                "box_name": "35L Insulated Box",
                "inventory_quantity": self.stock,
            })
        if "SUM(r.quantity)" in normalized:
            return _Result({"quantity": self.reserved})
        if normalized.startswith("SELECT 1 FROM "):
            table = normalized.split()[3]
            return _Result({"exists": 1} if table == self.dependency else None)
        if normalized.startswith("DELETE FROM box_inventory_movements"):
            self.movements_deleted = True
            return _Result()
        if normalized.startswith("DELETE FROM box_profiles"):
            self.deleted = True
            return _Result()
        raise AssertionError(f"Unexpected SQL: {normalized}")


def _run_delete(connection):
    @contextmanager
    def session():
        yield connection

    with patch.object(box_service, "db_session", session):
        return box_service.delete_box_template(7)


def test_predefined_template_can_be_deleted_when_unused():
    connection = _DeleteConnection()

    ok, message = _run_delete(connection)

    assert ok
    assert "permanently" in message
    assert connection.deleted
    assert connection.movements_deleted


def test_template_with_physical_stock_is_protected():
    connection = _DeleteConnection(stock=3)

    ok, message = _run_delete(connection)

    assert not ok
    assert "physical inventory" in message
    assert not connection.deleted


def test_template_with_active_reservations_is_protected():
    connection = _DeleteConnection(reserved=2)

    ok, message = _run_delete(connection)

    assert not ok
    assert "reserved by an active order" in message
    assert not connection.deleted


@pytest.mark.parametrize(
    ("dependency", "expected"),
    [
        ("order_box_requirements", "order history"),
        ("box_placements", "saved loading plan"),
    ],
)
def test_template_with_historical_dependency_is_protected(dependency, expected):
    connection = _DeleteConnection(dependency=dependency)

    ok, message = _run_delete(connection)

    assert not ok
    assert expected in message
    assert not connection.deleted


def test_missing_template_is_reported_without_delete():
    connection = _DeleteConnection(missing=True)

    ok, message = _run_delete(connection)

    assert not ok
    assert "could not be found" in message
    assert not connection.deleted


def test_database_failure_returns_error_without_claiming_success():
    connection = _DeleteConnection(fail=True)

    ok, message = _run_delete(connection)

    assert not ok
    assert "Unable to delete" in message
    assert not connection.deleted
