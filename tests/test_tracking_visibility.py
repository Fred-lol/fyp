"""Live location is exposed only during an active assigned delivery."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import importlib
import sqlite3

import pytest


@pytest.mark.parametrize("status,assignment,active,expiry_hours,expected", [
    ("Loaded", "Delivery", 0, 1, False),
    ("Loaded", "Delivery", 1, 1, True),
    ("Loaded", "Delivery", 1, -1, False),
    ("Confirmed", "Delivery", 1, 1, False),
    ("Loaded", "Local Pickup", 1, 1, False),
])
def test_customer_location_requires_active_simulation(monkeypatch, status, assignment, active, expiry_hours, expected):
    import database.schema as schema
    monkeypatch.setattr(schema, "initialize_schema", lambda: None)
    api = importlib.import_module("tracking_api")
    import services.tracking_assignment_service as assignments

    db = sqlite3.connect(":memory:")
    db.row_factory = lambda cursor, values: dict(zip([column[0] for column in cursor.description], values))
    db.executescript("""
        CREATE TABLE seafood_orders(order_id,customer_id,status,collection_assignment,collection_point_id,collection_point);
        CREATE TABLE collection_points(collection_point_id,latitude,longitude,city,state);
        CREATE TABLE loading_plan_orders(order_id,plan_id);
        CREATE TABLE loading_plans(plan_id,lorry_id,created_at);
        CREATE TABLE lorry_profiles(lorry_id,plate_number);
        CREATE TABLE tracking_simulations(lorry_id,active,expires_at);
        CREATE TABLE lorry_locations(lorry_id,latitude,longitude,accuracy_m,recorded_at,location_id);
        INSERT INTO collection_points VALUES(3,2.6,103.6,'Endau','Johor');
        INSERT INTO loading_plan_orders VALUES(8,5);
        INSERT INTO loading_plans VALUES(5,2,'2026-01-01');
        INSERT INTO lorry_profiles VALUES(2,'H1');
        INSERT INTO lorry_locations VALUES(2,2.7,103.5,10,'2026-12-01',1);
    """)
    db.execute("INSERT INTO seafood_orders VALUES(8,4,?,?,3,'Endau')", (status, assignment))
    expires = (datetime.now(timezone.utc) + timedelta(hours=expiry_hours)).strftime("%Y-%m-%d %H:%M:%S")
    db.execute("INSERT INTO tracking_simulations VALUES(2,?,?)", (active, expires))

    @contextmanager
    def session():
        yield db

    monkeypatch.setattr(api, "db_session", session)
    monkeypatch.setattr(assignments, "get_lorry_assignment", lambda _: {
        "valid": True, "order_ids": [8], "stops": [{"point_name": "Endau", "latitude": 2.6,
                                               "longitude": 103.6, "city": "Endau", "state": "Johor"}],
    })
    result = api.order_tracking(8, customer_id=4)
    assert result["simulation_active"] is expected
    assert result["location_available"] is expected
    assert bool(result["lorry_id"]) is expected
    db.close()
