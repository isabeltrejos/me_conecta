from datetime import datetime, time, timezone
from fastapi.testclient import TestClient
import httpx
import pytest

from api.main import app
from domain.enums import GeoConfidence, OrderState, OrderType, Priority, TechStatus, VehicleType
from routing.geocoding import GeocodingService
from simulator.generator import SimCustomer, SimOrder, SimTechnician


@pytest.mark.asyncio
async def test_classify_zone_prefers_postgis_and_falls_back(isolated_store, monkeypatch):
    # Cuando PostGIS responde ok=True y encuentra zona
    async def mock_pg_hit(lat: float, lng: float):
        return True, "envigado"

    monkeypatch.setattr(isolated_store.repository, "classify_zone_postgis", mock_pg_hit)
    assert await isolated_store.classify_zone_async(6.1515, -75.6166) == "envigado"

    # Cuando PostGIS responde ok=True pero el punto está fuera de cobertura (None) -> respeta None
    async def mock_pg_outside(lat: float, lng: float):
        return True, None

    monkeypatch.setattr(isolated_store.repository, "classify_zone_postgis", mock_pg_outside)
    assert await isolated_store.classify_zone_async(6.1515, -75.6166) is None

    # Cuando PostGIS está caído (ok=False) -> cae a Shapely
    async def mock_pg_down(lat: float, lng: float):
        return False, None

    monkeypatch.setattr(isolated_store.repository, "classify_zone_postgis", mock_pg_down)
    assert await isolated_store.classify_zone_async(6.1515, -75.6166) == "sabaneta"


@pytest.mark.asyncio
async def test_geocoding_service_uses_and_saves_pg_cache(monkeypatch):
    saved: list[tuple[str, float, float, str]] = []

    class FakeRepo:
        async def get_cached_geocode(self, norm: str):
            if norm == "calle cacheada":
                return 6.161, -75.601, "photon"
            return None

        async def save_cached_geocode(self, norm: str, lat: float, lng: float, source: str):
            saved.append((norm, lat, lng, source))
            return True

    def fake_photon(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"features": [{"geometry": {"coordinates": [-75.612, 6.154]}}]},
        )

    transport = httpx.MockTransport(fake_photon)
    orig_client = httpx.AsyncClient

    class PatchedClient(orig_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)

    svc = GeocodingService(offline_mode=False, repository=FakeRepo())
    r_cache = await svc.geocode("Calle Cacheada")
    assert r_cache.source == "cache"
    assert r_cache.lat == 6.161 and r_cache.lng == -75.601

    r_photon = await svc.geocode("Carrera 45 # 71 Sur, Sabaneta")
    assert r_photon.source == "photon"
    assert len(saved) == 1
    assert saved[0][0] == "carrera 45 # 71 sur, sabaneta"


def test_health_and_zones_source_report_postgres_status(isolated_store, monkeypatch):
    client = TestClient(app)
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert "postgres_online" in r_health.json()
    assert r_health.json()["postgres_online"] is False

    r_zones_fallback = client.get("/api/zones")
    assert r_zones_fallback.status_code == 200
    assert r_zones_fallback.json()["source"] == "local_fallback"

    async def fake_pg_zones():
        return {"type": "FeatureCollection", "features": []}

    monkeypatch.setattr(isolated_store.repository, "get_zones_geojson", fake_pg_zones)
    r_zones_pg = client.get("/api/zones")
    assert r_zones_pg.status_code == 200
    assert r_zones_pg.json()["source"] == "postgis"


@pytest.mark.asyncio
async def test_hydrate_from_db_restores_state_and_counter(isolated_store, monkeypatch):
    now = datetime.now(timezone.utc)
    fake_tech = SimTechnician(
        id="11111111-1111-1111-1111-111111111111",
        name="Tech DB",
        vehicle_type=VehicleType.MOTO,
        has_heights_cert=True,
        max_routers=6,
        home_zone="sabaneta",
        shift_start=time(8, 0),
        shift_end=time(17, 0),
        lunch_start=time(12, 30),
        lunch_duration_min=60,
        start_lat=6.1515,
        start_lng=-75.6166,
        current_lat=6.1515,
        current_lng=-75.6166,
        status=TechStatus.IDLE,
    )
    fake_cust = SimCustomer(
        id="22222222-2222-2222-2222-222222222222",
        name="Cliente DB",
        phone_whatsapp="+573001110000",
        document_id="1036000001",
        address_raw="Calle 1",
        address_hint="Frente al parque",
        lat=6.1515,
        lng=-75.6166,
    )
    fake_order = SimOrder(
        id="33333333-3333-3333-3333-333333333333",
        tracking_code="MEC-5500",
        customer_id=fake_cust.id,
        customer_name=fake_cust.name,
        customer_phone=fake_cust.phone_whatsapp,
        order_type=OrderType.SUPPORT,
        property_type=None,
        priority=Priority.STANDARD,
        requires_heights=False,
        requires_van=False,
        routers_needed=1,
        address_raw="Calle 1",
        address_hint="Frente al parque",
        observations=None,
        lat=6.1515,
        lng=-75.6166,
        geo_confidence=GeoConfidence.HIGH,
        zone="sabaneta",
        time_window_start=now,
        time_window_end=now,
        estimated_duration_min=40,
        state=OrderState.PENDING,
    )

    async def fake_check():
        return True

    async def fake_seed_zones():
        return True

    async def fake_snapshot():
        return [fake_tech], [fake_cust], [fake_order], [], []

    monkeypatch.setattr(isolated_store.repository, "check_connection", fake_check)
    monkeypatch.setattr(isolated_store.repository, "ensure_zones_seeded", fake_seed_zones)
    monkeypatch.setattr(isolated_store.repository, "load_snapshot", fake_snapshot)

    ok = await isolated_store.hydrate_from_db()
    assert ok is True
    assert fake_tech.id in isolated_store.technicians
    assert fake_order.id in isolated_store.orders
    assert isolated_store._order_counter >= 5500
