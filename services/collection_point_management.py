"""Small, indexed reads and validated writes for staff collection points."""
import re
from math import isfinite

from constants import MALAYSIA_STATES
from database.db import db_session


def validate_point(values):
    errors = {}
    for key, label, limit in (("point_name", "Name", 120), ("address", "Full address", 250),
                              ("city", "City", 80)):
        text = str(values.get(key) or "").strip()
        if not text or len(text) > limit:
            errors[key] = f"{label} is required and must be at most {limit} characters."
    if values.get("state") not in MALAYSIA_STATES:
        errors["state"] = "Choose a West Malaysia state or federal territory."
    if not re.fullmatch(r"\d{5}", str(values.get("postcode") or "").strip()):
        errors["postcode"] = "Enter a 5-digit Malaysian postcode."
    coordinates = (values.get("latitude"), values.get("longitude"))
    if any(value not in (None, "") for value in coordinates):
        if any(value in (None, "") for value in coordinates):
            errors["coordinates"] = "Enter both latitude and longitude, or leave both blank."
        else:
            try:
                lat, lon = map(float, coordinates)
                if not all(map(isfinite, (lat, lon))) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    raise ValueError
            except (TypeError, ValueError):
                errors["coordinates"] = "Latitude must be -90 to 90 and longitude -180 to 180."
    return errors


def point_counts():
    with db_session() as conn:
        row = conn.execute("""SELECT COUNT(*) total,
            COUNT(*) FILTER (WHERE status='Available') active,
            COUNT(*) FILTER (WHERE status='Unavailable') inactive
            FROM collection_points""").fetchone()
    return dict(row)


def search_points(search="", status="All", page=1, limit=20):
    search = search.strip()[:120]
    if status not in ("All", "Available", "Unavailable"):
        raise ValueError("Invalid collection point status filter.")
    page = max(1, int(page))
    term = f"%{search}%"
    params = (status, status, term, term, term, term, limit, (page-1)*limit)
    with db_session() as conn:
        rows = conn.execute("""SELECT collection_point_id,point_name,address,city,state,postcode,
            latitude,longitude,status,COUNT(*) OVER() total_count
            FROM collection_points
            WHERE (?='All' OR status=?)
              AND (point_name ILIKE ? OR city ILIKE ? OR state ILIKE ? OR postcode ILIKE ?)
            ORDER BY point_name LIMIT ? OFFSET ?""", params).fetchall()
    return [dict(row) for row in rows]


def save_point(values, point_id=None):
    errors = validate_point(values)
    if errors:
        return False, errors
    name, address, city, state, postcode = (str(values[key]).strip() for key in
        ("point_name", "address", "city", "state", "postcode"))
    lat = values.get("latitude")
    lon = values.get("longitude")
    lat, lon = (float(lat), float(lon)) if lat not in (None, "") else (None, None)
    try:
        with db_session() as conn:
            duplicate = conn.execute("""SELECT collection_point_id FROM collection_points
                WHERE LOWER(point_name)=LOWER(?) AND (? IS NULL OR collection_point_id<>?)""",
                (name, point_id, point_id)).fetchone()
            if duplicate:
                return False, {"point_name": "A collection point with this name already exists."}
            if point_id is None:
                conn.execute("""INSERT INTO collection_points
                    (point_name,address,city,state,postcode,latitude,longitude,status)
                    VALUES(?,?,?,?,?,?,?,'Available')""", (name,address,city,state,postcode,lat,lon))
            else:
                result = conn.execute("""UPDATE collection_points SET point_name=?,address=?,city=?,
                    state=?,postcode=?,latitude=?,longitude=?,updated_at=CURRENT_TIMESTAMP
                    WHERE collection_point_id=?""", (name,address,city,state,postcode,lat,lon,point_id))
                if result.rowcount != 1:
                    return False, {"general": "This collection point no longer exists."}
    except Exception:
        return False, {"general": "Could not save the collection point. Please try again."}
    return True, {}


def set_point_status(point_id, status):
    if status not in ("Available", "Unavailable"):
        return False, "Choose Available or Unavailable."
    try:
        with db_session() as conn:
            result = conn.execute("""UPDATE collection_points SET status=?,updated_at=CURRENT_TIMESTAMP
                WHERE collection_point_id=? AND status<>?""", (status,point_id,status))
            if result.rowcount != 1:
                return False, "Collection point was not found or already has this status."
    except Exception:
        return False, "Could not change the collection point status. Please try again."
    return True, f"Collection point {'activated' if status == 'Available' else 'deactivated'} successfully."
