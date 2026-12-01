"""Shared wholesale seafood quantity rules used by UI and order services."""

from decimal import Decimal, InvalidOperation
from math import isfinite

from constants import MIN_WHOLESALE_ORDER_KG, SEAFOOD_ORDER_STEP_KG


MIN_ORDER_QUANTITY_KG = Decimal(str(MIN_WHOLESALE_ORDER_KG))
MIN_ORDER_QUANTITY_LABEL = format(MIN_ORDER_QUANTITY_KG.normalize(), "f")
ORDER_QUANTITY_STEP_KG = Decimal(str(SEAFOOD_ORDER_STEP_KG))
ORDER_QUANTITY_ERROR = f"Minimum order is {MIN_ORDER_QUANTITY_LABEL} kg. Quantities must be in 0.5 kg increments."
INSUFFICIENT_MINIMUM_STOCK_ERROR = (
    f"Insufficient stock to meet the minimum order quantity of {MIN_ORDER_QUANTITY_LABEL} kg."
)


def normalize_order_quantity(value, *, allow_zero=False):
    """Return a one-decimal kg quantity, or ``None`` when it is invalid.

    Decimal arithmetic avoids accepting/rejecting a quantity based on binary
    floating-point residue. Zero is accepted only for order-item removal.
    """
    try:
        quantity = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not quantity.is_finite():
        return None
    if allow_zero and quantity == 0:
        return 0.0
    if quantity < MIN_ORDER_QUANTITY_KG:
        return None
    if quantity % ORDER_QUANTITY_STEP_KG != 0:
        return None
    try:
        normalized = float(quantity.quantize(Decimal("0.1")))
    except InvalidOperation:
        return None
    return normalized if isfinite(normalized) else None


def valid_order_quantity(value, *, allow_zero=False):
    return normalize_order_quantity(value, allow_zero=allow_zero) is not None


def validate_quantity_for_stock(value, stock_quantity, availability_status="Available", product_name="seafood"):
    """Validate a customer quantity against the latest rendered stock row."""
    if availability_status != "Available":
        return None, f"{product_name} is no longer available."
    try:
        stock = Decimal(str(stock_quantity or 0))
    except (InvalidOperation, TypeError, ValueError):
        return None, "Live stock could not be confirmed. Please refresh and try again."
    if not stock.is_finite() or stock < 0:
        return None, "Live stock could not be confirmed. Please refresh and try again."
    if stock < MIN_ORDER_QUANTITY_KG:
        return None, INSUFFICIENT_MINIMUM_STOCK_ERROR
    quantity = normalize_order_quantity(value)
    if quantity is None:
        return None, ORDER_QUANTITY_ERROR
    if Decimal(str(quantity)) > stock:
        return None, f"Only {stock:g} kg of {product_name} remains. Reduce the quantity."
    return quantity, None
