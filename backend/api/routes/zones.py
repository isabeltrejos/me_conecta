from fastapi import APIRouter
from core.config import get_settings
from domain.zones_data import zones_as_geojson

router = APIRouter(prefix="/api", tags=["zones"])


@router.get("/zones")
async def get_zones() -> dict:
    settings = get_settings()
    return {
        "depot": {
            "name": settings.depot_name,
            "lat": settings.depot_lat,
            "lng": settings.depot_lng,
        },
        "zones": zones_as_geojson(),
    }
