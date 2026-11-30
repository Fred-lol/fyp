"""Collection point address and GPS validation regression tests."""

import io
import json
from unittest.mock import patch

from services.collection_point_address import validate_collection_address, geocode_collection_address
from services.collection_point_management import save_point


VALID = {
    "point_name": "LKIM Kuala Perlis",
    "address": "Jalan Jeti, Kuala Perlis",
    "state": "Perlis",
    "city": "Kuala Perlis",
    "postcode": "02000",
}


def test_state_city_postcode_dependency():
    assert validate_collection_address(VALID) == {}
    assert "city" in validate_collection_address({**VALID, "city": "Endau"})
    assert "postcode" in validate_collection_address({**VALID, "postcode": "01000"})
    assert "state" in validate_collection_address({**VALID, "state": ""})
    assert "point_name" in validate_collection_address({**VALID, "point_name": ""})
    assert "address" in validate_collection_address({**VALID, "address": ""})


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def test_geocoder_accepts_only_matching_malaysian_postcode():
    args = ("LKIM Test", "Jalan Jeti", "Kuala Perlis", "Perlis", "02000")
    result = [{"lat": "6.398", "lon": "100.130", "address": {"postcode": "02000"}}]
    with patch("services.collection_point_address.urlopen", return_value=_Response(json.dumps(result).encode())):
        coordinates, warning = geocode_collection_address(*args)
    assert coordinates == (6.398, 100.13) and warning is None
    result[0]["address"]["postcode"] = "99999"
    with patch("services.collection_point_address.urlopen", return_value=_Response(json.dumps(result).encode())):
        coordinates, warning = geocode_collection_address(*args)
    assert coordinates is None and "could not be verified" in warning


def test_database_failure_does_not_report_success():
    with patch("services.collection_point_management.db_session", side_effect=RuntimeError("database offline")):
        ok, errors = save_point({**VALID, "latitude": None, "longitude": None})
    assert ok is False
    assert "general" in errors
