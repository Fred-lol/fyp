from unittest.mock import patch
from contextlib import contextmanager

from services.collection_point_service import (
    is_lorry_delivery_collection_point,
    list_lorry_delivery_collection_points,
)


def test_perlis_pickup_point_is_not_a_lorry_destination():
    assert not is_lorry_delivery_collection_point(
        {"point_name": "LKIM Fisheries Complex Kuala Perlis", "state": "Perlis"}
    )
    assert is_lorry_delivery_collection_point(
        {"point_name": "LKIM Fisheries Port Kuala Kedah", "state": "Kedah"}
    )
    assert not is_lorry_delivery_collection_point(
        {"point_name": "LKIM Fisheries Complex Kuala Perlis", "state": ""}
    )


def test_lorry_destination_list_excludes_every_perlis_pickup_point():
    points = [
        {"point_name": "LKIM Fisheries Complex Kuala Perlis", "state": "Perlis"},
        {"point_name": "Legacy Kangar Pickup", "state": "Perlis"},
        {"point_name": "LKIM Fisheries Complex Lumut", "state": "Perak"},
    ]
    with patch("services.collection_point_service.list_collection_points", return_value=points):
        assert list_lorry_delivery_collection_points() == [points[2]]


def test_customer_collection_point_read_uses_database_only_and_filters_only_status(monkeypatch):
    import services.collection_point_service as service

    rows = [
        {"collection_point_id": 4, "point_name": "Perlis Point", "state": "Perlis", "status": "Available"},
        {"collection_point_id": 9, "point_name": "Penang Point", "state": "Pulau Pinang", "status": "Available"},
    ]
    captured = {}

    class Result:
        def fetchall(self):
            return rows

    class Connection:
        def execute(self, sql, params):
            captured["sql"] = sql
            captured["params"] = params
            return Result()

    @contextmanager
    def fake_db_session():
        yield Connection()

    monkeypatch.setattr(service, "initialize_schema", lambda: None)
    monkeypatch.setattr(service, "db_session", fake_db_session)

    result = service.list_collection_points("Available")

    assert result == rows
    assert captured["params"] == ["Available"]
    where_clause = captured["sql"].split("ORDER BY", 1)[0].casefold()
    assert "status=?" in where_clause
    assert "state=?" not in where_clause
    assert "city=?" not in where_clause
    assert "postcode" not in where_clause
    assert "user" not in where_clause
    assert "insert into" not in captured["sql"].casefold()
    assert not hasattr(service, "DEFAULT_COLLECTION_POINTS")
