from datetime import datetime, timedelta
from fastapi.testclient import TestClient

from api.main import app
from core.config import get_app_tz


def test_phase1_api_flow(isolated_store):
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_zones = client.get("/api/zones")
    assert r_zones.status_code == 200
    assert len(r_zones.json()["zones"]["features"]) == 6

    r_seed = client.post(
        "/api/simulator/seed",
        json={"num_techs": 4, "num_orders": 10, "seed": 7, "auto_plan": True},
    )
    assert r_seed.status_code == 200
    plan_res = r_seed.json()["result"]
    assert plan_res["assigned_count"] > 0

    today = datetime.now(get_app_tz()).replace(hour=9, minute=0, second=0, microsecond=0)
    tw_start = today.isoformat()
    tw_end = (today + timedelta(hours=2)).isoformat()

    # Crear orden Local / Pyme sin ajuste de pin -> vip_pyme + Pin Check requerido
    r_order = client.post(
        "/api/orders",
        json={
            "customer_name": "Panadería La 75",
            "phone_whatsapp": "+573001112233",
            "order_type": "installation",
            "property_type": "local_pyme",
            "address_raw": "Calle 75 Sur # 43A-20, Sabaneta",
            "address_hint": "Frente al parque",
            "observations": "Acceso por poste y 3er piso",
            "time_window_start": tw_start,
            "time_window_end": tw_end,
            "is_urgent_today": True,
        },
    )
    assert r_order.status_code == 200
    created = r_order.json()
    assert created["order"]["priority"] == "vip_pyme"
    assert created["order"]["requires_heights"] is True
    assert created["pin_check_required"] is True
    code = created["order"]["tracking_code"]

    # Confirmar Pin Check
    r_pin = client.patch(
        f"/api/orders/track/{code}/pin",
        json={"lat": 6.1518, "lng": -75.6164},
    )
    assert r_pin.status_code == 200
    assert r_pin.json()["order"]["geo_confidence"] == "verified_gps"
    assert r_pin.json()["order"]["zone"] == "sabaneta"


def test_create_order_validates_window_and_reuses_customer(isolated_store):
    client = TestClient(app)
    today = datetime.now(get_app_tz()).replace(hour=10, minute=0, second=0, microsecond=0)

    # Ventana inválida (fin <= inicio) -> 422
    r_bad = client.post(
        "/api/orders",
        json={
            "customer_name": "Cliente Inválido",
            "phone_whatsapp": "+573009990001",
            "order_type": "support",
            "address_raw": "Calle 75 Sur # 43A-20, Sabaneta",
            "time_window_start": today.isoformat(),
            "time_window_end": today.isoformat(),
        },
    )
    assert r_bad.status_code == 422

    # Crear dos órdenes con el mismo teléfono reutiliza el cliente
    payload = {
        "customer_name": "Cliente Recurrente",
        "phone_whatsapp": "+573001234567",
        "document_id": "1036999888",
        "order_type": "support",
        "address_raw": "Calle 75 Sur # 43A-20, Sabaneta",
        "time_window_start": today.isoformat(),
        "time_window_end": (today + timedelta(hours=2)).isoformat(),
    }
    r1 = client.post("/api/orders", json=payload)
    r2 = client.post("/api/orders", json=payload)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["order"]["customer_id"] == r2.json()["order"]["customer_id"]
    assert len(isolated_store.customers) == 1


def test_mixed_dates_order_does_not_crash_solver(isolated_store):
    client = TestClient(app)
    client.post(
        "/api/simulator/seed",
        json={"num_techs": 3, "num_orders": 6, "seed": 11, "auto_plan": True},
    )
    # Orden de otra fecha (15 días antes o después) no debe lanzar CP Solver fail
    r_old = client.post(
        "/api/orders",
        json={
            "customer_name": "Orden Otra Fecha",
            "phone_whatsapp": "+573005556677",
            "order_type": "installation",
            "address_raw": "Calle 75 Sur # 43A-20, Sabaneta",
            "time_window_start": "2026-12-15T09:00:00Z",
            "time_window_end": "2026-12-15T11:00:00Z",
            "is_urgent_today": True,
        },
    )
    assert r_old.status_code == 200
    # Queda intacta en pending sin tumbar la API
    assert r_old.json()["order"]["state"] == "pending"


def test_slots_availability_filters_by_date(isolated_store):
    client = TestClient(app)
    client.post(
        "/api/simulator/seed",
        json={"num_techs": 1, "num_orders": 8, "seed": 3, "auto_plan": False},
    )
    today_str = datetime.now(get_app_tz()).date().isoformat()
    tomorrow_str = (datetime.now(get_app_tz()).date() + timedelta(days=1)).isoformat()

    r_today = client.get(f"/api/slots/availability?date={today_str}")
    r_tomorrow = client.get(f"/api/slots/availability?date={tomorrow_str}")
    assert r_today.status_code == 200 and r_tomorrow.status_code == 200
    assert r_tomorrow.json()["slots"][0]["remaining_capacity_min"] == 240
    assert (
        r_today.json()["slots"][0]["remaining_capacity_min"]
        < r_tomorrow.json()["slots"][0]["remaining_capacity_min"]
    )


def test_manual_assign_enforces_hard_constraints(isolated_store):
    client = TestClient(app)
    client.post(
        "/api/simulator/seed",
        json={"num_techs": 2, "num_orders": 2, "seed": 1, "auto_plan": False},
    )
    # Garantizar un técnico sin alturas y en moto
    tech_moto = next(iter(isolated_store.technicians.values()))
    tech_moto.has_heights_cert = False
    tech_moto.vehicle_type = tech_moto.vehicle_type.MOTO

    order = next(iter(isolated_store.orders.values()))
    order.requires_heights = True
    order.state = order.state.PENDING

    r_fail = client.post(
        f"/api/orders/{order.id}/assign",
        json={"tech_id": tech_moto.id},
    )
    assert r_fail.status_code == 400
    assert "alturas" in r_fail.json()["detail"].lower()


def test_delay_without_eta_preserves_needs_attention_after_reopt(isolated_store):
    client = TestClient(app)
    r_seed = client.post(
        "/api/simulator/seed",
        json={"num_techs": 3, "num_orders": 6, "seed": 9, "auto_plan": True},
    )
    assigned_orders = [
        o for o in r_seed.json()["result"]["state"]["orders"] if o["state"] == "assigned"
    ]
    assert assigned_orders
    target = assigned_orders[0]

    # Simular que ya transcurrió el cooldown para verificar que tras reoptimizar se preserva needs_attention
    isolated_store.redis_manager._local_last_reopt = 0.0

    r_delay = client.post(
        "/api/simulator/inject-event",
        json={
            "event_type": "TECH_DELAY_REPORTED",
            "order_id": target["id"],
            "extra_min_hint": None,
        },
    )
    assert r_delay.status_code == 200
    updated_orders = r_delay.json()["result"]["state"]["orders"]
    delayed = next(o for o in updated_orders if o["id"] == target["id"])
    assert delayed["state"] == "delayed"
    assert delayed["needs_attention"] is True
    assert "sin tiempo estimado" in (delayed["attention_reason"] or "").lower()
