"""Customer seafood catalogue and cart workspace."""

import sys
from html import escape
from pathlib import Path

import streamlit as st

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from bootstrap import bootstrap_app
from components.cards import empty_cart
from components.navigation import customer_sidebar, require_role
from components.commerce import COMMERCE_CSS, product_card, product_details
from components.theme import apply_theme, page_header
from services.order_service import list_products, product_categories
from services.product_service import get_product
from services.favorites_service import list_favorite_product_ids, set_favorite
from services.payment_service import checkout_summary
from constants import ROLES
from services.quantity_service import (
    MIN_ORDER_QUANTITY_KG,
    ORDER_QUANTITY_STEP_KG,
    ORDER_QUANTITY_ERROR,
    INSUFFICIENT_MINIMUM_STOCK_ERROR,
    normalize_order_quantity,
    valid_order_quantity,
    validate_quantity_for_stock,
)


bootstrap_app()
st.set_page_config(page_title="Order Seafood | AquaLoad", page_icon="🐟", layout="wide")
apply_theme()
customer_sidebar()

st.html(COMMERCE_CSS)

page_header("Order Seafood", "Browse the current wholesale catalogue, add items to your cart, then review payment.", "Customer Ordering")

if "cart" not in st.session_state:
    st.session_state.cart = {}


def _catalogue_products(search: str, category: str) -> list[dict]:
    """Return available seafood and explain when stock misses the minimum.

    Available products remain visible even below the wholesale minimum so the
    customer can see why ordering is currently disabled.
    """
    return [
        product
        for product in list_products(search, category, "Available")
    ]


def _change_cart_quantity(product_id: int) -> None:
    quantity_key = f"cart_popover_quantity_{product_id}"
    errors = st.session_state.setdefault("cart_quantity_input_errors", {})
    raw_quantity = st.session_state.get(quantity_key)
    available, message = _cart_quantity_available(product_id, raw_quantity)
    if not available:
        errors[product_id] = message or ORDER_QUANTITY_ERROR
        st.session_state.setdefault("_cart_quantity_input_invalid", {})[product_id] = True
        return
    quantity = normalize_order_quantity(raw_quantity)
    st.session_state.cart[product_id] = quantity
    st.session_state[quantity_key] = quantity
    st.session_state[f"_cart_popover_quantity_sync_{product_id}"] = quantity
    st.session_state[f"cart_quantity_{product_id}"] = quantity
    st.session_state[f"_cart_quantity_detail_sync_{product_id}"] = quantity
    st.session_state.setdefault("_cart_quantity_input_invalid", {}).pop(product_id, None)
    errors.pop(product_id, None)


def _sync_cart_quantity_widget(product_id: int, cart_quantity: float) -> None:
    """Repair stale widget state without discarding an invalid value just entered.

    The cart is authoritative. The old guard compared only its sync marker to
    the cart quantity, so a stale widget value (including 0.0) survived whenever
    that marker had already been set to the right quantity.
    """
    quantity_key = f"cart_popover_quantity_{product_id}"
    sync_key = f"_cart_popover_quantity_sync_{product_id}"
    invalid_inputs = st.session_state.setdefault("_cart_quantity_input_invalid", {})
    if quantity_key not in st.session_state:
        # Streamlit removes widget state when this page/widget is not rendered,
        # while our validation marker survives navigation. A missing widget is
        # a fresh mount, so initialize it from the committed cart quantity.
        st.session_state[quantity_key] = float(cart_quantity)
        invalid_inputs.pop(product_id, None)
        st.session_state.setdefault("cart_quantity_input_errors", {}).pop(product_id, None)
        st.session_state[sync_key] = float(cart_quantity)
        return
    try:
        widget_quantity = float(st.session_state.get(quantity_key))
    except (TypeError, ValueError, OverflowError):
        widget_quantity = None

    widget_matches_cart = (
        widget_quantity is not None
        and abs(widget_quantity - float(cart_quantity)) < 1e-9
    )
    if not widget_matches_cart and not invalid_inputs.get(product_id):
        st.session_state[quantity_key] = float(cart_quantity)
    st.session_state[sync_key] = float(cart_quantity)


def _change_detail_quantity(product_id: int) -> None:
    """Keep inline quantity feedback until the entered value is valid."""
    quantity_key = f"cart_quantity_{product_id}"
    raw_quantity = st.session_state.get(quantity_key)
    available, message = _cart_quantity_available(product_id, raw_quantity, from_detail=True)
    if not available:
        st.session_state.detail_quantity_error = message or ORDER_QUANTITY_ERROR
        return
    st.session_state.pop("detail_quantity_error", None)


def _add_product_to_cart(product_id: int, product_name: str) -> None:
    quantity_key = f"cart_quantity_{product_id}"
    quantity = normalize_order_quantity(st.session_state.get(quantity_key))
    if quantity is None:
        st.session_state.detail_quantity_error = ORDER_QUANTITY_ERROR
        return
    available, message = _cart_quantity_available(product_id, quantity, from_detail=True)
    if not available:
        st.session_state.detail_quantity_error = message
        return
    verb = "quantity updated" if product_id in st.session_state.cart else "added to cart"
    st.session_state.catalogue_feedback = f"{product_name} {verb}."
    st.session_state.cart[product_id] = quantity
    st.session_state[quantity_key] = quantity
    st.session_state[f"_cart_quantity_detail_sync_{product_id}"] = quantity
    popover_key = f"cart_popover_quantity_{product_id}"
    st.session_state[popover_key] = quantity
    st.session_state[f"_cart_popover_quantity_sync_{product_id}"] = quantity
    st.session_state.setdefault("cart_quantity_errors", {}).pop(product_id, None)
    st.session_state.setdefault("cart_quantity_input_errors", {}).pop(product_id, None)
    st.session_state.setdefault("_cart_quantity_input_invalid", {}).pop(product_id, None)
    st.session_state.pop("detail_quantity_error", None)
    st.session_state.pop("selected_seafood_id", None)


def _open_product_details(product_id: int) -> None:
    # Opening a details view starts from the authoritative cart quantity (or
    # the wholesale minimum for a new item), never a leftover widget value.
    product_id = int(product_id)
    quantity = float(st.session_state.cart.get(product_id, MIN_ORDER_QUANTITY_KG))
    st.session_state[f"cart_quantity_{product_id}"] = quantity
    st.session_state[f"_cart_quantity_detail_sync_{product_id}"] = quantity
    st.session_state.pop("detail_quantity_error", None)
    st.session_state.selected_seafood_id = product_id


def _back_to_catalogue() -> None:
    st.session_state.pop("selected_seafood_id", None)


def _toggle_favorite(product_id: int) -> None:
    """Persist a favorite and update this customer's current session view."""
    favorites = set(st.session_state.get("favorite_product_ids", set()))
    favorite = int(product_id) not in favorites
    ok, message = set_favorite(st.session_state.user_id, int(product_id), favorite)
    if ok:
        if favorite:
            favorites.add(int(product_id))
        else:
            favorites.discard(int(product_id))
        st.session_state.favorite_product_ids = favorites
        st.session_state.catalogue_feedback = message
    else:
        st.session_state.catalogue_error = message


def _toggle_favorites_filter() -> None:
    st.session_state.catalogue_favorites_only = not st.session_state.get(
        "catalogue_favorites_only", False
    )


def _cart_quantity_available(product_id, quantity, *, from_detail=False):
    """Validate against the fresh stock snapshot already loaded for this view.

    The cart summary is refreshed once on each fragment render and the payment
    transaction performs a final row-locked check. Reusing this snapshot avoids
    a second database round trip for every +/- click.
    """
    if from_detail:
        snapshot = st.session_state.get("_product_stock_snapshot", {}).get(int(product_id))
    else:
        snapshot = st.session_state.get("_cart_stock_snapshot", {}).get(int(product_id))
    if not snapshot:
        return False, "Stock could not be confirmed. Refresh the catalogue and try again."
    normalized, message = validate_quantity_for_stock(
        quantity,
        snapshot.get("stock_quantity"),
        snapshot.get("availability_status"),
        snapshot.get("product_name") or "This seafood",
    )
    return (normalized is not None), message or ""


@st.fragment
def ordering_workspace() -> None:
    # Fragment interactions repeat only this section. Recheck authorization
    # here too, so an expired/cleared session never exposes the detail panel.
    require_role(ROLES["CUSTOMER"])
    filters, category_filter, favorites_filter, cart_action = st.columns([2.1, 1, .92, .68], vertical_alignment="bottom")
    with filters:
        search = st.text_input("Search seafood", placeholder="Search by seafood name", key="catalogue_search")
    with category_filter:
        category = st.selectbox("Category", ["All"] + product_categories(), key="catalogue_category")
    with favorites_filter:
        favorites_only = st.session_state.get("catalogue_favorites_only", False)
        with st.container(key="catalogue_favorites_active" if favorites_only else "catalogue_favorites_inactive"):
            st.button(
                "Favorites Only" if favorites_only else "Favorites",
                key="catalogue_favorites_filter",
                icon=":material/favorite:" if favorites_only else ":material/favorite_border:",
                help="Show all seafood" if favorites_only else "Show only your saved favorites",
                type="tertiary",
                on_click=_toggle_favorites_filter,
                use_container_width=True,
            )
    with cart_action:
        cart_summary_error = None
        try:
            cart_summary = checkout_summary(list(st.session_state.cart.items()))
        except Exception:
            cart_summary = {"items": [], "total_weight_kg": 0, "total_amount": 0}
            cart_summary_error = "Your cart could not be refreshed. Check your connection and try again."
        stock_snapshot = {}
        for line in cart_summary["items"]:
            product_id = int(line["product_id"])
            stock_snapshot[product_id] = {
                "product_name": line["product_name"],
                "stock_quantity": line["stock_quantity"],
                "availability_status": line["availability_status"],
            }
        st.session_state._cart_stock_snapshot = stock_snapshot
        with st.popover(f"Cart ({len(cart_summary['items'])})", icon=":material/shopping_cart:", help="Review cart", use_container_width=True):
            with st.container(key="cart_panel"):
                st.subheader("Your Cart", anchor=False)
                if cart_summary_error:
                    st.error(cart_summary_error)
                elif not cart_summary["items"]:
                    empty_cart()
                else:
                    for line in cart_summary["items"]:
                        product_id = int(line["product_id"])
                        line_quantity = float(line["quantity"])
                        line_stock = float(line["stock_quantity"])
                        quantity_errors = st.session_state.setdefault("cart_quantity_errors", {})
                        if line["availability_status"] != "Available":
                            quantity_errors[product_id] = "This seafood is no longer available. Remove it or wait until it is available again."
                        elif line_stock < float(MIN_ORDER_QUANTITY_KG):
                            quantity_errors[product_id] = INSUFFICIENT_MINIMUM_STOCK_ERROR
                        elif not valid_order_quantity(line_quantity):
                            quantity_errors[product_id] = ORDER_QUANTITY_ERROR
                        elif line_quantity > line_stock + 1e-9:
                            quantity_errors[product_id] = f"Only {line_stock:g} kg of {line['product_name']} remains. Reduce the quantity before checkout."
                        elif quantity_errors.get(product_id):
                            quantity_errors.pop(product_id, None)
                        with st.container(key=f"cart_line_{line['product_id']}"):
                            st.html(f'<div class="aq-cart-line-title"><strong>{escape(line["product_name"])}</strong><strong>RM {line["line_total"]:,.2f}</strong></div>')
                            st.caption(f"RM {line['unit_price']:,.2f} / {line['unit']} · {line['quantity']:g} {line['unit']} · Subtotal RM {line['line_total']:,.2f}")
                            quantity_col, remove_col = st.columns([5, .75], vertical_alignment="bottom")
                            with quantity_col:
                                quantity_key = f"cart_popover_quantity_{line['product_id']}"
                                _sync_cart_quantity_widget(product_id, line_quantity)
                                st.number_input(
                                    f"Quantity for {line['product_name']} ({line['unit']})", min_value=0.0,
                                    max_value=max(float(MIN_ORDER_QUANTITY_KG), line_stock, line_quantity),
                                    step=float(ORDER_QUANTITY_STEP_KG), format="%.1f", key=quantity_key,
                                    on_change=_change_cart_quantity, args=(line["product_id"],),
                                )
                                if quantity_errors.get(product_id):
                                    st.error(quantity_errors[product_id])
                                elif input_error := st.session_state.setdefault("cart_quantity_input_errors", {}).get(product_id):
                                    st.error(input_error)
                            with remove_col:
                                if st.button(":material/delete:", key=f"remove_cart_item_{line['product_id']}", help=f"Remove {line['product_name']} from cart", type="tertiary"):
                                    st.session_state.cart.pop(line["product_id"], None)
                                    st.session_state.pop(f"cart_popover_quantity_{line['product_id']}", None)
                                    st.session_state.pop(f"_cart_popover_quantity_sync_{line['product_id']}", None)
                                    st.session_state.pop(f"cart_quantity_{line['product_id']}", None)
                                    st.session_state.pop(f"_cart_quantity_detail_sync_{line['product_id']}", None)
                                    st.session_state.setdefault("cart_quantity_errors", {}).pop(product_id, None)
                                    st.session_state.setdefault("cart_quantity_input_errors", {}).pop(product_id, None)
                                    st.session_state.setdefault("_cart_quantity_input_invalid", {}).pop(product_id, None)
                                    st.session_state.catalogue_feedback = f"{line['product_name']} removed from cart."
                                    st.rerun(scope="fragment")
                    st.html(f"""<div class="aq-cart-totals"><strong>Total seafood weight</strong><div>{cart_summary['total_weight_kg']:g} kg</div><div class="aq-cart-total-amount">RM {cart_summary['total_amount']:,.2f}</div></div>""")
                    if st.button("Proceed to payment", type="primary", use_container_width=True, key="cart_proceed_payment"):
                        invalid = [line for line in cart_summary["items"] if line["availability_status"] != "Available" or line["stock_quantity"] < float(MIN_ORDER_QUANTITY_KG) or not valid_order_quantity(line["quantity"]) or line["quantity"] > line["stock_quantity"] + 1e-9]
                        if cart_summary_error:
                            st.error(cart_summary_error)
                        elif invalid or st.session_state.get("cart_quantity_errors") or st.session_state.get("cart_quantity_input_errors"):
                            st.error("Resolve the highlighted quantity or stock issues before payment.")
                        else:
                            st.session_state.checkout_cart = list(st.session_state.cart.items())
                            # Refresh prices, stock and collection points even when
                            # a previous checkout had the same item/quantity tuple.
                            for key in ("checkout_fingerprint", "checkout_snapshot", "checkout_token", "checkout_points"):
                                st.session_state.pop(key, None)
                            st.switch_page("pages/payment.py")

    if message := st.session_state.pop("catalogue_feedback", None):
        st.success(message)
    if message := st.session_state.pop("catalogue_error", None):
        st.error(message)

    selected_id = st.session_state.get("selected_seafood_id")
    if selected_id is not None:
        # Resolve by id instead of searching the filtered card list. This
        # preserves the catalogue filters and keeps navigation inside the
        # same authenticated Streamlit session.
        try:
            selected = get_product(int(selected_id))
        except (TypeError, ValueError):
            selected = None
        if selected is not None:
            st.session_state.setdefault("_product_stock_snapshot", {})[int(selected_id)] = {
                "product_name": selected.get("product_name"),
                "stock_quantity": selected.get("stock_quantity"),
                "availability_status": selected.get("availability_status"),
            }
        if (selected is None or selected.get("availability_status") != "Available"
                or float(selected.get("stock_quantity") or 0) < float(MIN_ORDER_QUANTITY_KG)):
            message = (INSUFFICIENT_MINIMUM_STOCK_ERROR
                       if selected is not None and selected.get("availability_status") == "Available"
                       else "This seafood is no longer available. Return to the catalogue to choose another item.")
            st.error(message)
            st.button("Back to Catalogue", on_click=_back_to_catalogue, key="back_to_catalogue_unavailable")
            return
        st.button("Back to Catalogue", icon=":material/arrow_back:", on_click=_back_to_catalogue, key="back_to_catalogue")
        product_details(
            selected,
            PROJECT_DIR,
            _add_product_to_cart,
            on_quantity_change=_change_detail_quantity,
            is_favorite=int(selected_id) in set(st.session_state.get("favorite_product_ids", set())),
            on_favorite=_toggle_favorite,
        )
        return

    products = _catalogue_products(search, category)
    favorite_ids = set(st.session_state.get("favorite_product_ids", set()))
    if favorites_only:
        products = [product for product in products if int(product["product_id"]) in favorite_ids]
    if not products:
        if favorites_only and not favorite_ids:
            st.info("You have not saved any seafood to Favorites yet. Use the heart on a product to save it here.")
        elif favorites_only:
            st.info("No available seafood matches your favorites and current search or category.")
        else:
            st.info("No seafood is currently available for this search or category. Please check again after stock is replenished.")
        return

    with st.container(key="catalogue_grid"):
        for product in products:
            product_card(
                product,
                PROJECT_DIR,
                _open_product_details,
                is_favorite=int(product["product_id"]) in favorite_ids,
                on_favorite=_toggle_favorite,
            )



favorite_owner = st.session_state.get("user_id")
if st.session_state.get("_favorite_owner") != favorite_owner:
    st.session_state.favorite_product_ids = list_favorite_product_ids(favorite_owner)
    st.session_state._favorite_owner = favorite_owner

ordering_workspace()
