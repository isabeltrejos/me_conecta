from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from api.main import app
from api.realtime import send_webhook_notification
from api.routes.auth import reset_pin_rate_limit
from core.config import get_app_tz, get_settings
from domain.enums import OrderState, TechStatus
from starlette.websockets import WebSocketDisconnect


def test_auth_verify_pin_and_rate_limit(isolated_store):
    reset_pin_rate_limit()
    client = TestClient(app)
    assert client.post("/api/auth/verify-pin", json={"pin": "1234"}).status_code == 200
    for _ in range(5):
        assert client.post("/api/auth/verify-pin", json={"pin": "0000"}).status_code == 401
    # Sexto intento dentro de la ventana -> bloqueado 429
    assert client.post("/api/auth/verify-pin", json={"pin": "0000"}).status_code == 429
    reset_pin_rate_limit()


def test_pin_header_protects_rest_and_websocket_when_enabled(isolated_store):
    settings = get_settings()
    prev = settings.require_operator_pin_header
    settings.require_operator_pin_header = True
    try:
        client = TestClient(app)
        assert client.get("/api/dispatch/state").status_code == 401
        assert client.get("/api/customers/lookup?query=300111").status_code == 401
        assert (
            client.get("/api/dispatch/state", headers={"X-Operator-Pin": "1234"}).status_code == 200
        )
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/console") as ws:
                ws.receive_text()
        with client.websocket_connect("/ws/console?pin=1234") as ws:
            ws.send_text("ping")
            assert ws.receive_json()["type"] == "PONG"
    finally:
        settings.require_operator_pin_header = prev


def test_create_order_does_not_overwrite_existing_customer_profile(isolated_store):
    client = TestClient(app)
    today = datetime.now(get_app_tz()).replace(hour=9, minute=0, second=0, microsecond=0)
    base = {
        "order_type": "support",
        "address_raw": "Calle 75 Sur # 43A-20, Sabaneta",
        "time_window_start": today.isoformat(),
        "time_window_end": (today + timedelta(hours=2)).isoformat(),
    }
    r1 = client.post(
        "/api/orders",
        json={
            **base,
            "customer_name": "Cliente Original",
            "phone_whatsapp": "+573007778899",
            "lat": 6.1515,
            "lng": -75.6166,
            "pin_adjusted": True,
        },
    )
    assert r1.status_code == 200
    cid = r1.json()["order"]["customer_id"]

    r2 = client.post(
        "/api/orders",
        json={
            **base,
            "customer_name": "Nombre Sobrescrito",
            "phone_whatsapp": "+573007778899",
            "lat": 6.2000,
            "lng": -75.5800,
            "pin_adjusted": True,
        },
    )
    assert r2.status_code == 200
    assert r2.json()["order"]["customer_id"] == cid
    assert isolated_store.customers[cid].name == "Cliente Original"
    assert isolated_store.customers[cid].lat == 6.1515


def test_single_active_order_per_tech_and_coords_pair_validation(isolated_store):
    client = TestClient(app)
    r_seed = client.post(
        "/api/simulator/seed",
        json={"num_techs": 1, "num_orders": 3, "seed": 12, "auto_plan": True},
    )
    assigned = [
        o for o in r_seed.json()["result"]["state"]["orders"] if o["state"] == "assigned"
    ]
    assert len(assigned) >= 2

    # Lat sin lng -> 422
    assert (
        client.post(f"/api/orders/{assigned[0]['id']}/status", json={"state": "on_site", "lat": 6.15}).status_code
        == 422
    )

    # No permite dos órdenes activas simultáneas en el mismo técnico
    assert client.post(f"/api/orders/{assigned[0]['id']}/status", json={"state": "en_route"}).status_code == 200
    r_second = client.post(f"/api/orders/{assigned[1]['id']}/status", json={"state": "en_route"})
    assert r_second.status_code == 400
    assert "otra orden activa" in r_second.json()["detail"].lower()


def test_gps_ping_deduplication_and_websocket_broadcast(isolated_store):
    client = TestClient(app)
    r_seed = client.post(
        "/api/simulator/seed",
        json={"num_techs": 2, "num_orders": 4, "seed": 5, "auto_plan": True},
    )
    tech_id = r_seed.json()["result"]["state"]["technicians"][0]["id"]

    with client.websocket_connect("/ws/console") as ws:
        # Primer ping -> aceptado y transmitido por WS
        r1 = client.post(
            f"/api/technicians/{tech_id}/gps",
            json={"lat": 6.1515, "lng": -75.6166, "accuracy_m": 8.0},
        )
        assert r1.status_code == 200
        assert r1.json()["deduplicated"] is False
        msg = ws.receive_json()
        assert msg["type"] == "GPS_PING"
        assert msg["payload"]["tech_id"] == tech_id

        # Segundo ping casi idéntico en < 2 s y < 3 m -> deduplicado
        r2 = client.post(
            f"/api/technicians/{tech_id}/gps",
            json={"lat": 6.151505, "lng": -75.616605, "accuracy_m": 8.0},
        )
        assert r2.status_code == 200
        assert r2.json()["deduplicated"] is True

        # Ping con desplazamiento claro (> 3 m) -> transmitido
        r3 = client.post(
            f"/api/technicians/{tech_id}/gps",
            json={"lat": 6.1525, "lng": -75.6170, "accuracy_m": 6.0},
        )
        assert r3.status_code == 200
        assert r3.json()["deduplicated"] is False


def test_technician_order_lifecycle_and_promotion(isolated_store):
    client = TestClient(app)
    r_seed = client.post(
        "/api/simulator/seed",
        json={"num_techs": 1, "num_orders": 3, "seed": 12, "auto_plan": True},
    )
    state = r_seed.json()["result"]["state"]
    tech_id = state["technicians"][0]["id"]
    assigned = sorted(
        [o for o in state["orders"] if o["assigned_tech_id"] == tech_id],
        key=lambda x: x["sequence_index"] if x["sequence_index"] is not None else 999,
    )
    assert len(assigned) >= 2
    first_id = assigned[0]["id"]
    second_id = assigned[1]["id"]

    # En estado idle sí puede entrar a almuerzo y salir
    assert client.post(f"/api/technicians/{tech_id}/status", json={"status": "on_lunch"}).status_code == 200
    assert client.post(f"/api/technicians/{tech_id}/status", json={"status": "idle"}).status_code == 200

    # Iniciar ruta -> técnico pasa a en_route y NO puede ponerse en on_lunch
    r_en = client.post(f"/api/orders/{first_id}/status", json={"state": "en_route"})
    assert r_en.status_code == 200
    assert r_en.json()["order"]["state"] == "en_route"
    assert isolated_store.technicians[tech_id].status == TechStatus.EN_ROUTE
    assert client.post(f"/api/technicians/{tech_id}/status", json={"status": "on_lunch"}).status_code == 400

    # Llegué con GPS -> geo_confidence pasa a verified_gps
    r_site = client.post(
        f"/api/orders/{first_id}/status",
        json={"state": "on_site", "lat": 6.153, "lng": -75.615, "accuracy_m": 5.0},
    )
    assert r_site.status_code == 200
    assert r_site.json()["order"]["geo_confidence"] == "verified_gps"
    assert isolated_store.technicians[tech_id].status == TechStatus.ON_SITE

    # Completar -> segunda orden se promueve a sequence_index=0 e is_frozen=True
    with client.websocket_connect(f"/ws/technician/{tech_id}") as ws_tech:
        r_done = client.post(f"/api/orders/{first_id}/status", json={"state": "completed"})
        assert r_done.status_code == 200
        route_msg = ws_tech.receive_json()
        assert route_msg["type"] == "ROUTE_UPDATED"

    promoted = isolated_store.orders[second_id]
    assert promoted.sequence_index == 0
    assert promoted.is_frozen is True
    assert isolated_store.technicians[tech_id].status == TechStatus.IDLE


def test_delay_endpoint_and_cooldown(isolated_store):
    client = TestClient(app)
    r_seed = client.post(
        "/api/simulator/seed",
        json={"num_techs": 2, "num_orders": 4, "seed": 21, "auto_plan": True},
    )
    assigned = [o for o in r_seed.json()["result"]["state"]["orders"] if o["state"] == "assigned"]
    assert assigned
    target_id = assigned[0]["id"]
    orig_est = assigned[0]["estimated_duration_min"]

    # Primer delay inmediatamente después de seed -> cooldown omite reoptimización automática
    r_delay = client.post(f"/api/orders/{target_id}/delay", json={"extra_min_hint": 30})
    assert r_delay.status_code == 200
    body = r_delay.json()
    assert body["order"]["state"] == "delayed"
    assert body["order"]["estimated_duration_min"] == orig_est + 30
    assert body["reoptimization"]["trigger"].endswith("COOLDOWN_SKIPPED")


@pytest.mark.asyncio
async def test_watchdog_detects_dwell_exceeded_and_triggers_reopt(isolated_store):
    await isolated_store.seed(
        type(
            "SeedReq",
            (),
            {"num_techs": 2, "num_orders": 4, "seed": 17, "auto_plan": True},
        )()
    )
    order = next(o for o in isolated_store.orders.values() if o.state == OrderState.ASSIGNED)
    tech_id = order.assigned_tech_id
    assert tech_id is not None

    started = datetime.now(get_app_tz()) - timedelta(minutes=order.estimated_duration_min + 30)
    order.state = OrderState.ON_SITE
    order.is_frozen = True
    order.actual_start_at = started
    isolated_store.technicians[tech_id].status = TechStatus.ON_SITE
    isolated_store.redis_manager._local_last_reopt = 0.0

    triggered = await isolated_store.run_watchdog_tick()
    assert order.id in triggered
    assert order.state == OrderState.DELAYED
    assert order.needs_attention is True
    assert isolated_store.technicians[tech_id].status == TechStatus.DELAYED


@pytest.mark.asyncio
async def test_webhook_notification_status(monkeypatch):
    settings = get_settings()
    prev = settings.notification_webhook_url

    try:
        settings.notification_webhook_url = ""
        assert await send_webhook_notification({"event": "test"}) == "simulated"

        def ok_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"received": True})

        transport = httpx.MockTransport(ok_handler)
        orig_client = httpx.AsyncClient

        class PatchedClient(orig_client):
            def __init__(self, *args, **kwargs):
                kwargs["transport"] = transport
                super().__init__(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)
        settings.notification_webhook_url = "https://example.test/webhook"
        assert await send_webhook_notification({"event": "test"}) == "sent"
    finally:
        settings.notification_webhook_url = prev
