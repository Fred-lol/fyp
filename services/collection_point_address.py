"""Verified Malaysian address choices and optional collection-point geocoding."""

import json
import re
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from constants import MALAYSIA_STATES
from services.location_service import cities_for_state, postcodes_for_city


_GEOCODE_LOCK = threading.Lock()
_LAST_GEOCODE_REQUEST = 0.0


def validate_collection_address(values: dict) -> dict[str, str]:
    """Validate field choices against the same postcode data as registration."""
    errors = {}
    name = " ".join(str(values.get("point_name") or "").split())
    address = str(values.get("address") or "").strip()
    state = str(values.get("state") or "")
    city = str(values.get("city") or "")
    postcode = str(values.get("postcode") or "")
    if not 3 <= len(name) <= 120:
        errors["point_name"] = "Enter a collection point name of 3–120 characters."
    if not 5 <= len(address) <= 255:
        errors["address"] = "Enter a full address of 5–255 characters."
    if state not in MALAYSIA_STATES:
        errors["state"] = "Select a valid West Malaysia state or federal territory."
    elif not cities_for_state(state):
        errors["state"] = "City and postcode data is unavailable. Please try again later."
    elif city not in cities_for_state(state):
        errors["city"] = "Select a city belonging to the chosen state."
    if not re.fullmatch(r"\d{5}", postcode):
        errors["postcode"] = "Select a valid 5-digit Malaysian postcode."
    elif city and state in MALAYSIA_STATES and postcode not in postcodes_for_city(state, city):
        errors["postcode"] = "Select a postcode valid for the chosen city."
    return errors


def geocode_collection_address(name: str, address: str, city: str, state: str, postcode: str):
    """Return verified coordinates when the public map lookup matches the postcode.

    The lookup is optional. Missing/ambiguous results never become guessed GPS data.
    """
    query = urlencode({
        "q": f"{name}, {address}, {postcode} {city}, {state}, Malaysia",
        "format": "jsonv2", "addressdetails": "1", "countrycodes": "my", "limit": "1",
    })
    request = Request(
        f"https://nominatim.openstreetmap.org/search?{query}",
        headers={"User-Agent": "AquaLoad/1.0 (https://aquaload.onrender.com; collection point lookup)"},
    )
    try:
        global _LAST_GEOCODE_REQUEST
        with _GEOCODE_LOCK:
            remaining = 1.0 - (time.monotonic() - _LAST_GEOCODE_REQUEST)
            if remaining > 0:
                time.sleep(remaining)
            _LAST_GEOCODE_REQUEST = time.monotonic()
            with urlopen(request, timeout=3) as response:
                results = json.load(response)
        if not results:
            return None, "GPS location could not be found. The address was saved without map coordinates."
        result = results[0]
        found_postcode = str(result.get("address", {}).get("postcode") or "")
        latitude, longitude = float(result["lat"]), float(result["lon"])
        if found_postcode != postcode or not (1 <= latitude <= 7.5 and 99 <= longitude <= 104.5):
            return None, "GPS location could not be verified for this postcode. The address was saved without map coordinates."
        return (latitude, longitude), None
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None, "GPS lookup is unavailable. The address was saved without map coordinates."
