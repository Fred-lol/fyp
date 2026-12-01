from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_status_save_refreshes_history_and_clears_note(monkeypatch):
    import bootstrap
    import components.navigation as navigation
    import components.tables as tables
    import services.order_service as orders

    state = {"status": "Pending", "history": [{"status": "Pending", "updated_at": None,
                                                 "updated_by_name": "Staff", "note": ""}]}

    def list_orders():
        return [{"order_id": 7, "customer_name": "Customer", "status": state["status"],
                 "total_weight_kg": 20.0, "collection_point": "Port", "updated_at": None}]

    def get_order(_order_id):
        return {**list_orders()[0], "history": list(state["history"])}

    def update_order(_order_id, status, _user_id, note):
        state["status"] = status
        state["history"].append({"status": status, "updated_at": None,
                                 "updated_by_name": "Staff", "note": note})
        return True, "Order status updated."

    monkeypatch.setattr(bootstrap, "bootstrap_app", lambda: None)
    monkeypatch.setattr(navigation, "staff_sidebar", lambda **_kwargs: None)
    monkeypatch.setattr(navigation, "require_staff", lambda: None)
    monkeypatch.setattr(tables, "render_dataframe", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(orders, "list_all_orders", list_orders)
    monkeypatch.setattr(orders, "get_order", get_order)
    monkeypatch.setattr(orders, "allowed_next_statuses", lambda status: ["Confirmed"] if status == "Pending" else [])
    monkeypatch.setattr(orders, "update_order_status", update_order)

    app = AppTest.from_file(Path("pages/order_status_management.py").resolve())
    app.session_state["user_id"] = 1
    app.run(timeout=15)
    assert not app.exception
    app.text_input(key="order_note_7").set_value("Packed").run()
    next(button for button in app.button if button.label == "Confirm Status Update").click().run()
    assert not app.exception
    assert state["history"][-1]["note"] == "Packed"
    assert state["status"] == "Confirmed"
    assert "order_note_7" not in app.session_state
