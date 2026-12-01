from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest


PRODUCT = {
    "product_id": 31,
    "product_name": "Test Mackerel",
    "category": "Fish",
    "description": "A detailed seafood description for catalogue testing.",
    "unit": "kg",
    "unit_price": 21.5,
    "stock_quantity": 60.0,
    "availability_status": "Available",
}


@pytest.fixture
def catalogue_app(monkeypatch):
    import bootstrap
    import components.navigation as navigation
    import services.favorites_service as favorites
    import services.order_service as orders
    import services.payment_service as payments
    import services.product_service as products

    customer_favorites = set()
    monkeypatch.setattr(bootstrap, "bootstrap_app", lambda: None)
    monkeypatch.setattr(navigation, "customer_sidebar", lambda: None)
    monkeypatch.setattr(navigation, "require_role", lambda *roles: None)
    monkeypatch.setattr(orders, "list_products", lambda *args: [dict(PRODUCT)])
    monkeypatch.setattr(orders, "product_categories", lambda: ["Fish"])
    monkeypatch.setattr(products, "get_product", lambda product_id: dict(PRODUCT) if int(product_id) == 31 else None)
    monkeypatch.setattr(favorites, "list_favorite_product_ids", lambda customer_id: set(customer_favorites))

    def set_favorite(customer_id, product_id, enabled):
        if enabled:
            customer_favorites.add(int(product_id))
        else:
            customer_favorites.discard(int(product_id))
        return True, "Favorite saved." if enabled else "Removed from favorites."

    monkeypatch.setattr(favorites, "set_favorite", set_favorite)

    def summary(items):
        lines = []
        for product_id, quantity in items:
            if int(product_id) == PRODUCT["product_id"]:
                lines.append({
                    **PRODUCT,
                    "quantity": float(quantity),
                    "line_total": float(quantity) * PRODUCT["unit_price"],
                })
        return {
            "items": lines,
            "total_weight_kg": sum(line["quantity"] for line in lines),
            "total_amount": sum(line["line_total"] for line in lines),
        }

    monkeypatch.setattr(payments, "checkout_summary", summary)
    app = AppTest.from_file(Path("pages/order_seafood.py").resolve())
    app.session_state["logged_in"] = True
    app.session_state["user_id"] = 8
    app.session_state["user_role"] = "Customer"
    app.session_state["cart"] = {}
    return app, customer_favorites


def test_view_details_opens_product_without_losing_customer_session(catalogue_app):
    app, _ = catalogue_app
    app.run()
    assert not app.exception
    assert len([button for button in app.button if button.label == "View Details"]) == 1
    assert not any(button.key == "product_image_31" for button in app.button)
    app.button(key="view_details_31").click().run()
    assert not app.exception
    assert app.session_state["logged_in"] is True
    assert app.session_state["user_id"] == 8
    assert app.session_state["user_role"] == "Customer"
    assert app.session_state["selected_seafood_id"] == 31
    assert app.button(key="back_to_catalogue")
    assert any(element.label == "Quantity (kg)" for element in app.number_input)


def test_favorite_persists_and_add_to_cart_returns_to_catalogue(catalogue_app):
    app, favorite_ids = catalogue_app
    app.run()
    filter_button = app.button(key="catalogue_favorites_filter")
    assert filter_button.label == "Favorites"
    assert filter_button.help == "Show only your saved favorites"
    app.text_input(key="catalogue_search").set_value("Mackerel").run()
    app.selectbox(key="catalogue_category").set_value("Fish").run()
    assert app.button(key="favorite_31").help == "Add to favorites"
    app.button(key="favorite_31").click().run()
    assert not app.exception
    assert favorite_ids == {31}
    assert app.session_state["favorite_product_ids"] == {31}

    app.button(key="catalogue_favorites_filter").click().run()
    assert app.session_state["catalogue_favorites_only"] is True
    assert app.button(key="catalogue_favorites_filter").label == "Favorites Only"
    assert app.session_state["catalogue_search"] == "Mackerel"
    assert app.session_state["catalogue_category"] == "Fish"
    assert len([button for button in app.button if button.label == "View Details"]) == 1

    app.button(key="view_details_31").click().run()
    assert app.session_state["selected_seafood_id"] == 31
    detail_favorite = app.button(key="detail_favorite")
    assert detail_favorite.label == ""
    assert detail_favorite.help == "Remove from favorites"
    app.button(key="detail_add_to_cart").click().run()
    assert not app.exception
    assert app.session_state.get("selected_seafood_id") is None
    assert app.session_state["cart"] == {31: 50.0}
    assert app.session_state["logged_in"] is True


def test_detail_quantity_starts_from_saved_cart_quantity_and_updates_subtotal(catalogue_app):
    app, _ = catalogue_app
    # Existing cart quantities survive initialization, but old quantities
    # below the new wholesale minimum cannot be resubmitted.
    app.session_state["cart"] = {31: 7.5}
    app.run()
    app.button(key="view_details_31").click().run()

    quantity = next(item for item in app.number_input if item.key == "cart_quantity_31")
    assert quantity.value == 7.5
    app.button(key="detail_add_to_cart").click().run()
    assert app.session_state["cart"][31] == 7.5
    assert "Minimum order" in app.session_state["detail_quantity_error"]

    quantity = next(item for item in app.number_input if item.key == "cart_quantity_31")
    quantity.set_value(50.5).run()
    assert app.session_state["cart"][31] == 7.5
    assert "detail_quantity_error" not in app.session_state
    app.button(key="detail_add_to_cart").click().run()
    assert app.session_state["cart"][31] == 50.5
    assert not app.exception


def test_invalid_cart_quantity_is_kept_and_reported_inline(catalogue_app):
    app, _ = catalogue_app
    app.run()
    app.button(key="view_details_31").click().run()
    app.number_input(key="cart_quantity_31").set_value(0.25).run()
    app.button(key="detail_add_to_cart").click().run()

    assert app.session_state["cart"] == {}
    assert app.session_state["cart_quantity_31"] == 0.25
    assert "0.5 kg increments" in app.session_state["detail_quantity_error"]
    assert not app.exception


def test_catalogue_explains_and_blocks_stock_below_wholesale_minimum(catalogue_app, monkeypatch):
    import services.order_service as orders
    import services.product_service as products

    understocked = {**PRODUCT, "stock_quantity": 49.5}
    monkeypatch.setattr(orders, "list_products", lambda *args: [dict(understocked)])
    monkeypatch.setattr(products, "get_product", lambda product_id: dict(understocked))
    app, _ = catalogue_app
    app.run()

    assert any("Insufficient stock to meet the minimum order quantity of 50 kg." in element.value
               for element in app.html)
    app.button(key="view_details_31").click().run()
    assert any("Insufficient stock to meet the minimum order quantity of 50 kg." in element.value
               for element in app.error)
    assert not any(button.key == "detail_add_to_cart" for button in app.button)
    assert app.session_state["cart"] == {}
    assert not app.exception


def test_detail_favorite_icon_toggles_and_stays_synchronized(catalogue_app):
    app, favorite_ids = catalogue_app
    app.run()
    app.button(key="view_details_31").click().run()

    favorite_button = app.button(key="detail_favorite")
    assert favorite_button.label == ""
    assert favorite_button.icon == ":material/favorite_border:"
    assert favorite_button.help == "Add to favorites"
    favorite_button.click().run()
    assert favorite_ids == {31}
    favorite_button = app.button(key="detail_favorite")
    assert favorite_button.icon == ":material/favorite:"
    assert favorite_button.help == "Remove from favorites"

    app.button(key="back_to_catalogue").click().run()
    assert app.button(key="favorite_31").help == "Remove from favorites"


def test_cart_popover_quantities_follow_cart_and_invalid_entry_does_not_commit(monkeypatch):
    import bootstrap
    import components.navigation as navigation
    import services.favorites_service as favorites
    import services.order_service as orders
    import services.payment_service as payments

    products = [
        {**PRODUCT, "product_id": product_id, "product_name": f"Seafood {product_id}", "stock_quantity": 400.0}
        for product_id in (31, 32, 33)
    ]
    product_map = {product["product_id"]: product for product in products}
    monkeypatch.setattr(bootstrap, "bootstrap_app", lambda: None)
    monkeypatch.setattr(navigation, "customer_sidebar", lambda: None)
    monkeypatch.setattr(navigation, "require_role", lambda *roles: None)
    monkeypatch.setattr(orders, "list_products", lambda *args: products)
    monkeypatch.setattr(orders, "product_categories", lambda: ["Fish"])
    monkeypatch.setattr(favorites, "list_favorite_product_ids", lambda customer_id: set())
    monkeypatch.setattr(favorites, "set_favorite", lambda *args: (True, "Favorite saved."))

    def summary(items):
        lines = []
        for product_id, quantity in items:
            product = product_map[int(product_id)]
            lines.append({
                **product,
                "quantity": float(quantity),
                "line_total": float(quantity) * product["unit_price"],
            })
        return {
            "items": lines,
            "total_weight_kg": sum(line["quantity"] for line in lines),
            "total_amount": sum(line["line_total"] for line in lines),
        }

    monkeypatch.setattr(payments, "checkout_summary", summary)
    app = AppTest.from_file(Path("pages/order_seafood.py").resolve())
    app.session_state["logged_in"] = True
    app.session_state["user_id"] = 8
    app.session_state["user_role"] = "Customer"
    app.session_state["cart"] = {31: 69.0, 32: 125.0, 33: 300.0}
    # Reproduce the bug: the sync markers agree with the cart, while the actual
    # widget state has been reset to an obsolete value.
    for product_id, quantity in app.session_state["cart"].items():
        if product_id != 31:
            app.session_state[f"cart_popover_quantity_{product_id}"] = 0.0
        app.session_state[f"_cart_popover_quantity_sync_{product_id}"] = quantity
    app.session_state["_cart_quantity_input_invalid"] = {31: True}
    app.session_state["cart_quantity_input_errors"] = {31: "Quantity must be at least 50 kg."}

    app.run()
    assert not app.exception
    assert [app.number_input(key=f"cart_popover_quantity_{pid}").value for pid in (31, 32, 33)] == [69.0, 125.0, 300.0]
    assert 31 not in app.session_state["cart_quantity_input_errors"]

    app.number_input(key="cart_popover_quantity_32").set_value(125.5).run()
    assert not app.exception
    assert app.session_state["cart"][32] == 125.5
    assert app.number_input(key="cart_popover_quantity_32").value == 125.5

    app.number_input(key="cart_popover_quantity_32").set_value(49.5).run()
    assert not app.exception
    assert app.session_state["cart"][32] == 125.5
    assert app.number_input(key="cart_popover_quantity_32").value == 49.5
    assert 32 in app.session_state["cart_quantity_input_errors"]

    app.number_input(key="cart_popover_quantity_32").set_value(126.0).run()
    assert not app.exception
    assert app.session_state["cart"][32] == 126.0
    assert 32 not in app.session_state["cart_quantity_input_errors"]

    app.session_state["cart"] = {33: 300.0, 31: 69.0, 32: 126.0}
    app.run()
    assert [app.number_input(key=f"cart_popover_quantity_{pid}").value for pid in (33, 31, 32)] == [300.0, 69.0, 126.0]
    assert sum(app.session_state["cart"].values()) == 495.0

    app.session_state["cart"].pop(31)
    app.run()
    assert app.session_state["cart"] == {33: 300.0, 32: 126.0}
    assert [app.number_input(key=f"cart_popover_quantity_{pid}").value for pid in (33, 32)] == [300.0, 126.0]
