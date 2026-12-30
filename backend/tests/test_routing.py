import httpx
import pytest

from domain.enums import VehicleType
from routing.valhalla_client import RoutingService


@pytest.mark.asyncio
async def test_valhalla_costing_and_fallback_matrix():
    svc = RoutingService(offline_mode=True)
    assert svc.costing_for_vehicle(VehicleType.MOTO) == "motorcycle"
    assert svc.costing_for_vehicle(VehicleType.CAMIONETA) == "auto"

    coords = [(6.1515, -75.6166), (6.1759, -75.5917)]
    moto_res = await svc.get_matrix(coords, VehicleType.MOTO)
    van_res = await svc.get_matrix(coords, VehicleType.CAMIONETA)

    assert moto_res.source == "fallback_haversine"
    assert moto_res.durations_sec[0][1] > 0
    assert van_res.durations_sec[0][1] > moto_res.durations_sec[0][1]


@pytest.mark.asyncio
async def test_valhalla_response_parsing(monkeypatch):
    def fake_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/sources_to_targets"
        return httpx.Response(
            200,
            json={
                "sources_to_targets": [
                    [{"time": 0, "distance": 0}, {"time": 420, "distance": 3.4}],
                    [{"time": 430, "distance": 3.5}, {"time": 0, "distance": 0}],
                ]
            },
        )

    transport = httpx.MockTransport(fake_handler)
    orig_client = httpx.AsyncClient

    class PatchedClient(orig_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedClient)

    svc = RoutingService(valhalla_url="http://valhalla:8002")
    res = await svc.get_matrix([(6.15, -75.61), (6.17, -75.59)], VehicleType.MOTO)
    assert res.source == "valhalla"
    assert res.durations_sec[0][1] == 420
    assert res.distances_m[0][1] == 3400


@pytest.mark.asyncio
async def test_routing_local_cache_is_bounded():
    svc = RoutingService(offline_mode=True, max_cache_size=2)
    await svc.get_matrix([(6.15, -75.61), (6.16, -75.61)], VehicleType.MOTO)
    await svc.get_matrix([(6.15, -75.61), (6.17, -75.61)], VehicleType.MOTO)
    await svc.get_matrix([(6.15, -75.61), (6.18, -75.61)], VehicleType.MOTO)
    assert len(svc._local_cache) == 2
