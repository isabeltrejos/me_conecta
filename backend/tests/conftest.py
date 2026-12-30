import pytest

from api.service import store_service
from core.config import get_settings


@pytest.fixture
def isolated_store():
    """Aísla el singleton `store_service` y settings en tests de API sin fugas de estado."""
    settings = get_settings()
    prev_limit = settings.solver_time_limit_seconds
    prev_redis_offline = store_service.redis_manager._offline_mode
    prev_routing_offline = store_service.routing_service.offline_mode
    prev_geo_offline = store_service.geocoding_service.offline_mode
    prev_repo_offline = store_service.repository.offline_mode

    store_service.technicians.clear()
    store_service.customers.clear()
    store_service.orders.clear()
    store_service.events.clear()
    store_service.notifications.clear()
    store_service._order_counter = 2000

    store_service.repository.offline_mode = True
    store_service.redis_manager._offline_mode = True
    store_service.redis_manager._local_last_reopt = 0.0
    store_service.routing_service.offline_mode = True
    store_service.geocoding_service.offline_mode = True
    settings.solver_time_limit_seconds = 1

    try:
        yield store_service
    finally:
        store_service.technicians.clear()
        store_service.customers.clear()
        store_service.orders.clear()
        store_service.events.clear()
        store_service.notifications.clear()
        store_service.repository.offline_mode = prev_repo_offline
        store_service.redis_manager._offline_mode = prev_redis_offline
        store_service.routing_service.offline_mode = prev_routing_offline
        store_service.geocoding_service.offline_mode = prev_geo_offline
        settings.solver_time_limit_seconds = prev_limit
