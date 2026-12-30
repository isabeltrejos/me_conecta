from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.realtime import realtime_hub
from api.routes import auth, dispatch, health, orders, simulator, technicians, ws, zones
from api.service import store_service
from core.config import get_settings
from jobs.scheduler import start_scheduler, stop_scheduler


@asynccontextmanager
async def lifespan(app: FastAPI):
    await store_service.hydrate_from_db()
    realtime_hub.attach_redis(store_service.redis_manager)
    await realtime_hub.start_redis_listener()
    start_scheduler()
    yield
    stop_scheduler()
    await realtime_hub.stop_redis_listener()
    await store_service.redis_manager.close()


settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.2.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(zones.router)
app.include_router(dispatch.router)
app.include_router(orders.router)
app.include_router(technicians.router)
app.include_router(simulator.router)
app.include_router(ws.router)
