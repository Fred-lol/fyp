from contextlib import contextmanager
from unittest.mock import patch

from services import box_service


class _Result:
    def __init__(self, row=None, lastrowid=None):
        self._row = row
        self.lastrowid = lastrowid

    def fetchone(self):
        return self._row


class _BoxConnection:
    def __init__(self, *, capacities=(), names=()):
        self.capacities = set(capacities)
        self.names = {name.lower() for name in names}
        self.statements = []
        self.inserted = []

    def execute(self, sql, params=None):
        params = params or ()
        normalized = " ".join(sql.split())
        self.statements.append((normalized, params))
        if normalized.startswith("SELECT box_profile_id FROM box_profiles WHERE capacity_litre="):
            return _Result({"box_profile_id": 1} if params[0] in self.capacities else None)
        if "LOWER(box_name)=LOWER(?)" in normalized:
            return _Result({"box_profile_id": 1} if params[0].lower() in self.names else None)
        if normalized.startswith("INSERT INTO box_profiles"):
            self.inserted.append(params)
            return _Result(lastrowid=9)
        return _Result()


def _run_create(connection, capacity, name="Client supplied name"):
    @contextmanager
    def session():
        yield connection

    with patch.object(box_service, "db_session", session):
        return box_service.create_box_template(name, capacity, 60, 40, 35, 25, 0)


def test_template_name_is_generated_from_capacity_in_backend():
    connection = _BoxConnection()

    ok, message = _run_create(connection, 25, "Something else")

    assert ok
    assert "successfully" in message
    assert connection.inserted[0][0] == "25L Insulated Box"
    assert connection.inserted[0][1] == 25
    assert not any(sql.startswith("UPDATE box_profiles") for sql, _ in connection.statements)


def test_duplicate_capacity_is_rejected_without_insert():
    connection = _BoxConnection(capacities={25})

    ok, message = _run_create(connection, 25)

    assert not ok
    assert "25L capacity" in message
    assert connection.inserted == []


def test_existing_canonical_name_is_rejected_without_insert():
    connection = _BoxConnection(names={"30l insulated box"})

    ok, message = _run_create(connection, 30)

    assert not ok
    assert "30L Insulated Box" in message
    assert connection.inserted == []


def test_capacity_must_be_a_whole_positive_litre_value():
    connection = _BoxConnection()

    ok, message = _run_create(connection, 25.5)

    assert not ok
    assert "whole number" in message
    assert connection.inserted == []
    assert connection.statements == []
