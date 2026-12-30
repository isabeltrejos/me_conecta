from fastapi import APIRouter
from api.schemas import HealthResponse
from api.service import store_service
from core.config import get_settings

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    settings = get_settings()
    postgres_ok = await store_service.repository.check_connection()
    valhalla_ok = await store_service.routing_service.health_check()
    redis_ok = (await store_service.redis_manager.get_client()) is not None
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        postgres_online=postgres_ok,
        valhalla_online=valhalla_ok,
        redis_online=redis_ok,
        depot={
            "name": settings.depot_name,
            "lat": settings.depot_lat,
            "lng": settings.depot_lng,
        },
    )
