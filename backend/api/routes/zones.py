from fastapi import APIRouter
from api.service import store_service
from core.config import get_settings
from domain.zones_data import zones_as_geojson

router = APIRouter(prefix="/api", tags=["zones"])


@router.get("/zones")
async def get_zones() -> dict:
    settings = get_settings()
    zones_fc = await store_service.repository.get_zones_geojson()
    source = "postgis" if zones_fc is not None else "local_fallback"
    return {
        "depot": {
            "name": settings.depot_name,
            "lat": settings.depot_lat,
            "lng": settings.depot_lng,
        },
        "source": source,
        "zones": zones_fc if zones_fc is not None else zones_as_geojson(),
    }
