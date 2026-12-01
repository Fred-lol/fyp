ROLES = {
    "CUSTOMER": "Customer",
    "WAREHOUSE_ADMIN": "Warehouse Administrator",
    "LOADING_SUPERVISOR": "Loading Supervisor",
    "SEAFOOD_SUPPLIER": "Seafood Supplier",
}

# All staff roles intentionally share the same AquaLoad operational functions.
STAFF_ROLES = {
    ROLES["WAREHOUSE_ADMIN"],
    ROLES["LOADING_SUPERVISOR"],
    ROLES["SEAFOOD_SUPPLIER"],
}

USER_STATUSES = ["Active", "Inactive"]
LORRY_STATUSES = ["Available", "In Transit", "Unavailable"]
BOX_STATUSES = ["Active", "Inactive"]
PRODUCT_STATUSES = ["Available", "Unavailable"]
THEME_PREFERENCES = ["System", "Light", "Dark"]
LOW_STOCK_THRESHOLD = 10.0
MIN_WHOLESALE_ORDER_KG = 50.0
SEAFOOD_ORDER_STEP_KG = 0.5

# Controlled seafood data prevents inconsistent free-text categories.
SEAFOOD_CATEGORIES = [
    "Fish",
    "Crustaceans (Prawn, Crab & Lobster)",
    "Molluscs & Shellfish (Cockle, Clam, Mussel & Oyster)",
    "Cephalopods (Squid, Cuttlefish & Octopus)",
    "Seaweed",
    "Other Seafood",
]

# AquaLoad currently standardises seafood order quantities in kilograms so that
# order weight, box recommendation and lorry weight calculations use one unit.
SEAFOOD_UNITS = ["kg"]

MALAYSIA_STATES = [
    "Johor",
    "Kedah",
    "Kelantan",
    "Melaka",
    "Negeri Sembilan",
    "Pahang",
    "Perak",
    "Perlis",
    "Pulau Pinang",
    "Selangor",
    "Terengganu",
    "W.P. Kuala Lumpur",
    "W.P. Putrajaya",
]

# Staff updates operational statuses manually. Only Pending is created
# automatically when the Customer places an order.
ORDER_STATUSES = [
    "Pending",
    "Confirmed",
    "Ready for Pickup",
    "Ready for Loading",
    "Loaded",
    "Completed",
    "Cancelled",
]

ORDER_STATUS_TRANSITIONS = {
    "Pending": ["Confirmed", "Cancelled"],
    "Confirmed": ["Ready for Pickup", "Ready for Loading", "Cancelled"],
    "Ready for Pickup": ["Completed", "Cancelled"],
    "Ready for Loading": ["Loaded", "Cancelled"],
    "Loaded": ["Completed"],
    "Completed": [],
    "Cancelled": [],
}

EDITABLE_ORDER_STATUSES = {"Pending"}
# A customer may cancel until the seafood has been loaded for delivery.
CANCELLABLE_ORDER_STATUSES = {"Pending", "Confirmed", "Ready for Pickup", "Ready for Loading"}
OPTIMIZATION_ELIGIBLE_STATUSES = {"Ready for Loading"}

# Verified creation limits for reusable insulated seafood-box templates.
BOX_TEMPLATE_LIMITS = {
    "capacity_litre": (25, 350),
    "length_cm": (30.0, 130.0),
    "width_cm": (20.0, 90.0),
    "height_cm": (20.0, 80.0),
}
