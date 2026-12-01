from database.db import db_session
from database.schema import initialize_schema

PRIMARY_COLLECTION_POINT_NAME = "LKIM Fisheries Complex Kuala Perlis"


def is_local_kuala_perlis_pickup(customer, collection_point):
    """Return whether an order is collected locally instead of sent by lorry.

    Any collection point in Perlis is a self-pickup location. AquaLoad operates
    from LKIM Kuala Perlis, so these orders must never enter the lorry-loading
    or GPS-tracking workflow. The customer value is retained for compatibility
    with existing service calls.
    """
    point_state = (collection_point.get("state") or "").strip()
    return point_state == "Perlis"


def is_lorry_delivery_collection_point(collection_point):
    """Return whether the point belongs in lorry planning and tracking.

    AquaLoad's Perlis points are customer self-pickup locations served from
    the Kuala Perlis base, so they must stay outside every lorry workflow.
    """
    point_state = (collection_point.get("state") or "").strip()
    point_name = (collection_point.get("point_name") or "").strip()
    return point_state != "Perlis" and point_name != PRIMARY_COLLECTION_POINT_NAME


def list_collection_points(status="Available"):
    """Read collection points from Supabase without seeding or user filtering.

    Checkout calls this with ``Available`` for every customer; customer address
    data is intentionally not part of this query. This keeps Supabase as the
    only source of truth and prevents deleted rows being recreated on a read.
    """
    initialize_schema()
    sql = "SELECT * FROM collection_points WHERE 1=1"
    params = []
    if status != "All":
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY state, city, point_name"
    with db_session() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def list_lorry_delivery_collection_points(status="Available"):
    """List collection points that require road-lorry delivery."""
    return [
        point
        for point in list_collection_points(status)
        if is_lorry_delivery_collection_point(point)
    ]


def get_collection_point(collection_point_id):
    initialize_schema()
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM collection_points WHERE collection_point_id=?",
            (collection_point_id,),
        ).fetchone()
    return dict(row) if row else None
