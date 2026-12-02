from services import optimization_service as service


def _lorry(length=100, width=100, height=100, max_weight=1000):
    return {"lorry_id": 1, "status": "Available", "internal_length": length,
            "internal_width": width, "internal_height": height, "max_weight": max_weight}


def _box(length=20, width=30, height=20):
    return {"box_name": "Insulated Box", "length": length, "width": width,
            "height": height, "loaded_weight": 30}


def test_preflight_rejects_oversized_box_before_search(monkeypatch):
    monkeypatch.setattr(service, "get_lorry", lambda _: _lorry())
    monkeypatch.setattr(service, "_collection_point_for_orders", lambda _: (1, "Port"))
    monkeypatch.setattr(service, "build_box_instances", lambda _: [_box(110, 30, 20)])
    monkeypatch.setattr(service, "generate_plan", lambda *_: (_ for _ in ()).throw(AssertionError("search ran")))
    result = service.preview_optimization(1, [1])
    assert not result["success"] and "cannot fit" in result["message"]


def test_preflight_accepts_horizontal_rotation(monkeypatch):
    monkeypatch.setattr(service, "get_lorry", lambda _: _lorry(length=50, width=100))
    monkeypatch.setattr(service, "_collection_point_for_orders", lambda _: (1, "Port"))
    monkeypatch.setattr(service, "build_box_instances", lambda _: [{
        **_box(90, 40, 20), "order_id": 1, "box_profile_id": 1,
        "box_instance": 1,
    }])
    optimizer_options = {}
    def generate(_lorry, _boxes, **kwargs):
        optimizer_options.update(kwargs)
        return {"success": True, "placements": []}
    monkeypatch.setattr(service, "generate_plan", generate)
    result = service.preview_optimization(1, [1])
    assert result["success"]
    assert optimizer_options == {"time_limit_seconds": 9.5, "use_ml": True, "refine": True}
    assert result["input_fingerprint"]


def test_preflight_rejects_excess_volume_before_search(monkeypatch):
    monkeypatch.setattr(service, "get_lorry", lambda _: _lorry())
    monkeypatch.setattr(service, "_collection_point_for_orders", lambda _: (1, "Port"))
    monkeypatch.setattr(service, "build_box_instances", lambda _: [_box(80, 80, 80), _box(80, 80, 80)])
    monkeypatch.setattr(service, "generate_plan", lambda *_: (_ for _ in ()).throw(AssertionError("search ran")))
    result = service.preview_optimization(1, [1])
    assert not result["success"] and "cargo volume" in result["message"]


def _requirement(quantity=1, length=60, width=60, height=60):
    return {"order_id": 1, "box_profile_id": 1, "quantity": quantity,
            "box_name": "60L Insulated Box", "length": length, "width": width,
            "height": height, "loaded_weight_per_box": 20}


def test_physical_fit_rejects_volume_safe_but_unpackable_boxes():
    status, message = service.assess_lorry_fit(_lorry(), [_requirement(quantity=2)])
    assert status == "unverified"
    assert "No complete arrangement" in message
    assert "inconclusive" in message


def test_physical_fit_verifies_complete_arrangement():
    status, message = service.assess_lorry_fit(_lorry(), [_requirement(quantity=2, length=50, width=50, height=50)])
    assert status == "suitable"
    assert "independent physical validation" in message


def test_physical_fit_rejects_weight_before_search(monkeypatch):
    monkeypatch.setattr(service, "generate_plan", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("search ran")))
    status, message = service.assess_lorry_fit(_lorry(max_weight=10), [_requirement()])
    assert status == "unsuitable"
    assert "Loading capacity exceeded" in message


def test_quick_fit_uses_current_optimizer_and_treats_timeout_as_inconclusive(monkeypatch):
    calls = []

    def timed_out(*args, **kwargs):
        calls.append(kwargs)
        return {"success": False, "message": "bounded search timed out"}

    monkeypatch.setattr(service, "generate_plan", timed_out)
    status, message = service.assess_lorry_fit(_lorry(), [_requirement()])

    assert status == "unverified"
    assert "inconclusive" in message
    assert calls == [{"time_limit_seconds": 1.0, "use_ml": True, "refine": False}]


def test_quick_fit_accepts_only_a_complete_validated_arrangement(monkeypatch):
    monkeypatch.setattr(service, "generate_plan", lambda *_args, **_kwargs: {"success": True})
    status, message = service.assess_lorry_fit(_lorry(), [_requirement()])
    assert status == "suitable"
    assert "independent physical validation" in message
